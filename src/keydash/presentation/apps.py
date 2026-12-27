"""Explicit local folder selection and background collection."""

from html import escape
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from keydash.application.collection import (
    APPS,
    CLAUDE,
    CODEX,
    CUSTOM,
    GEMINI,
    Collector,
    Scan,
    SourceHealth,
)
from keydash.domain import LIVE_MODELS, BillingScope, InputError, StaleChoiceError
from keydash.presentation.conflicts import Choice, ConflictDialog
from keydash.presentation.health import app_summary
from keydash.presentation.style import label

INTERVAL = 30_000
HINTS = {
    CODEX: r"Choose .codex\sessions or a dated subfolder with rollout logs.",
    CLAUDE: r"Choose .claude\projects or a project session folder.",
    GEMINI: r"Choose .gemini\tmp or a project chats folder.",
    CUSTOM: "Choose a dedicated folder with *.usage.jsonl files for one provider.",
}


class AppDialog(QDialog):
    def __init__(self, owner: QWidget, collector: Collector) -> None:
        super().__init__(owner)
        self.collector = collector
        self.setWindowTitle("Local apps")
        self.setMinimumWidth(530)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(10)
        layout.addWidget(label("Collect app usage", "title"))
        layout.addWidget(
            label(
                "Keydash reads matching logs inside folders you choose. It checks at\n"
                "startup, on Refresh and every 30 seconds while this app is open.\n"
                "Chat content stays out of the database. Billing stays separate.",
            ),
        )
        self.app = QComboBox()
        self.app.addItems(list(APPS))
        self.provider = QComboBox()
        self.provider.addItems(list(LIVE_MODELS))
        row = QHBoxLayout()
        row.addWidget(self.app, 1)
        row.addWidget(self.provider, 1)
        layout.addLayout(row)
        self.hint = label("")
        layout.addWidget(self.hint)
        self.account = QLineEdit()
        self.account.setPlaceholderText("Label for this source, e.g. Work")
        layout.addWidget(self.account)
        self.error = label("", "error")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.choose = QPushButton("Choose folder and start")
        layout.addWidget(self.choose)
        self.active = QComboBox()
        self.opened = tuple(collector.folders())
        for folder in self.opened:
            if folder.path:
                scope = folder.scope
                self.active.addItem(
                    f"{scope.source}  /  {scope.provider}  /  {scope.account}",
                    scope,
                )
        if self.active.count():
            layout.addSpacing(8)
            layout.addWidget(label("Linked folders", "field"))
            layout.addWidget(self.active)
            self.stop = QPushButton("Stop collecting and keep history")
            self.stop.setObjectName("secondary")
            self.stop.clicked.connect(self.unlink)
            layout.addWidget(self.stop)
        self.choose.clicked.connect(self.link)
        self.app.currentTextChanged.connect(self.change_app)
        self.change_app()

    def change_app(self) -> None:
        name = self.app.currentText()
        self.hint.setText(HINTS[name])
        self.provider.setEnabled(name == CUSTOM)
        if APPS[name]:
            self.provider.setCurrentText(APPS[name])

    def link(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a local session folder")
        if not path:
            return
        try:
            self.selected = self.collector.link(
                Path(path),
                self.app.currentText(),
                self.provider.currentText(),
                self.account.text(),
                expected=self.opened,
            )
        except InputError as error:
            self.error.setText(str(error))
            return
        except Exception:
            self.error.setText("Cannot link this folder. Check local access.")
            return
        self.accept()

    def unlink(self) -> None:
        try:
            self.selected = self.active.currentData()
            self.collector.unlink(self.selected, expected=self.opened)
        except InputError as error:
            self.error.setText(str(error))
            return
        except Exception:
            self.error.setText("Cannot stop collection. Check local storage.")
            return
        self.accept()


class _Result(QObject):
    ready = Signal(object)


class _ScanJob(QRunnable):
    def __init__(self, collector: Collector, choice: Choice | None = None) -> None:
        super().__init__()
        self.collector = collector
        self.choice = choice
        self.error = ""
        self.stale = False
        self.result = _Result()

    def run(self) -> None:
        if self.choice:
            try:
                self.collector.resolve(*self.choice)
            except StaleChoiceError:
                self.stale = True
                self.error = "Choice not saved. The source changed or is unavailable."
            except Exception:
                self.error = (
                    "Could not save your choice. Check local storage and retry."
                )
        try:
            result = self.collector.scan_with_retry()
        except Exception:
            result = None
        self.result.ready.emit(result)


class AppControls(QObject):
    selected = Signal(object)
    changed = Signal()
    checked = Signal()

    def __init__(self, owner: QWidget, collector: Collector) -> None:
        super().__init__(owner)
        self.owner = owner
        self.collector = collector
        self.button = QToolButton(owner)
        self.button.setText("Local apps")
        self.button.setStyleSheet(
            "QToolButton {background:#1b2533; border:1px solid #39465a;"
            " border-radius:9px; padding:0 16px; min-height:42px; font-weight:600;}"
            "QToolButton:hover {background:#263447;}",
        )
        self.button.clicked.connect(self.open_dialog)
        self.status = label("")
        self.details: dict[BillingScope, SourceHealth] = {}
        self.review = QPushButton(owner)
        self.review.setObjectName("secondary")
        self.review.hide()
        self.review.clicked.connect(self.review_copies)
        self.latest = QPushButton("Review latest version", owner)
        self.dismiss = QPushButton("Cancel", owner)
        self.dismiss.setObjectName("secondary")
        self.latest.clicked.connect(self.review_latest)
        self.dismiss.clicked.connect(self.clear_notice)
        self.latest.hide()
        self.dismiss.hide()
        self.stale_id: str | None = None
        self.reopening = False
        self.current: SourceHealth | None = None
        self.pending: Choice | None = None
        self.notice: tuple[BillingScope, str] | None = None
        self.timer = QTimer(self)
        self.timer.setInterval(INTERVAL)
        self.timer.timeout.connect(self.start)
        self.job: _ScanJob | None = None

    def show_review(
        self,
        health: SourceHealth | None,
        scope: BillingScope | None = None,
    ) -> None:
        self.current = health
        show_notice = self.notice is not None and self.notice[0] == scope
        stale = show_notice and self.stale_id is not None
        self.latest.setVisible(stale)
        self.dismiss.setVisible(show_notice)
        if stale or not health or not health.conflicts:
            self.review.hide()
            return
        count = sum(c.selected is None for c in health.conflicts)
        self.review.setText(
            f"Resolve conflicts ({count})" if count else "Review choices",
        )
        self.review.show()

    def clear_notice(self) -> None:
        self.notice = None
        self.stale_id = None
        self.reopening = False
        self.checked.emit()

    def review_latest(self) -> None:
        if not self.job and self.stale_id:
            self.reopening = True
            self._launch()

    def _reopen(self) -> None:
        self.reopening = False
        if not self.notice or (self.current and self.current.scope != self.notice[0]):
            return
        target = self.stale_id
        self.clear_notice()
        self.changed.emit()
        if not self.current:
            return
        for index, conflict in enumerate(self.current.conflicts):
            if conflict.identity == target:
                self.review_copies()
                self.picker.events.setCurrentIndex(index)
                return

    def review_copies(self) -> None:
        if not self.current or not self.current.conflicts:
            return
        self.picker = ConflictDialog(self.owner, self.current.conflicts)
        self.picker.accepted.connect(self.apply_choice)
        self.picker.open()

    def apply_choice(self) -> None:
        self.pending = self.picker.choice()
        if self.pending and not self.job:
            self._launch()

    def open_dialog(self) -> None:
        try:
            self.dialog = AppDialog(self.owner, self.collector)
        except Exception:
            self.status.setText("Cannot read app links")
            return
        self.dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.dialog.accepted.connect(self.link_changed)
        self.dialog.open()

    def link_changed(self) -> None:
        self.clear_notice()
        self.details.pop(self.dialog.selected, None)
        self.selected.emit(self.dialog.selected)
        self.start()

    def start(self) -> None:
        if self.job:
            return
        try:
            active = any(folder.path for folder in self.collector.folders())
        except Exception:
            self.status.setText("Cannot read app links")
            return
        if not active:
            had_details = bool(self.details)
            self.details.clear()
            self.timer.stop()
            self.status.clear()
            self.status.setToolTip("")
            if had_details:
                self.clear_notice()
                self.changed.emit()
            return
        if not self.timer.isActive():
            self.timer.start()
        self._launch()

    def _launch(self) -> None:
        self.job = _ScanJob(self.collector, self.pending)
        self.pending = None
        self.job.result.ready.connect(self.complete)
        self.button.setEnabled(False)
        self.review.setEnabled(False)
        self.latest.setEnabled(False)
        self.status.setText(
            "Saving choice…" if self.job.choice else "Checking app logs…",
        )
        QThreadPool.globalInstance().start(self.job)

    @Slot(object)
    def complete(self, result: Scan | None) -> None:
        job = self.job
        self.job = None
        self.button.setEnabled(True)
        self.review.setEnabled(True)
        self.latest.setEnabled(True)
        self.status.setToolTip("")
        self.details = {h.scope: h for h in result.details} if result else {}
        issues = []
        for scope, health in self.details.items():
            summary, warning = app_summary(health)
            if warning:
                issues.append(escape(f"{scope.source} / {scope.account} · {summary}"))
        if result is None or result.failed:
            self.status.setText("App log error · retry in 30s")
        elif issues:
            self.status.setText(f"Check app logs ({len(issues)})")
        else:
            self.status.setText("App checks every 30s")
        self.status.setToolTip("<br>".join(issues))
        self.status.setStyleSheet("color: #ffc880;" if issues or result is None else "")
        if job and job.choice:
            scope = job.choice[0].folder.scope
            self.notice = (scope, job.error) if job.error else None
            self.stale_id = job.choice[0].identity if job.stale else None
            self.changed.emit()
        elif result and result.updated:
            self.changed.emit()
        self.checked.emit()
        if self.reopening:
            self._reopen()
        if self.pending:
            self._launch()
