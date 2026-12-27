"""Offline dashboard for linked local reports and saved history."""

import sys
from collections.abc import Callable
from datetime import date
from html import escape
from pathlib import Path

from PySide6.QtCore import QDate, QSignalBlocker, QStandardPaths, Qt, QTime, QTimer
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
from keydash.application.collection import APPS
from keydash.application.tracking import Series, Source, Tracker
from keydash.domain import (
    LIVE_MODELS,
    BillingScope,
    InputError,
    ReportVersion,
    StaleReportError,
)
from keydash.presentation.apps import AppControls
from keydash.presentation.charts import Chart, Period, Point, money
from keydash.presentation.health import summary
from keydash.presentation.style import STYLE, label, mark

# Old source clients can still exercise the simulator. It is never packaged.
if not getattr(sys, "frozen", False):
    from keydash.presentation.simulator import Dashboard

    __all__ = ["Dashboard", "TrackerWindow", "launch", "verify_window"]


class ImportDialog(QDialog):
    def __init__(self, owner: "TrackerWindow") -> None:
        super().__init__(owner)
        self.owner = owner
        self.versions = owner.versions
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Import daily report")
        self.setMinimumWidth(510)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(12)
        layout.addWidget(label("Import daily report", "title"))
        layout.addWidget(
            label("Daily CSV or provider export  ·  CSV, JSON or NDJSON"),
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
        layout.addWidget(label("Standard daily CSV headers", "field"))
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
                "Keydash rereads this file at startup and on Refresh.\n"
                "Matching dates replace the same figures for this account.\n"
                "Other days and omitted columns stay unchanged.",
            ),
        )
        self.link_info = label("")
        self.link_info.setWordWrap(True)
        layout.addWidget(self.link_info)
        self.unlink = QPushButton("Unlink reports and keep history")
        self.unlink.setObjectName("secondary")
        layout.addWidget(self.unlink)
        self.unlink.clicked.connect(self.stop_imports)
        self.account.currentTextChanged.connect(self.show_links)
        self.error = label("", "error")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.choose = QPushButton("Choose report and import")
        layout.addWidget(self.choose)
        self.cancel = self._cancel_button(layout)
        self.provider.currentTextChanged.connect(self.accounts)
        self.choose.clicked.connect(self.load)
        current = owner.source.currentData()
        if current:
            self.provider.setCurrentText(current.scope.provider)
        self.accounts()
        if current and current.scope.source == CSV:
            self.account.setCurrentText(current.scope.account)

    def _cancel_button(self, layout: QVBoxLayout) -> QPushButton:
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondary")
        cancel.clicked.connect(self.reject)
        cancel.hide()
        layout.addWidget(cancel)
        return cancel

    def accounts(self) -> None:
        self.account.clear()
        for i in range(self.owner.source.count()):
            scope = self.owner.source.itemData(i).scope
            if scope.provider == self.provider.currentText() and scope.source == CSV:
                self.account.addItem(scope.account)
        self.account.setCurrentIndex(-1)
        self.show_links()

    def scope(self) -> BillingScope:
        return BillingScope(
            self.provider.currentText(),
            self.account.currentText().strip(),
            CSV,
        )

    def show_links(self) -> None:
        names = []
        for link in self.owner.links:
            if link.scope == self.scope():
                kind = "Usage" if link.usage else "Billing"
                if link.billing and link.usage:
                    kind = "Usage and billing"
                names.append(f"{kind}   ·   {Path(link.path).name}")
        self.link_info.setText("\n".join(names))
        self.link_info.setVisible(bool(names))
        self.unlink.setVisible(bool(names))

    def stop_imports(self) -> None:
        try:
            self.owner.tracker.unlink(
                self.scope(),
                expected=self.versions.get(self.scope(), ReportVersion()),
            )
        except StaleReportError as error:
            self.stale(error)
            return
        except Exception:
            self.error.setText("Could not unlink reports. Check local storage.")
            return
        self.accept()
        self.owner.links_changed(None)

    def stale(self, error: StaleReportError) -> None:
        self.error.setText(str(error))
        self.account.setEnabled(False)
        self.provider.setEnabled(False)
        self.unlink.hide()
        self.cancel.show()
        self.choose.setText("Review latest version")
        self.choose.clicked.disconnect(self.load)
        self.choose.clicked.connect(self.review_latest)

    def review_latest(self) -> None:
        scope = self.scope()
        self.reject()
        self.owner.links_changed(Source(scope), review=True)

    def load(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select a local report",
            "",
            "Local reports (*.csv *.json *.jsonl *.ndjson)",
        )
        if not path:
            return
        try:
            source = self.owner.tracker.import_file(
                Path(path),
                self.provider.currentText(),
                self.account.currentText(),
                expected=self.versions.get(self.scope(), ReportVersion()),
            )
        except StaleReportError as error:
            self.stale(error)
            return
        except InputError as error:
            self.account.clearEditText()
            self.error.setText(str(error))
            return
        except Exception:
            self.error.setText("Could not save the report. Check local storage.")
            return
        self.accept()
        self.owner.links_changed(source)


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
    no_files = "No billing or usage reports linked."
    badge = "Offline only"
    empty_note = "Your data stays on this device. No API key is needed."
    welcome = "OpenAI, Anthropic or Gemini   ·   Local files only"
    start_message = "Link a folder in Local apps or import a report."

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
        layout.addLayout(self._heading())
        controls = QHBoxLayout()
        self.source = QComboBox()
        self.source.setAccessibleName("Saved history or account")
        self.source.setPlaceholderText("No saved reports")
        controls.addWidget(self.source, 1)
        self.period = Period()
        controls.addLayout(self.period)
        self.refresh = QPushButton("Reload local data")
        self.refresh.setObjectName("secondary")
        self.refresh.clicked.connect(self.refresh_reports)
        controls.addWidget(self.refresh)
        layout.addLayout(controls)
        layout.addLayout(self._review_row())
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
        self.refresh_reports()

    def _review_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.freshness = label("")
        self.freshness.setWordWrap(True)
        row.addWidget(self.freshness, 1)
        row.addWidget(self.apps.review)
        row.addWidget(self.apps.latest)
        row.addWidget(self.apps.dismiss)
        return row

    def _heading(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(label("Usage & spending", "heading"))
        row.addStretch()
        self.status = label("")
        self.status.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        row.addWidget(self.status)
        return row

    def links_changed(self, selected: Source | None, *, review: bool = False) -> None:
        self.status.setToolTip("")
        self.status.setStyleSheet("")
        try:
            self.links, self.versions = self.tracker.report_state()
        except Exception:
            self.links = []
            self.versions = {}
            self.status.setText("Could not read links. Refresh to retry.")
        else:
            message = (
                "Report linked for automatic refresh."
                if selected
                else "Reports unlinked. History kept."
            )
            self.status.setText("Showing latest saved figures." if review else message)
        self.reload(selected or self.source.currentData())
        self.refresh.setText("Refresh")

    def refresh_reports(self) -> None:
        self.apps.clear_notice()
        self.status.setToolTip("")
        self.status.setStyleSheet("")
        self.refresh.setEnabled(False)
        try:
            result = self.tracker.refresh()
            self.links, self.versions = self.tracker.report_state()
        except Exception:
            self.links = []
            self.versions = {}
            self.status.setText("Refresh failed. Showing saved data.")
            self.status.setStyleSheet("color: #ffaaa4;")
        else:
            if result.failed:
                names = [
                    f"{link.scope.provider} / {link.scope.account}"
                    f" · {Path(link.path).name}"
                    for link in result.failed
                ]
                self.status.setToolTip("<br>".join(escape(name) for name in names))
                self.status.setStyleSheet("color: #ffaaa4;")
                self.status.setText(
                    f"Refresh failed for {len(names)} of {result.checked}."
                    " Saved data kept. Hover for details.",
                )
            elif result.checked:
                stamp = QTime.currentTime().toString("HH:mm:ss")
                noun = "file" if result.checked == 1 else "files"
                self.status.setText(f"{result.checked} {noun} refreshed at {stamp}")
            else:
                self.status.setText(self.no_files)
        finally:
            self.refresh.setEnabled(True)
        self.reload(self.source.currentData())
        self.apps.start()
        self.refresh.setText(
            "Refresh" if self.source.count() or self.links else "Reload local data",
        )

    def _welcome(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("card")
        panel = QVBoxLayout(frame)
        panel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        panel.setSpacing(14)
        self.message = label("", "title")
        panel.addWidget(self.message)
        panel.addWidget(label(self.welcome))
        return frame

    def _header(self) -> QHBoxLayout:
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(mark(brand=True))
        top.addWidget(label("Keydash", "brand"))
        top.addStretch()
        self.apps = AppControls(self, self.tracker.collector)
        self.apps.selected.connect(self.app_selected)
        self.apps.changed.connect(self.update_app)
        self.apps.checked.connect(self.update_freshness)
        top.addWidget(self.apps.status)
        top.addWidget(label(self.badge, "badge"))
        top.addWidget(self.apps.button)
        self.import_button = QPushButton("Import CSV")
        self.import_button.setToolTip("Import a CSV, JSON or NDJSON report")
        self.import_button.clicked.connect(self.open_import)
        top.addWidget(self.import_button)
        return top

    def app_selected(self, scope: BillingScope) -> None:
        self.reload(Source(scope))
        self.refresh.setText("Refresh")

    def update_app(self) -> None:
        source = self.source.currentData()
        if source and source.scope.source in APPS:
            end = self.period.end.date()
            latest = max(self.series.usage, default=None)
            self.select()
            if latest and end != QDate(latest):
                self.period.end.setDate(end)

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
            tags = {API: "Saved billing", CSV: "Imported report"}
            for source in saved:
                scope = source.scope
                tag = tags.get(scope.source, scope.source)
                self.source.addItem(
                    f"{scope.provider}   /   {scope.account}   ·   {tag}",
                    source,
                )
            if saved:
                index = saved.index(selected) if selected in saved else 0
                self.source.setCurrentIndex(index)
        self.select()

    def clear(self, message: str) -> None:
        self.apps.show_review(None)
        self.freshness.hide()
        self.series = Series({}, {})
        for chart in (self.tokens, self.requests, self.spend):
            chart.reset()
            chart.hide()
        self.message.setText(message)
        self.empty.show()
        self.note.setText(self.empty_note)

    def select(self) -> None:
        source = self.source.currentData()
        if not source:
            self.clear(self.start_message)
            return
        try:
            self.series = self.tracker.read(source)
        except Exception:
            self.clear("Cannot read this history. Refresh to retry.")
            return
        dates = self.series.usage.keys() | self.series.charges.keys()
        if not dates:
            self.clear(
                "No spending report saved yet."
                if source.connection
                else "No local activity saved for this source.",
            )
            self.update_freshness()
            return
        with QSignalBlocker(self.period.end):
            self.period.end.setDate(QDate(max(dates)))
        self.empty.hide()
        self.draw()

    def update_freshness(self) -> None:
        source = self.source.currentData()
        health = self.apps.details.get(source.scope) if source else None
        self.apps.show_review(health, source.scope if source else None)
        if not source:
            self.freshness.hide()
            return
        text, warning = summary(
            source,
            self.series,
            self.period.dates(),
            health,
        )
        if self.apps.notice and self.apps.notice[0] == source.scope:
            text = f"{self.apps.notice[1]}  ·  {text}"
            warning = True
        self.freshness.setText(text)
        self.freshness.setStyleSheet("color: #ffc880;" if warning else "")
        self.freshness.show()

    def draw(self) -> None:
        if self.empty.isHidden():
            self._plot()
            self.update_freshness()

    def _plot(self) -> None:
        days = self.period.dates()
        rows = self.series.usage
        charges = self.series.charges
        local = self.source.currentData().identity is not None
        app = self.source.currentData().scope.source in APPS
        self.requests.title.setText("Usage events" if app else "Requests")
        requests = [
            (rows[d].requests, 0) if d in rows and rows[d].requests_known else None
            for d in days
        ]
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
        if app:
            prefix = "Local app records    ·    Billing is separate"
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
            and "1 file refreshed" in window.status.text()
        )
        app.exit(0 if ok else 1)

    QTimer.singleShot(100, inspect_window)
    return app.exec() == 0


def launch(
    factory: Callable[[Path], Tracker],
    window_type: type[TrackerWindow] = TrackerWindow,
) -> int:
    app = QApplication([])
    app.setApplicationName("Keydash")
    location = QStandardPaths.StandardLocation.AppLocalDataLocation
    directory = Path(QStandardPaths.writableLocation(location))
    try:
        directory.mkdir(parents=True, exist_ok=True)
        window = window_type(factory(directory / "demo.db"))
    except Exception:
        QMessageBox.critical(None, "Keydash", "Could not open local storage.")
        return 1
    window.show()
    return app.exec()
