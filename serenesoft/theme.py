"""Serene theme: calm-dusk dark theme by default, soft-light alternative.

Colours follow the Serene palette: sage/pine greens as the base, a violet
accent for secondary highlights.
"""

from __future__ import annotations

from string import Template

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

_DARK = {
    "bg": "#101713",
    "panel": "#16211b",
    "panel_alt": "#1c2a22",
    "border": "#27392f",
    "text": "#e8f1ec",
    "muted": "#98b2a4",
    "accent": "#35a87d",
    "accent_hover": "#46c194",
    "accent_text": "#08140e",
    "danger": "#e26d6d",
    "danger_hover": "#ef8585",
    "selection": "#22463a",
    "input": "#0d1410",
    "hover": "#1e3229",
    "purple": "#9a8bff",
}

_LIGHT = {
    "bg": "#f3f7f4",
    "panel": "#ffffff",
    "panel_alt": "#e9f0eb",
    "border": "#cfdcd3",
    "text": "#18251d",
    "muted": "#5a7466",
    "accent": "#2c8c66",
    "accent_hover": "#237454",
    "accent_text": "#ffffff",
    "danger": "#c54444",
    "danger_hover": "#a93636",
    "selection": "#cfe9db",
    "input": "#ffffff",
    "hover": "#e3efe7",
    "purple": "#6d4aff",
}

_QSS = Template(
    """
QPushButton {
    background-color: $panel_alt;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 7px 14px;
}
QPushButton:hover { background-color: $hover; }
QPushButton:pressed { background-color: $selection; }
QPushButton:disabled { color: $muted; }

QPushButton[class="primary"] {
    background-color: $accent;
    border-color: $accent;
    color: $accent_text;
    font-weight: 600;
}
QPushButton[class="primary"]:hover {
    background-color: $accent_hover;
    border-color: $accent_hover;
}
QPushButton[class="primary"]:disabled {
    background-color: $panel_alt;
    border-color: $border;
    color: $muted;
}

QPushButton[class="danger"] {
    background-color: $danger;
    border-color: $danger;
    color: #ffffff;
    font-weight: 600;
}
QPushButton[class="danger"]:hover {
    background-color: $danger_hover;
    border-color: $danger_hover;
}

QLineEdit, QSpinBox, QComboBox {
    background-color: $input;
    color: $text;
    border: 1px solid $border;
    border-radius: 7px;
    padding: 5px 8px;
    selection-background-color: $accent;
    selection-color: $accent_text;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border: 1px solid $accent; }

QCheckBox { spacing: 8px; }

QGroupBox {
    background-color: $panel;
    border: 1px solid $border;
    border-radius: 10px;
    margin-top: 12px;
    padding: 14px 10px 10px 10px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: $muted;
}
QGroupBox QLabel, QGroupBox QCheckBox { font-weight: 400; }

QTreeWidget {
    background-color: $panel;
    alternate-background-color: $panel_alt;
    color: $text;
    border: 1px solid $border;
    border-radius: 10px;
    outline: 0;
}
QTreeWidget::item { padding: 3px 2px; }
QTreeWidget::item:selected { background-color: $selection; color: $text; }

QHeaderView::section {
    background-color: $panel_alt;
    color: $muted;
    border: none;
    border-bottom: 1px solid $border;
    padding: 6px 8px;
    font-weight: 600;
}

QProgressBar {
    background-color: $panel_alt;
    border: none;
    border-radius: 6px;
    color: $muted;
    text-align: center;
    font-size: 10px;
}
QProgressBar::chunk { background-color: $accent; border-radius: 6px; }

QFrame#sidebarPane {
    background-color: $panel;
    border-right: 1px solid $border;
}

QListWidget {
    background-color: $input;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 4px;
    outline: 0;
}
QListWidget::item { padding: 4px 6px; border-radius: 5px; }
QListWidget::item:selected { background-color: $selection; color: $text; }

QListWidget#nav {
    background-color: transparent;
    border: none;
    font-size: 14px;
    padding: 0;
}
QListWidget#nav::item {
    padding: 9px 10px;
    border-radius: 8px;
    margin: 2px 1px;
    color: $text;
}
QListWidget#nav::item:hover:!selected { background-color: $hover; }
QListWidget#nav::item:selected { background-color: $selection; color: $text; }
QListWidget#nav::item:disabled { color: $muted; }

QLabel#logo { font-size: 20px; font-weight: 700; color: $accent; }
QLabel#title { font-size: 26px; font-weight: 700; }
QLabel#subtitle { font-size: 14px; color: $muted; }
QLabel#muted { color: $muted; }
QLabel#badge_ok { color: $accent; font-weight: 700; }
QLabel#badge_wait { color: $muted; font-weight: 700; }
QLabel#preview {
    background-color: $panel_alt;
    border: 1px solid $border;
    border-radius: 8px;
    color: $muted;
}

QScrollArea { border: none; background: transparent; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical {
    background: $border;
    border-radius: 5px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal {
    background: $border;
    border-radius: 5px;
    min-width: 30px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QToolTip {
    background-color: $panel;
    color: $text;
    border: 1px solid $border;
    padding: 4px;
}
"""
)


def stylesheet(dark: bool) -> str:
    return _QSS.safe_substitute(_DARK if dark else _LIGHT)


def apply_theme(app: QApplication, dark: bool) -> None:
    """Apply palette + stylesheet to the whole application."""
    colours = _DARK if dark else _LIGHT

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(colours["bg"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(colours["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(colours["input"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(colours["panel_alt"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(colours["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(colours["panel_alt"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(colours["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(colours["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(colours["accent_text"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(colours["muted"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(colours["panel"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(colours["text"]))
    palette.setColor(QPalette.ColorRole.Link, QColor(colours["purple"]))

    app.setPalette(palette)
    app.setStyleSheet(stylesheet(dark))
