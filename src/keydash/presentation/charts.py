"""Local daily series. The charts never contact a provider."""

from datetime import UTC, date, datetime, timedelta

from PySide6.QtCore import QDate, QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from keydash.application.accounting import PACIFIC
from keydash.application.services import KeyService, UsageService
from keydash.domain import KeyId, Totals
from keydash.presentation.style import label

MINT = "#73e7c4"
BLUE = "#819fff"
GOLD = "#ffc880"
WEEK = 7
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
        self.points: list[Point] = []
        self.dates: list[date] = []
        self.setMouseTracking(True)
        self.setMinimumHeight(117)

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

    def _hover(self, event) -> None:
        if not self.points:
            return
        step = self.width() / len(self.points)
        i = min(int(event.position().x() / step), len(self.points) - 1)
        pair = self.points[i]
        amount = "No report" if self.currency else "Unknown"
        if pair is not None:
            amount = money(pair[0]) if self.currency else f"{sum(pair):,}"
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
        height = self.height() - 38
        scale = height / max(high - low, 1)
        zero = height + 10 + low * scale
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
            if pair and sum(pair) and len(self.points) <= WEEK:
                text = money(pair[0]) if self.currency else f"{sum(pair):,}"
                y = zero - max(0, sum(pair) * scale) - 12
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
                QRectF(area.x(), top - 4, area.width(), 4), QColor("#67748a"),
            )
            return
        if sum(pair) == 0:
            painter.fillRect(
                QRectF(area.x(), top - 2, area.width(), 2), QColor("#365750"),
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
        row.addWidget(label(title, "field"))
        self.amount = label("—", "title")
        row.addWidget(self.amount)
        row.addStretch()
        row.addWidget(label(legend))
        layout.addLayout(row)
        self.bars = Bars(currency=currency)
        layout.addWidget(self.bars, 1)

    def reset(self) -> None:
        self.bars.plot([], [])
        self.amount.setText("—")


def _point(bucket: Totals | None) -> Point:
    if bucket is None:
        return (0, 0)
    if bucket.usage is None:
        return None
    return bucket.usage.inputs, bucket.usage.outputs


class Activity(QWidget):
    def __init__(self, keys: KeyService, usage: UsageService) -> None:
        super().__init__()
        self.keys = keys
        self.usage = usage
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 22, 38, 24)
        layout.setSpacing(14)
        layout.addWidget(label("Usage dashboard", "heading"))
        controls = QHBoxLayout()
        self.key = QComboBox()
        self.period = Period()
        controls.addWidget(self.key, 1)
        controls.addLayout(self.period)
        refresh = QPushButton("Refresh")
        refresh.setObjectName("secondary")
        controls.addWidget(refresh)
        layout.addLayout(controls)
        self.tokens = Chart("Tokens", "Mint   Input     /     Blue   Output")
        self.requests = Chart("Requests", "Completed tests recorded on this device")
        layout.addWidget(self.tokens, 3)
        layout.addWidget(self.requests, 2)
        self.note = label("")
        layout.addWidget(self.note)
        self.key.currentIndexChanged.connect(self._change_key)
        self.period.days.currentIndexChanged.connect(self.reload)
        self.period.end.dateChanged.connect(self.reload)
        refresh.clicked.connect(self.reload)

    def open_for(self, selected: KeyId | None) -> None:
        self.key.blockSignals(True)
        self.key.clear()
        try:
            saved = self.keys.keys()
            for item in saved:
                self.key.addItem(f"{item.name}  ·  {item.provider}  {item.mask}", item)
        except Exception:
            self._clear("Cannot read local keys.")
            return
        finally:
            self.key.blockSignals(False)
        for i in range(self.key.count()):
            if self.key.itemData(i).id == selected:
                self.key.setCurrentIndex(i)
        self._change_key()

    def _clear(self, message: str) -> None:
        self.tokens.reset()
        self.requests.reset()
        self.note.setText(message)

    def _change_key(self) -> None:
        key = self.key.currentData()
        zone = PACIFIC if key and key.provider == "Gemini" else UTC
        self.period.end.setDate(QDate(datetime.now(zone).date()))
        self.reload()

    def reload(self) -> None:
        key = self.key.currentData()
        if not key:
            self._clear("Add a key to start tracking usage.")
            return
        zone = PACIFIC if key.provider == "Gemini" else UTC
        try:
            buckets = self.usage.daily(key.id, zone)
        except Exception:
            self._clear("Cannot read local usage. Refresh to try again.")
            return
        days = self.period.dates()
        tokens = [_point(buckets.get(day)) for day in days]
        counts = [buckets[day].requests if day in buckets else 0 for day in days]
        total = sum(sum(pair) for pair in tokens if pair is not None)
        self.tokens.amount.setText("Unknown" if None in tokens else f"{total:,}")
        self.requests.amount.setText(f"{sum(counts):,}")
        self.tokens.bars.plot(days, tokens)
        self.requests.bars.plot(days, [(count, 0) for count in counts])
        prefix = (
            "Local usage" if sum(counts) else "No local requests during this period"
        )
        self.note.setText(
            f"{prefix}  ·  {zone} days  ·  Gray = unknown  ·  Hover for totals",
        )
