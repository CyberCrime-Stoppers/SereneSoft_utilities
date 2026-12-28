"""Main window: sidebar navigation + stacked pages."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__
from .cleanup_page import CleanupPage
from .dupfinder import DuplicateFinderPage
from .malware_page import MalwarePage
from .registry import MODULES
from .startup_page import StartupPage
from .theme import apply_theme
from .uninstall_page import UninstallPage


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 760)
        self.setMinimumSize(900, 620)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- sidebar -----------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("sidebarPane")
        sidebar.setFixedWidth(248)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 18, 14, 14)
        side_layout.setSpacing(10)

        logo = QLabel("SereneSoft")
        logo.setObjectName("logo")
        side_layout.addWidget(logo)

        tagline = QLabel("Utilities")
        tagline.setObjectName("subtitle")
        side_layout.addWidget(tagline)

        self._nav = QListWidget()
        self._nav.setObjectName("nav")
        self._nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._nav.currentRowChanged.connect(self._on_nav)
        side_layout.addWidget(self._nav, 1)

        self._theme_btn = QPushButton("Switch to light theme")
        self._theme_btn.setCheckable(False)
        self._theme_btn.clicked.connect(self._on_toggle_theme)
        side_layout.addWidget(self._theme_btn)

        version = QLabel(f"v{__version__}")
        version.setObjectName("muted")
        version.setAlignment(Qt.AlignmentFlag.AlignRight)
        side_layout.addWidget(version)

        outer.addWidget(sidebar)

        # ---- pages -------------------------------------------------------
        self._stack = QStackedWidget()
        self._pages: dict[str, QWidget] = {}

        self._dashboard = self._build_dashboard()
        self._stack.addWidget(self._dashboard)
        self._pages["dashboard"] = self._dashboard

        self._add_nav("Dashboard", "dashboard")
        self._nav.addItem(QListWidgetItem("──────────"))
        self._nav.item(self._nav.count() - 1).setFlags(Qt.ItemFlag.NoItemFlags)

        for module in MODULES:
            item = QListWidgetItem(module.name if module.available else f"{module.name}  · soon")
            item.setData(Qt.ItemDataRole.UserRole, module.key)
            self._nav.addItem(item)
            if module.available:
                page = self._build_page(module.key)
                self._stack.addWidget(page)
                self._pages[module.key] = page
            else:
                item.setFlags(Qt.ItemFlag.NoItemFlags)

        outer.addWidget(self._stack, 1)

        self._dark = self._settings.value("theme/dark", True, type=bool)
        self._update_theme_label()
        self._nav.setCurrentRow(0)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        """Give pages a chance to stop background threads before teardown.

        Quitting while a scan thread is still running destroys a live QThread,
        which crashes the process ("Segmentation fault (core dumped)") on exit.
        """
        for page in self._pages.values():
            shutdown = getattr(page, "shutdown", None)
            if callable(shutdown):
                shutdown()
        super().closeEvent(event)

    def _add_nav(self, label: str, key: str) -> None:
        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, key)
        self._nav.addItem(item)

    def _build_page(self, key: str) -> QWidget:
        if key == "dupfinder":
            return DuplicateFinderPage(self._settings)
        if key == "cleanup":
            return CleanupPage(self._settings)
        if key == "malware":
            return MalwarePage(self._settings)
        if key == "startup":
            return StartupPage(self._settings)
        if key == "uninstall":
            return UninstallPage(self._settings)
        raise KeyError(key)

    def _build_dashboard(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(30, 26, 30, 24)
        layout.setSpacing(10)

        title = QLabel("Welcome to SereneSoft Utilities")
        title.setObjectName("title")
        layout.addWidget(title)

        subtitle = QLabel(
            "A calm, privacy-respecting maintenance suite for Linux. "
            "Everything runs locally — no telemetry, no accounts."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        layout.addSpacing(14)

        for module in MODULES:
            card = QFrame()
            card.setFrameShape(QFrame.Shape.StyledPanel)
            card.setStyleSheet("")
            row = QHBoxLayout(card)
            row.setContentsMargins(18, 14, 18, 14)

            info = QVBoxLayout()
            name = QLabel(module.name)
            name.setStyleSheet("font-size: 16px; font-weight: 600;")
            info.addWidget(name)
            blurb = QLabel(module.blurb)
            blurb.setObjectName("muted")
            blurb.setWordWrap(True)
            info.addWidget(blurb)
            row.addLayout(info, 1)

            badge = QLabel("Ready" if module.available else "Planned")
            badge.setObjectName("badge_ok" if module.available else "badge_wait")
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)

            layout.addWidget(card)

        layout.addStretch(1)
        return container

    # -- navigation --------------------------------------------------------

    def _on_nav(self, row: int) -> None:
        item = self._nav.item(row)
        if item is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if key is None:
            # separator: move to the next selectable row
            self._nav.setCurrentRow(self._find_next_selectable(row))
            return
        self._stack.setCurrentWidget(self._pages[key])

    def _find_next_selectable(self, row: int) -> int:
        for i in range(row + 1, self._nav.count()):
            if self._nav.item(i).flags() & Qt.ItemFlag.ItemIsEnabled:
                return i
        return row

    # -- theme -------------------------------------------------------------

    def _on_toggle_theme(self) -> None:
        from PySide6.QtWidgets import QApplication

        self._dark = not self._dark
        self._settings.setValue("theme/dark", self._dark)
        apply_theme(QApplication.instance(), self._dark)
        self._update_theme_label()

    def _update_theme_label(self) -> None:
        self._theme_btn.setText("Switch to light theme" if self._dark else "Switch to dark theme")
