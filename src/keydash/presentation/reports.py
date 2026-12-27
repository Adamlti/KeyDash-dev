"""Optional reporting dashboard. The offline build never imports this module."""

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from keydash.application.collection import APPS
from keydash.application.connections import GUIDE, ROUTER, ConnectedTracker, source_for
from keydash.domain import InputError, KeyId, ReportKey, StoreError
from keydash.presentation.charts import money
from keydash.presentation.style import label
from keydash.presentation.window import TrackerWindow


def _amount(value: int | None) -> str:
    return "Unknown" if value is None else money(value).removeprefix("$")


class ProviderDialog(QDialog):
    def __init__(self, owner: "ReportsWindow") -> None:
        super().__init__(owner)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Provider reports")
        self.setFixedWidth(540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)
        layout.addWidget(label("Provider reports", "title"))
        layout.addWidget(label("Standard API keys only   ·   No prompts", "status"))
        self.provider = QComboBox()
        self.provider.addItems(list(GUIDE))
        self.provider.setAccessibleName("Provider")
        layout.addWidget(self.provider)
        self.info = label("")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.form = self._form()
        layout.addWidget(self.form)
        self.alternatives = self._alternatives()
        layout.addWidget(self.alternatives)
        self._manage(layout)
        self.error = label("", "error")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        close = QPushButton("Close")
        close.setObjectName("secondary")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        self.provider.currentTextChanged.connect(self.describe)
        self.finished.connect(self.secret.clear)
        self.describe(self.provider.currentText())

    def _form(self) -> QFrame:
        frame = QFrame()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Example workspace")
        self.name.setAccessibleName("Connection label")
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret.setAccessibleName("Standard OpenRouter API key")
        self.secret.setPlaceholderText("Paste a standard OpenRouter key")
        self.save = QPushButton("Save key and read spending")
        self.save.clicked.connect(self.add)
        layout.addWidget(label("Connection label", "field"))
        layout.addWidget(self.name)
        layout.addWidget(label("Standard OpenRouter key", "field"))
        layout.addWidget(self.secret)
        layout.addWidget(self.save)
        return frame

    def _alternatives(self) -> QFrame:
        frame = QFrame()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(label("Track from local data", "field"))
        layout.addWidget(label("Use app logs for activity or a report for charges."))
        row = QHBoxLayout()
        self.logs = QPushButton("Local apps")
        self.logs.clicked.connect(self.local_apps)
        self.file = QPushButton("Import report")
        self.file.clicked.connect(self.import_report)
        row.addWidget(self.logs)
        row.addWidget(self.file)
        layout.addLayout(row)
        return frame

    def _manage(self, layout: QVBoxLayout) -> None:
        self.saved = QComboBox()
        self.saved.setAccessibleName("Connected keys")
        for key in self.owner.service.connections():
            if key.active or key.removal_pending:
                note = " · Retry removal" if key.removal_pending else ""
                self.saved.addItem(
                    f"{key.provider} / {key.name}  {key.mask}{note}",
                    key,
                )
        self.stop = QPushButton("Disconnect key and keep history")
        self.stop.setObjectName("secondary")
        self.stop.clicked.connect(self.disconnect_key)
        if self.saved.count():
            layout.addWidget(label("Connected keys", "field"))
            layout.addWidget(self.saved)
            layout.addWidget(self.stop)

    def describe(self, provider: str) -> None:
        self.secret.clear()
        self.error.clear()
        self.info.setText(GUIDE[provider])
        self.form.setVisible(provider == ROUTER)
        self.alternatives.setVisible(provider != ROUTER)
        self.logs.setEnabled(
            provider in APPS.values() and self.owner.apps.job is None,
        )
        self.adjustSize()

    def local_apps(self) -> None:
        provider = self.provider.currentText()
        self.reject()
        self.owner.apps.button.click()
        dialog = getattr(self.owner.apps, "dialog", None)
        if dialog and dialog.isVisible():
            for name, supported in APPS.items():
                if provider == supported:
                    dialog.app.setCurrentText(name)
                    break

    def import_report(self) -> None:
        provider = self.provider.currentText()
        self.reject()
        self.owner.open_import()
        dialog = self.owner.dialog
        if dialog.provider.findText(provider) >= 0:
            dialog.provider.setCurrentText(provider)
            return
        dialog.provider.setPlaceholderText("Select the report's actual provider")
        dialog.provider.setCurrentIndex(-1)
        dialog.choose.setEnabled(False)
        dialog.provider.currentIndexChanged.connect(
            lambda index: dialog.choose.setEnabled(index >= 0),
        )

    def add(self) -> None:
        try:
            key = self.owner.service.add_connection(
                self.provider.currentText(),
                self.name.text(),
                self.secret.text,
                self.secret.clear,
            )
        except (InputError, StoreError) as error:
            self.error.setText(str(error))
            return
        except Exception:
            self.error.setText("Could not save the connection. Check local storage.")
            return
        self.accept()
        self.owner.reload(source_for(key))
        self.owner.fetch([key])

    def disconnect_key(self) -> None:
        key = self.saved.currentData()
        try:
            self.owner.service.disconnect(key)
        except StoreError:
            self.error.setText(
                "Checks stopped. Could not remove the key from Windows Credential "
                "Manager. Retry disconnect.",
            )
            return
        except Exception:
            self.error.setText("Could not stop checks. Check local storage.")
            return
        self.accept()
        self.owner.results.pop(key.id, None)
        self.owner.reload(source_for(key))


class _Done(QObject):
    ready = Signal(object)


class _Worker(QRunnable):
    def __init__(self, service: ConnectedTracker, keys: list[ReportKey]) -> None:
        super().__init__()
        self.service = service
        self.keys = keys
        self.done = _Done()

    def run(self) -> None:
        self.done.ready.emit({key.id: self.service.check(key) for key in self.keys})


class ReportsWindow(TrackerWindow):
    no_files = "No local reports linked."
    badge = "Read only"
    welcome = "Choose Provider reports to check which data your key can access."
    start_message = "Connect a provider or use local data."
    empty_note = "No prompts are sent. Only connected keys are checked."

    def __init__(self, service: ConnectedTracker) -> None:
        self.service = service
        self.results: dict[KeyId, str] = {}
        self.job: _Worker | None = None
        super().__init__(service)
        self.setWindowTitle("Keydash  ·  Read-only reports")
        self.resize(1120, 740)

    def _header(self) -> QHBoxLayout:
        row = super()._header()
        self.providers = QPushButton("Provider reports")
        self.providers.clicked.connect(self.open_providers)
        row.addWidget(self.providers)
        return row

    def open_providers(self) -> None:
        try:
            self.provider_dialog = ProviderDialog(self)
        except Exception:
            self.status.setText("Could not read connections. Check local storage.")
            return
        self.provider_dialog.open()

    def refresh_reports(self) -> None:
        super().refresh_reports()
        try:
            self.fetch([k for k in self.service.connections() if k.active])
        except Exception:
            self.status.setText("Could not load connections. Check local storage.")

    def fetch(self, keys: list[ReportKey]) -> None:
        if self.job or not keys:
            return
        self.job = _Worker(self.service, keys)
        self.job.done.ready.connect(self.complete)
        self.providers.setEnabled(False)
        self.refresh.setEnabled(False)
        self.providers.setText("Checking reports…")
        self.update_freshness()
        QThreadPool.globalInstance().start(self.job)

    @Slot(object)
    def complete(self, results: dict[KeyId, str]) -> None:
        self.job = None
        self.results.update(results)
        self.providers.setEnabled(True)
        self.refresh.setEnabled(True)
        self.refresh.setText("Refresh")
        failed = sum(bool(error) for error in results.values())
        self.providers.setText(
            f"Check providers ({failed})" if failed else "Provider reports",
        )
        self.reload(self.source.currentData())

    def select(self) -> None:
        self.spend.bars.in_credits = False
        super().select()

    def update_freshness(self) -> None:
        source = self.source.currentData()
        if not source or not source.connection:
            super().update_freshness()
            return
        self.apps.show_review(None)
        status = self.results.get(source.connection, "")
        try:
            key = next(
                k for k in self.service.connections() if k.id == source.connection
            )
        except Exception:
            status = "Could not read connection status."
        else:
            if key.removal_pending:
                status = "Checks stopped. Retry key removal in Provider reports."
            elif not key.active:
                status = status or "Disconnected. History kept."
            elif self.job and key in self.job.keys:
                status = "Reading spending from OpenRouter…"
            if key.checked:
                status += f"  Last saved {key.checked:%Y-%m-%d %H:%M UTC}."
        self.freshness.setText(status.strip())
        self.freshness.setStyleSheet(
            "color: #ffc880;" if self.results.get(source.connection) else "",
        )
        self.freshness.show()

    def _plot(self) -> None:
        latest = self.series.snapshot
        if latest is None:
            super()._plot()
            return
        self.requests.hide()
        self.tokens.hide()
        self.spend.show()
        self.spend.title.setText("Daily spending  ·  credits")
        days = self.period.dates()
        values = self.series.charges
        points = [(values[d], 0) if d in values else None for d in days]
        self.spend.bars.in_credits = True
        self.spend.bars.plot(days, points)
        self.spend.amount.setText("")
        self.spend.legend.setText(
            f"Latest snapshot   ·   Day {_amount(latest.daily)}    "
            f"Week {_amount(latest.weekly)}    Month {_amount(latest.monthly)}    "
            f"All time {_amount(latest.total)}    "
            f"Key limit left {_amount(latest.remaining)}",
        )
        self.note.setText(
            "UTC snapshots may cover partial days. Gray means no report. "
            "OpenRouter does not include token or request totals in this report.",
        )
