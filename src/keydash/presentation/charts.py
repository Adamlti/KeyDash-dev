"""Local daily series. The charts never contact a provider."""

from datetime import date, timedelta

from PySide6.QtCore import QDate, QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from keydash.presentation.style import label

MINT = "#73e7c4"
BLUE = "#819fff"
GOLD = "#ffc880"
WEEK = 7
CAPTION_WIDTH = 90
type Point = tuple[int, int] | None


def money(micros: int) -> str:
    whole, fraction = divmod(abs(micros), 1_000_000)
    digits = f"{fraction:06d}".rstrip("0").ljust(2, "0")
    return ("-" if micros < 0 else "") + f"${whole:,}.{digits}"


class Period(QHBoxLayout):
    def __init__(self) -> None:
        super().__init__()
        self.days = QComboBox()
        for count in (7, 14, 30):
            self.days.addItem(f"{count} days", count)
        self.days.setCurrentIndex(1)
        self.end = QDateEdit()
        self.end.setCalendarPopup(True)
        self.end.setMinimumDate(QDate(1, 1, 30))
        self.end.setDisplayFormat("dd MMM yyyy")
        self.end.setDate(QDate.currentDate())
        self.addWidget(self.days)
        self.addWidget(label("through"))
        self.addWidget(self.end)

    def dates(self) -> list[date]:
        selected = self.end.date()
        end = date(selected.year(), selected.month(), selected.day())
        return [
            end - timedelta(days=offset)
            for offset in reversed(range(self.days.currentData()))
        ]


class Bars(QWidget):
    def __init__(self, *, currency: bool = False) -> None:
        super().__init__()
        self.currency = currency
        self.in_credits = False
        self.points: list[Point] = []
        self.dates: list[date] = []
        self.setMouseTracking(True)
        self.setMinimumHeight(104)

    def plot(self, days: list[date], values: list[Point]) -> None:
        self.dates = days
        self.points = values
        self.setToolTip("")
        self.update()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.Paint:
            self._render()
            return True
        if event.type() == QEvent.Type.MouseMove:
            self._hover(event)
        return super().event(event)

    def _value(self, pair: tuple[int, int]) -> str:
        if self.in_credits:
            return money(pair[0]).removeprefix("$")
        return money(pair[0]) if self.currency else f"{sum(pair):,}"

    def _hover(self, event) -> None:
        if not self.points:
            return
        step = self.width() / len(self.points)
        i = min(int(event.position().x() / step), len(self.points) - 1)
        pair = self.points[i]
        amount = "No report" if self.currency else "Unknown"
        if pair is not None:
            amount = self._value(pair)
            if pair[1]:
                amount += f"  ·  {pair[0]:,} in / {pair[1]:,} out"
        self.setToolTip(f"{self.dates[i]:%d %b %Y}   ·   {amount}")

    def _render(self) -> None:
        if not self.points:
            return
        painter = QPainter(self)
        try:
            self._paint(painter)
        finally:
            painter.end()

    def _paint(self, painter: QPainter) -> None:
        values = [sum(pair) for pair in self.points if pair is not None]
        low, high = min([0, *values]), max([0, *values])
        height = self.height() - 52
        scale = height / max(high - low, 1)
        zero = height + 24 + low * scale
        step = self.width() / len(self.points)
        width = min(step * 0.63, 38)
        painter.setPen(QColor("#344256"))
        painter.drawLine(0, int(zero), self.width(), int(zero))
        for i, pair in enumerate(self.points):
            x = step * (i + 0.5)
            self._bar(painter, QRectF(x - width / 2, zero, width, scale), pair)
            if i % max(1, len(self.points) // WEEK) == 0:
                caption = self.dates[i].strftime("%d %b")
                self._caption(painter, max(24, x), self.height() - 24, caption)
            if pair and sum(pair) and len(self.points) <= WEEK and step > CAPTION_WIDTH:
                text = self._value(pair)
                y = zero - max(0, sum(pair) * scale) - 21
                self._caption(painter, x, max(0, y), text)

    @staticmethod
    def _caption(painter: QPainter, x: float, y: float, text: str) -> None:
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#afc0d7"))
        painter.drawText(QRectF(x - 44, y, 88, 19), Qt.AlignmentFlag.AlignCenter, text)

    @staticmethod
    def _bar(painter: QPainter, area: QRectF, pair: Point) -> None:
        top = area.y()
        if pair is None:
            painter.fillRect(
                QRectF(area.x(), top - 4, area.width(), 4),
                QColor("#67748a"),
            )
            return
        if sum(pair) == 0:
            painter.fillRect(
                QRectF(area.x(), top - 2, area.width(), 2),
                QColor("#365750"),
            )
            return
        for amount, color in zip(pair, (MINT, BLUE), strict=True):
            if not amount:
                continue
            size = max(2, abs(amount) * area.height())
            if amount > 0:
                top -= size
            painter.fillRect(
                QRectF(area.x(), top, area.width(), size),
                QColor(color if amount > 0 else GOLD),
            )


class Chart(QFrame):
    def __init__(self, title: str, legend: str, *, currency: bool = False) -> None:
        super().__init__()
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 15, 24, 12)
        row = QHBoxLayout()
        self.title = label(title, "field")
        row.addWidget(self.title)
        self.amount = label("—", "title")
        row.addWidget(self.amount)
        row.addStretch()
        self.legend = label(legend)
        row.addWidget(self.legend)
        layout.addLayout(row)
        self.bars = Bars(currency=currency)
        layout.addWidget(self.bars, 1)

    def reset(self) -> None:
        self.bars.plot([], [])
        self.amount.setText("—")
