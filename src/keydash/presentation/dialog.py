from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from keydash.application.services import KeyService
from keydash.domain import LIVE_MODELS, Failure, InputError, StoreError
from keydash.presentation.style import label


class AddDialog(QDialog):
    added = Signal(object)

    def __init__(self, keys: KeyService, parent: QWidget) -> None:
        super().__init__(parent)
        self.keys = keys
        self.setWindowTitle("Add key")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(12)
        layout.addWidget(label("Add a key", "title"))
        self.provider = QComboBox()
        self.provider.addItem("Offline demo", "Fake")
        for provider in LIVE_MODELS:
            self.provider.addItem(provider, provider)
        layout.addWidget(self.provider)
        self.project = QLineEdit()
        self.project.setPlaceholderText("Gemini project label (required)")
        self.project.setMaxLength(48)
        layout.addWidget(self.project)
        layout.addSpacing(6)
        layout.addWidget(label("Key name", "field"))
        self.name = QLineEdit()
        self.name.setMaxLength(36)
        self.name.setPlaceholderText("Example: Research sandbox")
        layout.addWidget(self.name)
        layout.addWidget(label("API key", "field"))
        self.credential = QLineEdit()
        self.credential.setEchoMode(QLineEdit.EchoMode.Password)
        self.credential.setPlaceholderText("Enter a synthetic key")
        layout.addWidget(self.credential)
        self.help = label("")
        self.help.setWordWrap(True)
        layout.addWidget(self.help)
        self.provider.currentIndexChanged.connect(self._select)
        self._select()
        self.error = label("", "error")
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondary")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save = QPushButton("Save key")
        self.save.setDefault(True)
        self.save.clicked.connect(self.submit)
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self.finished.connect(self.credential.clear)

    def _select(self) -> None:
        provider = self.provider.currentData()
        self.credential.clear()
        self.project.clear()
        self.project.setVisible(provider == "Gemini")
        if provider == "Fake":
            self.credential.setPlaceholderText("Enter a synthetic key")
            self.help.setText("Use test-key-not-real- followed by four digits.")
        else:
            self.credential.setPlaceholderText(f"Enter a {provider} prompt key")
            self.help.setText(
                "Saved in Windows Credential Manager. Use a standard prompt key. "
                "Billing keys belong on the Billing page.",
            )

    @Slot()
    def submit(self) -> None:
        try:
            provider = self.provider.currentData()
            secret = self.keys.capture(
                self.credential.text,
                self.credential.clear,
                provider,
            )
            key = self.keys.add(
                self.name.text(),
                provider,
                secret,
                self.project.text() or None,
            )
        except (InputError, StoreError) as error:
            if not self.keys.safe_text(self.name.text()):
                self.name.clear()
            if not self.keys.safe_text(self.project.text()):
                self.project.clear()
            self.error.setText(str(error))
        except Exception:
            self.error.setText(Failure.LOCAL.value)
        else:
            self.added.emit(key)
            self.accept()
