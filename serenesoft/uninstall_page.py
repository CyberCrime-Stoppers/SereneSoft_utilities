"""Package Uninstaller page: list installed packages and remove them.

Shows one combined list of installed packages from every package manager
present on the machine (dpkg/APT, rpm/DNF, pacman, flatpak, snap).  Select a
package to see its details; **Remove selected** deletes it (a confirmation
dialog is always shown).  Packages whose removal needs administrator rights
are removed through ``pkexec`` (a normal password dialog) when possible —
otherwise the exact ``sudo …`` command is shown for the user to run.
"""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .uninstall_engine import (
    BACKEND_LABELS,
    Package,
    PackageSnapshot,
    describe_remove,
)
from .uninstall_worker import PackageRefreshJob, PackageRemoveJob
from .utils import human_size


class UninstallPage(QWidget):
    def __init__(self, settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._job: PackageRefreshJob | None = None
        self._remove_job: PackageRemoveJob | None = None
        self._snapshot: PackageSnapshot | None = None
        self._items: dict[tuple[str, str], QTreeWidgetItem] = {}

        self._build_ui()
        self._refresh()

    # -- UI ------------------------------------------------------------------

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)

        header = QLabel("Package Uninstaller")
        header.setObjectName("title")
        outer.addWidget(header)

        sub = QLabel(
            "Browse installed packages (APT, RPM, Pacman, Flatpak, Snap) and "
            "remove what you no longer need. Removing a system package needs "
            "administrator rights — the app asks for them with a normal "
            "password dialog."
        )
        sub.setObjectName("subtitle")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        options = QGroupBox("Packages")
        opt_layout = QVBoxLayout(options)

        row = QHBoxLayout()
        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.setProperty("class", "primary")
        self._refresh_btn.clicked.connect(self._on_refresh)
        row.addWidget(self._refresh_btn)

        row.addWidget(QLabel("Source:"))
        self._backend_combo = QComboBox()
        self._backend_combo.addItem("All sources", "")
        self._backend_combo.currentIndexChanged.connect(self._apply_filter)
        row.addWidget(self._backend_combo)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Search packages…")
        self._search.textChanged.connect(self._apply_filter)
        row.addWidget(self._search, 1)

        opt_layout.addLayout(row)

        self._status = QLabel("Ready.")
        self._status.setObjectName("muted")
        self._status.setWordWrap(True)
        opt_layout.addWidget(self._status)

        outer.addWidget(options)

        self._summary = QLabel("No packages loaded yet.")
        self._summary.setObjectName("subtitle")
        outer.addWidget(self._summary)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Package", "Version", "Source", "Size", "Description"])
        self._tree.setAlternatingRowColors(True)
        self._tree.setRootIsDecorated(False)
        self._tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        self._tree.header().setStretchLastSection(False)
        self._tree.header().setSectionResizeMode(0, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.header().setSectionResizeMode(1, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.header().setSectionResizeMode(2, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.header().setSectionResizeMode(3, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.header().setSectionResizeMode(4, self._tree.header().ResizeMode.Stretch)
        self._tree.itemSelectionChanged.connect(self._on_selection)
        outer.addWidget(self._tree, 1)

        self._detail = QLabel("Select a package to see its details and the command that would remove it.")
        self._detail.setObjectName("muted")
        self._detail.setWordWrap(True)
        self._detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        outer.addWidget(self._detail)

        actions = QHBoxLayout()
        self._remove_btn = QPushButton("Remove selected")
        self._remove_btn.setProperty("class", "danger")
        self._remove_btn.setEnabled(False)
        self._remove_btn.clicked.connect(self._on_remove)
        actions.addWidget(self._remove_btn)

        self._purge_btn = QPushButton("Purge selected (also remove config)")
        self._purge_btn.setEnabled(False)
        self._purge_btn.clicked.connect(self._on_purge)
        actions.addWidget(self._purge_btn)

        actions.addStretch(1)
        outer.addLayout(actions)

    # -- refresh -------------------------------------------------------------

    def _on_refresh(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        if self._job is not None:
            return
        self._refresh_btn.setEnabled(False)
        self._status.setText("Reading installed packages…")
        job = PackageRefreshJob(self)
        job.staged.connect(self._status.setText)
        job.finished.connect(self._on_refresh_finished)
        self._job = job
        job.start()

    def _on_refresh_finished(self, snapshot: PackageSnapshot) -> None:
        job = self._job
        self._job = None
        if job is not None:
            job.wait()
            job.deleteLater()
        self._refresh_btn.setEnabled(True)
        self._snapshot = snapshot

        notes = " · ".join(snapshot.notes)
        self._status.setText(
            f"{len(snapshot.packages)} package(s) installed"
            + (f" · {notes}" if notes else "")
        )

        self._rebuild_backend_combo(snapshot)
        self._populate()
        self._on_selection()

    def _rebuild_backend_combo(self, snapshot: PackageSnapshot) -> None:
        current = self._backend_combo.currentData()
        self._backend_combo.blockSignals(True)
        try:
            self._backend_combo.clear()
            self._backend_combo.addItem("All sources", "")
            seen: list[str] = []
            counts: dict[str, int] = {}
            for package in snapshot.packages:
                counts[package.backend] = counts.get(package.backend, 0) + 1
                if package.backend not in seen:
                    seen.append(package.backend)
            for backend in seen:
                label = BACKEND_LABELS.get(backend, backend)
                self._backend_combo.addItem(f"{label} ({counts[backend]})", backend)
            index = self._backend_combo.findData(current)
            if index >= 0:
                self._backend_combo.setCurrentIndex(index)
        finally:
            self._backend_combo.blockSignals(False)

    # -- list ----------------------------------------------------------------

    def _populate(self) -> None:
        self._tree.clear()
        self._items.clear()
        packages = self._snapshot.packages if self._snapshot else []
        for package in packages:
            item = QTreeWidgetItem([
                package.name,
                package.version,
                package.label + (f" ({package.scope})" if package.scope else ""),
                human_size(package.size_bytes) if package.size_bytes else "—",
                package.description,
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, package)
            item.setToolTip(0, package.name)
            item.setToolTip(4, package.description)
            self._tree.addTopLevelItem(item)
            self._items[(package.backend, package.name)] = item
        self._apply_filter()

    def _apply_filter(self) -> None:
        backend = self._backend_combo.currentData() or ""
        needle = self._search.text().strip().lower()
        visible = 0
        for (pkg_backend, name), item in self._items.items():
            package = item.data(0, Qt.ItemDataRole.UserRole)
            if not isinstance(package, Package):
                continue
            matches = (not backend or pkg_backend == backend) and (
                not needle
                or needle in package.name.lower()
                or needle in package.description.lower()
            )
            item.setHidden(not matches)
            if matches:
                visible += 1
        total = len(self._items)
        if total:
            self._summary.setText(
                f"Showing {visible} of {total} package(s)"
                + (" — filtered" if visible != total else "")
            )
        else:
            self._summary.setText("No packages loaded yet.")

    # -- selection -----------------------------------------------------------

    def _selected_package(self) -> Package | None:
        items = self._tree.selectedItems()
        if not items:
            return None
        package = items[0].data(0, Qt.ItemDataRole.UserRole)
        return package if isinstance(package, Package) else None

    def _on_selection(self) -> None:
        package = self._selected_package()
        busy = self._remove_job is not None
        if package is None:
            self._detail.setText(
                "Select a package to see its details and the command that would remove it."
            )
            self._remove_btn.setEnabled(False)
            self._purge_btn.setEnabled(False)
            return
        lines = [
            f"{package.name}  —  {package.version}" if package.version else package.name,
            f"Source: {package.label}"
            + (f" ({package.scope})" if package.scope else ""),
        ]
        if package.size_bytes:
            lines.append(f"Installed size: {human_size(package.size_bytes)}")
        if package.description:
            lines.append(package.description)
        lines.append("")
        lines.append(f"Remove command: {describe_remove(package)}")
        self._detail.setText("\n".join(lines))
        self._remove_btn.setEnabled(not busy)
        self._purge_btn.setEnabled(not busy and package.backend != "snap")

    # -- removing ------------------------------------------------------------

    def _on_remove(self) -> None:
        self._confirm_and_remove(purge=False)

    def _on_purge(self) -> None:
        self._confirm_and_remove(purge=True)

    def _confirm_and_remove(self, purge: bool) -> None:
        if self._remove_job is not None:
            return
        package = self._selected_package()
        if package is None:
            return

        verb = "Purge" if purge else "Remove"
        extra = "\n\nIts configuration files will also be deleted." if purge else ""
        answer = QMessageBox.question(
            self,
            f"{verb} package",
            f"{verb} “{package.name}” ({package.version})?{extra}\n\n"
            f"Command: {describe_remove(package, purge)}\n\n"
            "If administrator rights are needed you will be asked for your "
            "password.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Ok:
            return

        self._status.setText(f"Removing {package.name}…")
        self._remove_btn.setEnabled(False)
        self._purge_btn.setEnabled(False)
        self._refresh_btn.setEnabled(False)

        job = PackageRemoveJob(package, purge, self)
        job.finished.connect(self._on_remove_finished)
        self._remove_job = job
        job.start()

    def _on_remove_finished(self, ok: bool, message: str) -> None:
        job = self._remove_job
        self._remove_job = None
        if job is not None:
            job.wait()
            job.deleteLater()
        self._refresh_btn.setEnabled(True)
        self._status.setText(message)
        if not ok:
            QMessageBox.warning(self, "Could not remove package", message)
        self._refresh()

    # -- lifecycle -----------------------------------------------------------

    def shutdown(self) -> None:
        job = self._job
        if job is not None:
            job.wait(10000)
            self._job = None
        remove_job = self._remove_job
        if remove_job is not None:
            remove_job.wait(30000)
            self._remove_job = None
