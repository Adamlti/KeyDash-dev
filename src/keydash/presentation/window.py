"""Read-only dashboard with one explicit action to import local reports."""

import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, QSignalBlocker, QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from keydash.application.billing import API, CSV
from keydash.application.tracking import Series, Source, Tracker
from keydash.domain import LIVE_MODELS, InputError
from keydash.presentation.charts import Chart, Period, Point, money
from keydash.presentation.style import STYLE, label, mark

# Old source clients can still exercise the simulator. It is never packaged.
if not getattr(sys, "frozen", False):
    from keydash.presentation.simulator import Dashboard

    __all__ = ["Dashboard", "TrackerWindow", "launch", "verify_window"]


class ImportDialog(QDialog):
    def __init__(self, owner: "TrackerWindow") -> None:
        super().__init__(owner)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Import daily report")
        self.setMinimumWidth(510)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(12)
        layout.addWidget(label("Import daily report", "title"))
        layout.addWidget(
            label("Choose a local CSV with one row per date (YYYY-MM-DD)."),
        )
        self.provider = QComboBox()
        self.provider.addItems(list(LIVE_MODELS))
        self.account = QComboBox()
        self.account.setEditable(True)
        self.account.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        if editor := self.account.lineEdit():
            editor.setPlaceholderText("Short label, no credentials")
        layout.addWidget(label("Provider", "field"))
        layout.addWidget(self.provider)
        layout.addWidget(label("Account", "field"))
        layout.addWidget(self.account)
        layout.addWidget(label("Accepted CSV headers", "field"))
        layout.addWidget(
            label(
                "date,requests,input_tokens,output_tokens,usd\n"
                "date,requests,input_tokens,output_tokens\n"
                "date,usd",
                "mask",
            ),
        )
        layout.addWidget(
            label(
                "Matching dates replace the same figures for this account.\n"
                "Other days and omitted columns stay unchanged.",
            ),
        )
        self.error = label("", "error")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.choose = QPushButton("Choose CSV and import")
        layout.addWidget(self.choose)
        self.provider.currentTextChanged.connect(self.accounts)
        self.choose.clicked.connect(self.load)
        current = owner.source.currentData()
        if current:
            self.provider.setCurrentText(current.scope.provider)
        self.accounts()
        if current and current.scope.source == CSV:
            self.account.setCurrentText(current.scope.account)

    def accounts(self) -> None:
        self.account.clear()
        for i in range(self.owner.source.count()):
            scope = self.owner.source.itemData(i).scope
            if scope.provider == self.provider.currentText() and scope.source == CSV:
                self.account.addItem(scope.account)
        self.account.setCurrentIndex(-1)

    def load(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select a local report",
            "",
            "CSV files (*.csv)",
        )
        if not path:
            return
        try:
            source = self.owner.tracker.import_file(
                Path(path),
                self.provider.currentText(),
                self.account.currentText(),
            )
        except InputError as error:
            self.account.clearEditText()
            self.error.setText(str(error))
            return
        except Exception:
            self.error.setText("Could not save the report. Check local storage.")
            return
        self.accept()
        self.owner.reload(source)


def _display(
    chart: Chart,
    days: list[date],
    points: list[Point],
    *,
    incomplete: bool = False,
) -> str:
    chart.bars.plot(days, points)
    known = [sum(p) for p in points if p is not None]
    total = sum(known)
    value = money(total) if chart.bars.currency else f"{total:,}"
    chart.amount.setText(value if known and not incomplete else "Unknown")
    return f"{len(known)} of {len(days)} days"


class TrackerWindow(QWidget):
    def __init__(self, service: Tracker) -> None:
        super().__init__()
        self.tracker = service
        self.setWindowTitle("Keydash  ·  Offline usage")
        self.setObjectName("dashboard")
        self.setStyleSheet(STYLE)
        self.resize(1040, 740)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 22, 32, 20)
        layout.setSpacing(16)
        layout.addLayout(self._header())
        layout.addWidget(label("Usage & spending", "heading"))
        controls = QHBoxLayout()
        self.source = QComboBox()
        self.source.setAccessibleName("Saved history or account")
        self.source.setPlaceholderText("No saved reports")
        controls.addWidget(self.source, 1)
        self.period = Period()
        controls.addLayout(self.period)
        self.refresh = QPushButton("Reload local data")
        self.refresh.setObjectName("secondary")
        self.refresh.clicked.connect(lambda: self.reload(self.source.currentData()))
        controls.addWidget(self.refresh)
        layout.addLayout(controls)
        self.empty = self._welcome()
        layout.addWidget(self.empty, 10)
        self.tokens = Chart("Tokens", "")
        self.requests = Chart("Requests", "")
        self.spend = Chart("Reported USD", "", currency=True)
        layout.addWidget(self.tokens, 5)
        lower = QHBoxLayout()
        lower.setSpacing(16)
        lower.addWidget(self.requests, 1)
        lower.addWidget(self.spend, 1)
        layout.addLayout(lower, 4)
        self.note = label("")
        layout.addWidget(self.note)
        self.source.currentIndexChanged.connect(self.select)
        self.period.days.currentIndexChanged.connect(self.draw)
        self.period.end.dateChanged.connect(self.draw)
        self.reload()

    def _welcome(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("card")
        panel = QVBoxLayout(frame)
        panel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        panel.setSpacing(14)
        self.message = label("", "title")
        panel.addWidget(self.message)
        panel.addWidget(label("OpenAI, Anthropic or Gemini   ·   Daily totals in CSV"))
        return frame

    def _header(self) -> QHBoxLayout:
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(mark(brand=True))
        top.addWidget(label("Keydash", "brand"))
        top.addStretch()
        top.addWidget(label("Offline only", "badge"))
        self.import_button = QPushButton("Import CSV")
        self.import_button.clicked.connect(self.open_import)
        top.addWidget(self.import_button)
        return top

    def open_import(self) -> None:
        self.dialog = ImportDialog(self)
        self.dialog.open()

    def reload(self, selected: Source | None = None) -> None:
        with QSignalBlocker(self.source):
            self.source.clear()
            try:
                saved = self.tracker.sources()
            except Exception:
                self.clear("Cannot read saved reports. Check local storage.")
                return
            for source in saved:
                scope = source.scope
                tag = "Saved billing" if scope.source == API else scope.source
                self.source.addItem(
                    f"{scope.provider}   /   {scope.account}   ·   {tag}",
                    source,
                )
            if saved:
                index = saved.index(selected) if selected in saved else 0
                self.source.setCurrentIndex(index)
        self.select()

    def clear(self, message: str) -> None:
        self.series = Series({}, {})
        for chart in (self.tokens, self.requests, self.spend):
            chart.reset()
            chart.hide()
        self.message.setText(message)
        self.empty.show()
        self.note.setText("Your data stays on this device. No API key is needed.")

    def select(self) -> None:
        source = self.source.currentData()
        if not source:
            self.clear("Import a CSV to view daily usage and spending.")
            return
        try:
            self.series = self.tracker.read(source)
        except Exception:
            self.clear("Cannot read this history. Reload local data to retry.")
            return
        dates = self.series.usage.keys() | self.series.charges.keys()
        if not dates:
            self.clear("No local activity saved for this source.")
            return
        with QSignalBlocker(self.period.end):
            self.period.end.setDate(QDate(max(dates)))
        self.empty.hide()
        self.draw()

    def draw(self) -> None:
        if self.empty.isHidden():
            self._plot()

    def _plot(self) -> None:
        days = self.period.dates()
        rows = self.series.usage
        charges = self.series.charges
        local = self.source.currentData().identity is not None
        requests = [(rows[d].requests, 0) if d in rows else None for d in days]
        usage = [rows[d].usage if d in rows else None for d in days]
        tokens = [(u.inputs, u.outputs) if u else None for u in usage]
        costs = [(charges[d], 0) if d in charges else None for d in days]
        missing = any(d in rows and rows[d].usage is None for d in days)
        unpriced = local and any(d in rows and d not in charges for d in days)
        coverage = _display(self.tokens, days, tokens, incomplete=missing)
        self.tokens.legend.setText(
            f"Mint   Input     /     Blue   Output      ·      {coverage}",
        )
        self.requests.legend.setText(_display(self.requests, days, requests))
        self.spend.title.setText("Estimate" if local else "Reported USD")
        self.spend.legend.setText(
            _display(self.spend, days, costs, incomplete=unpriced),
        )
        for chart in (self.tokens, self.requests, self.spend):
            chart.show()
        prefix = "Local history" if local else "Subtotals for reported days"
        self.note.setText(
            f"{prefix}    ·    Gray = unknown    ·    Gold = credit"
            "    ·    Hover for daily values",
        )


def verify_window(service: Tracker) -> bool:
    app = QApplication([])
    window = TrackerWindow(service)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()

    def inspect_window() -> None:
        ok = (
            window.tokens.isVisible()
            and window.tokens.amount.text() == "5"
            and window.spend.amount.text() == "$1.25"
        )
        app.exit(0 if ok else 1)

    QTimer.singleShot(100, inspect_window)
    return app.exec() == 0


def launch(factory: Callable[[Path], Tracker]) -> int:
    app = QApplication([])
    app.setApplicationName("Keydash")
    location = QStandardPaths.StandardLocation.AppLocalDataLocation
    directory = Path(QStandardPaths.writableLocation(location))
    try:
        directory.mkdir(parents=True, exist_ok=True)
        window = TrackerWindow(factory(directory / "demo.db"))
    except Exception:
        QMessageBox.critical(None, "Keydash", "Could not open local storage.")
        return 1
    window.show()
    return app.exec()
