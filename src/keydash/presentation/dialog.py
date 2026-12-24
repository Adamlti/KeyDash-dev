from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from keydash.application.services import KeyService
from keydash.domain import Failure, InputError, StoreError
from keydash.presentation.style import label


class AddDialog(QDialog):
    added = Signal(object)

    def __init__(self, keys: KeyService, parent: QWidget) -> None:
        super().__init__(parent)
        self.keys = keys
        self.setWindowTitle("Add demo key")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(12)
        layout.addWidget(label("Add a demo key", "title"))
        layout.addWidget(label("Only synthetic demo keys are accepted."))
        layout.addSpacing(6)
        layout.addWidget(label("Key name", "field"))
        self.name = QLineEdit()
        self.name.setMaxLength(36)
        self.name.setPlaceholderText("Example: Research sandbox")
        layout.addWidget(self.name)
        layout.addWidget(label("Demo key", "field"))
        self.credential = QLineEdit()
        self.credential.setEchoMode(QLineEdit.EchoMode.Password)
        self.credential.setPlaceholderText("Enter a synthetic key")
        layout.addWidget(self.credential)
        layout.addWidget(label("Use test-key-not-real- followed by four digits."))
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

    @Slot()
    def submit(self) -> None:
        try:
            secret = self.keys.capture(self.credential.text, self.credential.clear)
            key = self.keys.add(self.name.text(), "Fake", secret)
        except (InputError, StoreError) as error:
            if not self.keys.safe_text(self.name.text()):
                self.name.clear()
            self.error.setText(str(error))
        except Exception:
            self.error.setText(Failure.LOCAL.value)
        else:
            self.added.emit(key)
            self.accept()
