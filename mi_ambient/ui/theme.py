"""Dark theme stylesheet (QSS) and programmatically drawn tray icon."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

DARK_QSS = """
QMainWindow, QWidget#rootWidget {
    background-color: #12141a;
    color: #e6e9f0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QFrame#sidebar {
    background-color: #191c24;
    border-right: 1px solid #262b38;
}
QLabel#brandTitle {
    color: #f5f7fb;
    font-size: 17px;
    font-weight: 700;
    padding: 4px 0;
}
QLabel#brandSubtitle {
    color: #8b94a7;
    font-size: 11px;
}
QLabel#pageTitle {
    color: #f5f7fb;
    font-size: 20px;
    font-weight: 600;
}
QLabel#mutedText {
    color: #939db2;
    font-size: 12px;
}
QPushButton#navBtn {
    background-color: transparent;
    color: #c7cfdf;
    border: none;
    border-radius: 8px;
    padding: 10px 14px;
    text-align: left;
    font-weight: 500;
}
QPushButton#navBtn:hover {
    background-color: #232836;
    color: #ffffff;
}
QPushButton#navBtn:checked {
    background-color: #2d4373;
    color: #ffffff;
    font-weight: 600;
}
QGroupBox, QFrame#card {
    background-color: #1a1e28;
    border: 1px solid #2a3040;
    border-radius: 10px;
    margin-top: 10px;
    padding: 12px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 6px;
    color: #a9b4c9;
    font-weight: 600;
}
QPushButton {
    background-color: #252b3b;
    color: #e6e9f0;
    border: 1px solid #343c52;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #30384c;
    border-color: #4a5572;
}
QPushButton:pressed {
    background-color: #1f2432;
}
QPushButton:disabled {
    background-color: #1c202a;
    color: #5f6778;
    border-color: #252a36;
}
QPushButton#primaryBtn {
    background-color: #3b6fd8;
    border-color: #4a7de6;
    color: #ffffff;
}
QPushButton#primaryBtn:hover {
    background-color: #4a7de6;
}
QPushButton#dangerBtn {
    background-color: #6b252c;
    border-color: #8f323b;
    color: #ffe3e6;
}
QPushButton#dangerBtn:hover {
    background-color: #873039;
}
QLineEdit, QSpinBox {
    background-color: #12151d;
    color: #e6e9f0;
    border: 1px solid #32394c;
    border-radius: 6px;
    padding: 5px 8px;
}
QLineEdit:focus, QSpinBox:focus {
    border-color: #4a7de6;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #2b3142;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #4a7de6;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #eef2fa;
    border: 2px solid #4a7de6;
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 8px;
}
QCheckBox {
    color: #d6dce8;
    spacing: 8px;
}
QLabel#statusBar {
    color: #9ba5b9;
    font-size: 12px;
    padding: 4px 2px;
}
"""


def build_app_icon(color_hex: str = "#4a7de6") -> QIcon:
    """Create a crisp circular bulb tray/window icon without external files."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Outer glow circle
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color_hex))
    painter.drawEllipse(12, 8, 40, 40)

    # Inner highlight
    highlight = QColor("#ffffff")
    highlight.setAlpha(70)
    painter.setBrush(highlight)
    painter.drawEllipse(22, 16, 16, 16)

    # Bulb base
    painter.setBrush(QColor("#c7cfdf"))
    painter.drawRoundedRect(24, 46, 16, 10, 4, 4)

    painter.end()
    return QIcon(pixmap)
