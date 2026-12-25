from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import (
    QObject,
    QRunnable,
    QStandardPaths,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from keydash.application.services import MODEL, KeyService, UsageService
from keydash.domain import (
    LIVE_MODELS,
    Card,
    Failure,
    KeyId,
    KeyRef,
    RecordedWithoutCard,
    StoreError,
)
from keydash.presentation.billing import Billing
from keydash.presentation.charts import Activity
from keydash.presentation.dialog import AddDialog
from keydash.presentation.style import STYLE, label, mark


class _Completion(QObject):
    ready = Signal(object)


class _PromptJob(QRunnable):
    def __init__(
        self,
        service: UsageService,
        identity: KeyId,
        text: str,
        confirmed: str | None,
    ) -> None:
        super().__init__()
        self.complete = _Completion()
        self.service = service
        self.identity = identity
        self.text = text
        self.confirmed = confirmed

    def run(self) -> None:
        try:
            result = self.service.test_prompt(
                self.identity,
                self.text,
                confirmed=self.confirmed,
            )
        except StoreError:
            result = Failure.STORAGE
        except Exception:
            result = Failure.LOCAL
        self.complete.ready.emit(result)


def _rule() -> QFrame:
    line = QFrame()
    line.setObjectName("rule")
    line.setFixedHeight(1)
    return line


def _bar(group: QButtonGroup, *, billing: bool) -> QFrame:
    frame = QFrame()
    frame.setObjectName("bar")
    row = QHBoxLayout(frame)
    row.setContentsMargins(38, 17, 38, 17)
    row.setSpacing(12)
    row.addWidget(mark(brand=True))
    row.addWidget(label("Keydash", "brand"))
    row.addStretch()
    for index, title in enumerate(["Keys", "Dashboard", "Billing"]):
        button = QPushButton(title)
        button.setObjectName("nav")
        button.setCheckable(True)
        button.setChecked(index == 0)
        button.setEnabled(title != "Billing" or billing)
        group.addButton(button, index)
        row.addWidget(button)
    row.addStretch()
    row.addWidget(label("●   Local history", "badge"))
    return frame


def _money(cost: int | None) -> str:
    if cost is None:
        return "Unknown"
    whole, fraction = divmod(cost, 1_000_000)
    return f"${whole:,}.{fraction:06d}"


class Dashboard(QWidget):
    def __init__(self, keys: KeyService, usage: UsageService) -> None:
        super().__init__()
        self.keys = keys
        self.usage = usage
        self._loaded_id: KeyId | None = None
        self._pending_totals: set[KeyId] = set()
        self.dialog = AddDialog(keys, self)
        self.dialog.added.connect(self.select_key)
        self.setObjectName("dashboard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowTitle("Keydash")
        self.setStyleSheet(STYLE)
        self.resize(980, 684)
        self._provider = "Fake"
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.nav = QButtonGroup(self)
        root.addWidget(_bar(self.nav, billing=usage.billing is not None))
        self.stack = QStackedWidget()
        root.addWidget(self.stack)
        self.stack.addWidget(self._keys_page())
        self.activity = Activity(keys, usage)
        self.stack.addWidget(self.activity)
        self.billing = Billing(keys, usage.billing) if usage.billing else None
        if self.billing:
            self.stack.addWidget(self.billing)
        self.nav.idClicked.connect(self._navigate)
        saved = keys.keys()
        for key in saved:
            self.select_key(key)

    def _navigate(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if self.stack.currentWidget() == self.activity:
            self.activity.open_for(self._loaded_id)
        elif self.billing and self.stack.currentWidget() == self.billing:
            self.billing.reload()

    def _keys_page(self) -> QWidget:
        page = QWidget()
        content = QVBoxLayout(page)
        content.setContentsMargins(38, 28, 38, 26)
        content.setSpacing(20)
        content.addLayout(self._heading())
        self.empty = label("Add a key to run a demo or a live test.", "title")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(self.empty, 1)
        self.panel = self._panel()
        content.addWidget(self.panel)
        content.addStretch()
        content.addWidget(
            label(
                "Dashboard shows local activity. Billing shows account reports.",
            ),
        )
        self.panel.hide()
        return page

    def _heading(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(label("API keys", "heading"))
        row.addStretch()
        self.selector = QComboBox()
        self.selector.setMaximumWidth(300)
        self.selector.hide()
        self.selector.currentIndexChanged.connect(self._refresh)
        row.addWidget(self.selector)
        self.add = QPushButton("+  Add key")
        self.add.setObjectName("secondary")
        self.add.clicked.connect(self._open_dialog)
        row.addWidget(self.add)
        return row

    def _panel(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(28, 24, 28, 21)
        layout.setSpacing(18)
        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(mark(brand=False))
        info = QVBoxLayout()
        info.setSpacing(3)
        self.name = label("", "title")
        info.addWidget(self.name)
        self.subtitle = label("")
        info.addWidget(self.subtitle)
        top.addLayout(info, 1)
        self.key_mask = label("", "mask")
        top.addWidget(self.key_mask)
        layout.addLayout(top)
        layout.addWidget(_rule())
        metrics = QHBoxLayout()
        self.requests = self._metric(metrics, "Requests")
        self.inputs = self._metric(metrics, "Input tokens")
        self.outputs = self._metric(metrics, "Output tokens")
        self.spend = self._metric(metrics, "Spend (USD)", "spend")
        layout.addLayout(metrics)
        layout.addWidget(_rule())
        layout.addLayout(self._prompt())
        return frame

    @staticmethod
    def _metric(row: QHBoxLayout, caption: str, role: str = "value") -> QLabel:
        metric = QVBoxLayout()
        metric.setSpacing(2)
        metric.addWidget(label(caption))
        value = label("", role)
        metric.addWidget(value)
        row.addLayout(metric, 1)
        return value

    def _prompt(self) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(10)
        layout.addWidget(label("Test prompt", "field"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.prompt = QLineEdit()
        self.prompt.setMaxLength(2000)
        self.prompt.setPlaceholderText("Enter a prompt for this key")
        self.prompt.returnPressed.connect(self._send)
        row.addWidget(self.prompt, 1)
        self.send = QPushButton("Run test  →")
        self.send.clicked.connect(self._send)
        row.addWidget(self.send)
        self.refresh = QPushButton("Refresh totals")
        self.refresh.clicked.connect(self._refresh)
        self.refresh.hide()
        row.addWidget(self.refresh)
        layout.addLayout(row)
        self.status = label("", "status")
        layout.addWidget(self.status)
        return layout

    @Slot()
    def _open_dialog(self) -> None:
        self.dialog.provider.setCurrentIndex(0)
        self.dialog.project.clear()
        self.dialog.name.clear()
        self.dialog.error.clear()
        self.dialog.open()
        self.dialog.name.setFocus()

    @Slot(object)
    def select_key(self, key: KeyRef) -> None:
        self.selector.addItem(f"{key.name}   {key.mask}", key.id)
        self.selector.setCurrentIndex(self.selector.count() - 1)
        self.selector.setVisible(self.selector.count() > 1)
        self.empty.hide()
        self.panel.show()

    def _clear_card(self) -> None:
        self._loaded_id = None
        self.prompt.clear()
        self.status.clear()
        self.name.clear()
        self.subtitle.clear()
        self.key_mask.clear()
        for metric in (self.requests, self.inputs, self.outputs, self.spend):
            metric.setText("—")
        self.send.setEnabled(False)
        self.prompt.setEnabled(False)

    def _show_unavailable(self) -> None:
        self.name.setText("Totals unavailable")
        self.send.hide()
        self.refresh.show()
        if self.selector.currentData() in self._pending_totals:
            self.status.setText("Test recorded. Refresh totals without sending again.")
        else:
            self.status.setText("Could not load this key. Refresh to try again.")

    @Slot()
    def _refresh(self) -> None:
        self._clear_card()
        try:
            card = self.usage.card(self.selector.currentData())
        except Exception:
            self._show_unavailable()
        else:
            self._display(card)

    def _display(self, card: Card) -> None:
        self._loaded_id = card.key.id
        self._provider = card.key.provider
        live = self._provider != "Fake"
        model = LIVE_MODELS.get(self._provider, MODEL)
        mode = "Live" if live else "Offline demo"
        self.subtitle.setText(f"{mode}   /   {self._provider}   /   {model}")
        self.send.setText("Send live  →" if live else "Run test  →")
        self._pending_totals.discard(card.key.id)
        self.refresh.hide()
        self.send.show()
        self.send.setEnabled(True)
        self.prompt.setEnabled(True)
        self.name.setText(card.key.name)
        self.key_mask.setText(card.key.mask)
        counts = card.totals.usage
        self.inputs.setText(f"{counts.inputs:,}" if counts else "Unknown")
        self.outputs.setText(f"{counts.outputs:,}" if counts else "Unknown")
        self.requests.setText(f"{card.totals.requests:,}")
        self.spend.setText("Unknown" if live else _money(card.totals.cost))

    def _busy(self, active: bool) -> None:
        for widget in (self.add, self.selector, self.send, self.prompt):
            widget.setEnabled(not active)
        ready = "Run test  →" if self._provider == "Fake" else "Send live  →"
        self.send.setText("Running…" if active else ready)

    @Slot()
    def _send(self) -> None:
        if (
            not self.send.isEnabled()
            or self._loaded_id is None
            or self._loaded_id != self.selector.currentData()
        ):
            return
        if not self.keys.safe_text(self.prompt.text()):
            self.prompt.clear()
            self.status.setText("Enter a prompt without credentials.")
            return
        if not self.prompt.text().strip():
            self.status.setText("Enter a test prompt first.")
            return
        confirmed = None
        if self._provider != "Fake":
            if not self._confirm_live():
                return
            confirmed = self._provider
        self._busy(True)
        self.status.setText("Sending to provider…" if confirmed else "Running offline…")
        job = _PromptJob(
            self.usage,
            self._loaded_id,
            self.prompt.text(),
            confirmed,
        )
        job.complete.ready.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def _confirm_live(self) -> bool:
        buttons = QMessageBox.StandardButton
        model = LIVE_MODELS.get(self._provider, "unknown")
        answer = QMessageBox.question(
            self,
            "Confirm paid request",
            f"Send this prompt to {self._provider} ({model}) using "
            f"{self.key_mask.text()}?\n\nThis can incur charges. "
            "One request, up to 256 output tokens. No automatic retries.",
            buttons.Yes | buttons.Cancel,
            buttons.Cancel,
        )
        return answer == buttons.Yes

    @Slot(object)
    def _finish(self, result: Card | RecordedWithoutCard | Failure) -> None:
        self._busy(False)
        if isinstance(result, Card):
            self._display(result)
            self.status.setText("✓   Test complete. Usage recorded locally.")
            if self.stack.currentWidget() == self.activity:
                self.activity.reload()
        elif isinstance(result, RecordedWithoutCard):
            self._pending_totals.add(result.key_id)
            self._clear_card()
            self._show_unavailable()
        elif self._provider != "Fake" and result in (
            Failure.UNAVAILABLE,
            Failure.LOCAL,
            Failure.MALFORMED,
            Failure.UNCERTAIN,
        ):
            self.prompt.clear()
            self.status.setText(Failure.UNCERTAIN.value)
        else:
            self.status.setText(result.value)


def verify_window(keys: KeyService, usage: UsageService) -> bool:
    """Start the packaged Qt event loop without displaying a second desktop."""
    app = QApplication([])
    window = Dashboard(keys, usage)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()

    def inspect_window() -> None:
        app.exit(0 if window.isVisible() and window.empty.isVisible() else 1)

    QTimer.singleShot(100, inspect_window)
    return app.exec() == 0


def launch(factory: Callable[[Path], tuple[KeyService, UsageService]]) -> int:
    app = QApplication([])
    app.setApplicationName("Keydash")
    location = QStandardPaths.StandardLocation.AppLocalDataLocation
    directory = Path(QStandardPaths.writableLocation(location))
    try:
        directory.mkdir(parents=True, exist_ok=True)
        window = Dashboard(*factory(directory / "demo.db"))
    except Exception:
        QMessageBox.critical(None, "Keydash", "Could not open local storage.")
        return 1
    window.show()
    return app.exec()
