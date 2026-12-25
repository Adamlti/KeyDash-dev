"""Small, resolution-independent marks and the desktop palette."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel

STYLE = """
QWidget { color: #f1f5f9; font: 14px "Segoe UI"; }
QWidget#dashboard, QDialog { background: #0d121a; }
QFrame#bar { background: #111822; border-bottom: 1px solid #273240; }
QFrame#card { background: #171f2b; border: 1px solid #303c4c; border-radius: 18px; }
QFrame#rule { background: #303b4a; }
QLabel { background: transparent; }
QLabel#brand { font-size: 21px; font-weight: 700; letter-spacing: -0.6px; }
QLabel#heading { font-size: 30px; font-weight: 700; letter-spacing: -1px; }
QLabel#title { font-size: 20px; font-weight: 600; }
QLabel#small { font-size: 13px; color: #a4b4c9; }
QLabel#mask { color: #b5c4da; font: 15px "Consolas"; }
QLabel#value { font-size: 25px; font-weight: 600; }
QLabel#spend { font-size: 25px; font-weight: 600; color: #72e4c4; }
QLabel#badge { background: #14322f; color: #80e8c7; border: 1px solid #28504a;
    padding: 5px 12px; font-size: 12px; font-weight: 600; border-radius: 14px; }
QLabel#field { font-weight: 600; }
QLabel#status { color: #7ce5c7; font-size: 13px; }
QLabel#error { color: #ffaaa4; font-size: 13px; }
QDateEdit { background: #0e151f; border: 1px solid #39475c;
    padding: 0 10px; border-radius: 9px; min-height: 44px; min-width: 125px; }
QCalendarWidget QWidget { background: #172331; color: #e4edf8; }
QCalendarWidget QAbstractItemView { selection-background-color: #247761; }
QComboBox QLineEdit { border: none; padding: 0; min-height: 28px; }
QPushButton#nav { font-size: 14px; padding: 0 18px; min-height: 36px;
    color: #acbfd5; background: transparent; }
QPushButton#nav:checked { color: #7ae4c9; background: #193633; }
QPushButton#nav:hover { background: #263447; }
QLineEdit, QComboBox { background: #0e151f; border: 1px solid #39475c;
    border-radius: 9px; padding: 0 14px; min-height: 44px;
    selection-background-color: #287361; }
QLineEdit:focus, QComboBox:focus { border-color: #66d9ba; }
QComboBox QAbstractItemView { background: #171f2b;
    selection-background-color: #28504a; }
QPushButton { color: #09231f; background: #72e4c4; font-weight: 600;
    min-height: 44px; padding: 0 22px; border: none; border-radius: 9px; }
QPushButton:hover { background: #9bf1d8; }
QPushButton:pressed { background: #53c6a8; }
QPushButton:disabled { color: #8696a9; background: #293442; }
QPushButton#secondary { color: #e4edf8; background: #1b2533;
    min-height: 38px; padding: 0 16px; border: 1px solid #39465a; }
QPushButton#secondary:hover { background: #263447; }
QPushButton#secondary:disabled { color: #8292a6; }
QPushButton:focus { border: 1px solid #b0e4f1; }
"""


def label(text: str, role: str = "small") -> QLabel:
    widget = QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(role)
    widget.setText(text)
    return widget


def mark(*, brand: bool) -> QLabel:
    size = 34 if brand else 50
    image = QPixmap(size * 2, size * 2)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 48, size / 48)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#72e4c4" if brand else "#223a40"))
    painter.drawRoundedRect(0, 0, 48, 48, 13, 13)
    pen = QPen(QColor("#0b2523" if brand else "#77e5c6"))
    pen.setWidthF(3.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if brand:
        for x, y in [(13, 27), (23, 19), (33, 12)]:
            painter.drawLine(x, y, x, 35)
    else:
        painter.drawEllipse(QPointF(29, 19), 7, 7)
        painter.drawLine(24, 24, 13, 35)
        painter.drawLine(16, 32, 19, 35)
        painter.drawLine(20, 28, 22, 30)
    painter.end()
    icon = QLabel()
    icon.setPixmap(image)
    return icon
