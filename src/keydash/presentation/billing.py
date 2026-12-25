"""Account-level reporting, independent of per-key prompt totals."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import (
    QDate,
    QEvent,
    QObject,
    QRunnable,
    Qt,
    QThreadPool,
    Signal,
    Slot,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from keydash.application.billing import API, CSV, MAX_IMPORT, BillingService
from keydash.application.services import KeyService
from keydash.domain import LIVE_MODELS, BillingScope, Failure, InputError, Secret
from keydash.presentation.charts import Chart, Period, money
from keydash.presentation.style import label


class _Result(QObject):
    ready = Signal(object)


class _Download(QRunnable):
    def __init__(
        self,
        service: BillingService,
        scope: BillingScope,
        key: Secret,
    ) -> None:
        super().__init__()
        self.result = _Result()
        self.service = service
        self.scope = scope
        self.key = key

    def run(self) -> None:
        try:
            result = self.service.sync(self.scope, self.key)
        except Exception:
            result = Failure.LOCAL
        self.result.ready.emit(result)


class Billing(QWidget):
    def __init__(self, keys: KeyService, service: BillingService) -> None:
        super().__init__()
        self.keys = keys
        self.service = service
        self.busy = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 20, 38, 22)
        layout.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(label("Account billing", "heading"))
        header.addStretch()
        self.period = Period()
        header.addLayout(self.period)
        layout.addLayout(header)
        layout.addWidget(
            label(
                "Organization totals in USD   /   Separate from local requests   /   "
                "Provider reports can change",
            ),
        )
        layout.addLayout(self._filters())
        self.chart = Chart(
            "Reported subtotal",
            "Gold   Credit     /     Gray   No report",
            currency=True,
        )
        layout.addWidget(self.chart, 1)
        self.coverage = label("")
        layout.addWidget(self.coverage)
        self.instructions = label("")
        self.instructions.setWordWrap(True)
        layout.addWidget(self.instructions)
        controls = QHBoxLayout()
        self.credential = QLineEdit()
        self.credential.setEchoMode(QLineEdit.EchoMode.Password)
        self.credential.setPlaceholderText("One-time billing API key · never saved")
        controls.addWidget(self.credential)
        self.fetch = QPushButton()
        controls.addWidget(self.fetch)
        layout.addLayout(controls)
        self.status = label("", "status")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self.source.currentIndexChanged.connect(self._reset)
        self.account.currentTextChanged.connect(self._account_changed)
        self.period.days.currentIndexChanged.connect(self.reload)
        self.period.end.dateChanged.connect(self.reload)
        self.fetch.clicked.connect(self._fetch)
        self._provider_changed()

    def _filters(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.provider = QComboBox()
        self.provider.addItems(list(LIVE_MODELS))
        self.source = QComboBox()
        self.account = QComboBox()
        self.account.setEditable(True)
        self.account.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        field = self.account.lineEdit()
        if field is not None:
            field.setPlaceholderText("Account label")
        row.addWidget(self.provider, 2)
        row.addWidget(self.source, 2)
        row.addWidget(label("Account"))
        row.addWidget(self.account, 3)
        return row

    def _provider_changed(self) -> None:
        self.source.blockSignals(True)
        self.source.clear()
        if self.provider.currentText() != "Gemini":
            self.source.addItem("Provider report", API)
        self.source.addItem("CSV import", CSV)
        self.source.blockSignals(False)
        self._reset()

    def _reset(self) -> None:
        self.credential.clear()
        self.status.clear()
        remote = self.source.currentData() == API
        self.credential.setVisible(remote)
        self.fetch.setText("Fetch 30 days" if remote else "Import daily CSV")
        if remote:
            self.instructions.setText(
                "Read the last 30 completed UTC days using an authorized organization "
                "key. Use a distinct account label. Matching dates will be updated.",
            )
        else:
            self.instructions.setText(
                "Import daily USD totals with the header date,usd and one row per day, "
                "e.g. 2026-01-31,12.50. Matching dates will be replaced.",
            )
        self.account.blockSignals(True)
        self.account.clear()
        try:
            self.account.addItems(
                self.service.accounts(
                    self.provider.currentText(),
                    self.source.currentData(),
                ),
            )
        except Exception:
            self.status.setText("Cannot load saved accounts.")
        finally:
            self.account.blockSignals(False)
        self._latest()

    def scope(self) -> BillingScope:
        return BillingScope(
            self.provider.currentText(),
            self.account.currentText().strip(),
            self.source.currentData(),
        )

    def _account_changed(self) -> None:
        self.credential.clear()
        self.status.clear()
        self._latest()

    def _latest(self) -> None:
        try:
            rows = self.service.charges(self.scope())
        except Exception:
            self.chart.reset()
            self.coverage.setText("Cannot load billing history.")
            return
        yesterday = datetime.now(UTC).date() - timedelta(days=1)
        self.period.end.setDate(QDate(rows[-1].day if rows else yesterday))
        self.reload()

    def reload(self) -> None:
        self.chart.reset()
        try:
            rows = self.service.charges(self.scope())
        except Exception:
            self.coverage.setText("Cannot load billing history.")
            return
        days = self.period.dates()
        items = {row.day: row for row in rows if row.day in days}
        self.chart.bars.plot(
            days,
            [(items[day].micros, 0) if day in items else None for day in days],
        )
        if not items:
            self.coverage.setText(
                "No charges reported for this period. Missing days are unknown.",
            )
            return
        subtotal = sum(row.micros for row in items.values())
        self.chart.amount.setText(money(subtotal))
        latest = max(row.updated for row in items.values())
        self.coverage.setText(
            f"{len(items)} of {len(days)} days reported  ·  Missing days excluded  ·  "
            f"Last update {latest:%d %b %Y, %H:%M} UTC",
        )

    def _fetch(self) -> None:
        if self.busy:
            return
        scope = self.scope()
        try:
            self.service.validate(scope, scope.source)
            if scope.source == CSV:
                self._import(scope)
                return
            key = self.keys.capture(
                self.credential.text,
                self.credential.clear,
                scope.provider,
            )
        except InputError as error:
            self.credential.clear()
            if not self.keys.safe_text(scope.account):
                self.account.clearEditText()
            self.status.setText(str(error))
            return
        except Exception:
            self.credential.clear()
            self.status.setText(
                "Cannot read the file or save the report. Check the format.",
            )
            return
        job = _Download(self.service, scope, key)
        job.result.ready.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._busy(True)
        self.status.setText("Reading provider costs…")
        QThreadPool.globalInstance().start(job)

    def _import(self, scope: BillingScope) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self,
            "Daily USD totals",
            "",
            "CSV (*.csv)",
        )
        if name:
            with Path(name).open(encoding="utf-8-sig") as stream:
                text = stream.read(MAX_IMPORT + 1)
            self._finish(self.service.import_csv(scope, text))

    def _busy(self, active: bool) -> None:
        self.busy = active
        for item in (
            self.provider,
            self.source,
            self.account,
            self.fetch,
            self.credential,
        ):
            item.setEnabled(not active)

    @Slot(object)
    def _finish(self, result: int | Failure) -> None:
        self._busy(False)
        if isinstance(result, Failure):
            self.status.setText(f"{result.value} Saved records unchanged.")
            return
        if not result:
            self.status.setText("No data returned. Saved records unchanged.")
            return
        account = self.scope().account
        if self.account.findText(account) < 0:
            self.account.addItem(account)
        self.account.setCurrentText(account)
        self._latest()
        self.status.setText(f"Saved {result} daily totals locally.")

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.Hide:
            self.credential.clear()
        return super().event(event)
