"""Compare usage values without displaying source paths or message contents."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from keydash.domain import Conflict, Observation
from keydash.presentation.style import label

type Choice = tuple[Conflict, Observation]

TABLE_STYLE = """
QTableWidget { background: #141d29; border: 1px solid #39465a;
    border-radius: 10px; outline: none; }
QHeaderView::section { background: #1e2a39; color: #b5c4da;
    border: none; padding: 10px 12px; font-size: 13px; }
QTableWidget::item { border-bottom: 1px solid #263447; padding: 0 10px; }
QTableWidget::item:selected { background: #19423f; color: #96f8df; }
QTableWidget::item:hover:!selected { background: #243246; }
"""


def _values(event: Observation, index: int, *, saved: bool) -> tuple[str, ...]:
    usage = event.usage
    stamp = event.at.isoformat(sep=" ").removesuffix("+00:00")
    return (
        "Saved" if saved else f"Copy {index}",
        stamp,
        event.day.isoformat(),
        f"{usage.inputs:,}",
        f"{usage.outputs:,}",
        f"{usage.inputs + usage.outputs:,}",
    )


def _table() -> QTableWidget:
    titles = ("Version", "Event time (UTC)", "Usage day", "Input", "Output", "Total")
    table = QTableWidget(0, len(titles))
    table.setAccessibleName("Copies of this usage event")
    table.setHorizontalHeaderLabels(titles)
    table.setStyleSheet(TABLE_STYLE)
    table.setShowGrid(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(48)
    header = table.horizontalHeader()
    header.setDefaultAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
    )
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setStretchLastSection(True)
    header.setMinimumSectionSize(93)
    table.setMinimumHeight(150)
    return table


class ConflictDialog(QDialog):
    def __init__(self, owner: QWidget, conflicts: tuple[Conflict, ...]) -> None:
        super().__init__(owner)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Review conflicting copies")
        self.resize(810, 440)
        scope = conflicts[0].folder.scope
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(12)
        layout.addWidget(label("Choose which copy to count", "title"))
        layout.addWidget(
            label(f"{scope.provider}   /   {scope.account}   ·   {scope.source}"),
        )
        self.events = QComboBox()
        self.events.setAccessibleName("Conflicting usage event")
        self.conflicts = conflicts
        for i, conflict in enumerate(self.conflicts, 1):
            state = "Choice saved" if conflict.selected else "Needs review"
            self.events.addItem(
                f"Event {i}    ·    {len(conflict.options)} copies    ·    {state}",
            )
        self.events.setCurrentIndex(
            next((i for i, c in enumerate(conflicts) if c.selected is None), 0),
        )
        layout.addWidget(self.events)
        self.copies = _table()
        layout.addWidget(self.copies, 1)
        help_text = label(
            "Select a row to count that copy once. Keydash remembers your choice "
            "and leaves the original files untouched.",
        )
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        buttons = QHBoxLayout()
        self.hint = label("")
        buttons.addWidget(self.hint, 1)
        self.cancel = QPushButton("Cancel")
        self.cancel.setObjectName("secondary")
        self.cancel.clicked.connect(self.reject)
        buttons.addWidget(self.cancel)
        self.save = QPushButton("Use selected copy")
        self.save.clicked.connect(self.accept)
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self.events.currentIndexChanged.connect(self.populate)
        self.copies.itemSelectionChanged.connect(self.update_selection)
        self.populate()

    @property
    def conflict(self) -> Conflict:
        return self.conflicts[self.events.currentIndex()]

    def populate(self) -> None:
        self.copies.clearSelection()
        self.copies.setRowCount(len(self.conflict.options))
        for row, option in enumerate(self.conflict.options):
            saved = option == self.conflict.selected
            for col, value in enumerate(_values(option, row + 1, saved=saved)):
                self.copies.setItem(row, col, QTableWidgetItem(value))
            if saved:
                self.copies.selectRow(row)
        self.update_selection()

    def choice(self) -> Choice | None:
        rows = self.copies.selectionModel().selectedRows()
        if not rows:
            return None
        return self.conflict, self.conflict.options[rows[0].row()]

    def update_selection(self) -> None:
        choice = self.choice()
        self.save.setEnabled(choice is not None and choice[1] != self.conflict.selected)
        if choice:
            usage = choice[1].usage
            self.hint.setText(
                f"{usage.inputs + usage.outputs:,} tokens on {choice[1].day}",
            )
        else:
            self.hint.setText("No copy selected")
