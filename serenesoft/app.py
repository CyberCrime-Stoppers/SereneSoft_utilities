"""Application bootstrap for SereneSoft Utilities."""

from __future__ import annotations

import sys

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from . import APP_NAME, ORG_NAME, __version__
from .main_window import MainWindow
from .theme import apply_theme


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")

    settings = QSettings(ORG_NAME, "SereneSoftUtilities")
    dark = settings.value("theme/dark", True, type=bool)
    apply_theme(app, dark)

    window = MainWindow(settings)
    window.show()
    return app.exec()
