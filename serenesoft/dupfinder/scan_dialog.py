"""Scan setup dialog for the Duplicate File Finder.

A small popup that lets the user build the "scan set": any mix of folders and
individual files. Folders are walked (optionally recursively); files are
scanned as-is. The dialog only collects choices — the page does the scan and
persists the settings.

Note: Qt's folder picker only returns one folder per dialog on Linux, so
multi-folder selection is done by adding folders one at a time or by dragging
several folders onto the list at once.
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..utils import human_size


class _DropListWidget(QListWidget):
    """A list that accepts local file/folder drops and Delete-key removal."""

    def __init__(self, on_drop, on_delete, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_drop = on_drop
        self._on_delete = on_delete
        self.setAcceptDrops(True)
        self.setDragDropMode(QListWidget.DragDropMode.DropOnly)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API name
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self._on_drop(paths)
            event.acceptProposedAction()
        else:
            event.ignore()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API name
        from PySide6.QtGui import QKeySequence

        if event.matches(QKeySequence.StandardKey.Delete):
            self._on_delete()
            return
        super().keyPressEvent(event)


class ScanSetupDialog(QDialog):
    """Popup that collects scan roots + scan options."""

    def __init__(
        self,
        roots: list[str] | None = None,
        min_size_kb: int = 1,
        include_hidden: bool = True,
        recursive: bool = True,
        follow_symlinks: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Set Up Duplicate Scan")
        self.setMinimumSize(560, 460)

        self._roots: list[str] = []
        self._seen: set[str] = set()
        self._buttons = None

        outer = QVBoxLayout(self)

        intro = QLabel(
            "Choose folders and/or files to compare. Files are matched by size "
            "first and only hashed when a size twin exists."
        )
        intro.setObjectName("subtitle")
        intro.setWordWrap(True)
        outer.addWidget(intro)

        # ---- locations card ------------------------------------------------
        locations = QGroupBox("Locations to scan")
        loc_layout = QVBoxLayout(locations)

        self._list = _DropListWidget(self._on_drop_paths, self._on_remove_selected)
        self._list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self._list.setMinimumHeight(150)
        loc_layout.addWidget(self._list, 1)

        hint = QLabel("Tip: drag folders or files here to add them all at once.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        loc_layout.addWidget(hint)

        btn_row = QHBoxLayout()
        add_folder = QPushButton("Add Folder…")
        add_folder.clicked.connect(self._on_add_folder)
        btn_row.addWidget(add_folder)

        add_files = QPushButton("Add Files…")
        add_files.clicked.connect(self._on_add_files)
        btn_row.addWidget(add_files)

        remove_btn = QPushButton("Remove Selected")
        remove_btn.clicked.connect(self._on_remove_selected)
        btn_row.addWidget(remove_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self._on_clear)
        btn_row.addWidget(clear_btn)
        btn_row.addStretch(1)
        loc_layout.addLayout(btn_row)

        self._summary = QLabel("No locations selected yet.")
        self._summary.setObjectName("muted")
        loc_layout.addWidget(self._summary)

        outer.addWidget(locations, 1)

        # ---- options card --------------------------------------------------
        options = QGroupBox("Options")
        opt_layout = QVBoxLayout(options)

        size_row = QHBoxLayout()
        self._min_box = QCheckBox("Ignore files smaller than")
        self._min_box.setChecked(min_size_kb > 0)
        size_row.addWidget(self._min_box)

        self._min_spin = QSpinBox()
        self._min_spin.setRange(1, 1024 * 1024)
        self._min_spin.setValue(max(min_size_kb, 1))
        self._min_spin.setSuffix(" KB")
        self._min_spin.setFixedWidth(120)
        self._min_spin.setEnabled(min_size_kb > 0)
        self._min_box.toggled.connect(self._min_spin.setEnabled)
        size_row.addWidget(self._min_spin)
        size_row.addStretch(1)
        opt_layout.addLayout(size_row)

        self._recursive_box = QCheckBox("Include subfolders (recursive)")
        self._recursive_box.setChecked(recursive)
        opt_layout.addWidget(self._recursive_box)

        self._hidden_box = QCheckBox("Include hidden files and folders")
        self._hidden_box.setChecked(include_hidden)
        opt_layout.addWidget(self._hidden_box)

        self._symlink_box = QCheckBox("Follow symbolic links")
        self._symlink_box.setChecked(follow_symlinks)
        opt_layout.addWidget(self._symlink_box)

        outer.addWidget(options)

        # ---- dialog buttons ------------------------------------------------
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Start Scan")
        ok.setProperty("class", "primary")
        ok.setAutoDefault(True)
        ok.setDefault(True)
        ok.setEnabled(bool(roots))
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("Cancel")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self._buttons = buttons

        for root in roots or []:
            self._add_path(root)

    # -- results ------------------------------------------------------------

    def roots(self) -> list[str]:
        return list(self._roots)

    def min_size_bytes(self) -> int:
        return self._min_spin.value() * 1024 if self._min_box.isChecked() else 0

    def include_hidden(self) -> bool:
        return self._hidden_box.isChecked()

    def recursive(self) -> bool:
        return self._recursive_box.isChecked()

    def follow_symlinks(self) -> bool:
        return self._symlink_box.isChecked()

    # -- drag & drop ---------------------------------------------------------

    def _on_drop_paths(self, paths: list[str]) -> None:
        for path in paths:
            self._add_path(path)

    # -- list management -----------------------------------------------------

    def _add_path(self, path: str) -> bool:
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.exists(path):
            return False
        if path in self._seen:
            return False
        self._seen.add(path)

        is_dir = os.path.isdir(path)
        kind = "Folder" if is_dir else "File"
        item = QListWidgetItem()
        if is_dir:
            item.setText(f"Folder    {path}")
        else:
            try:
                size = human_size(os.path.getsize(path))
            except OSError:
                size = "?"
            item.setText(f"File      {path}   ({size})")
        item.setData(Qt.ItemDataRole.UserRole, path)
        item.setData(Qt.ItemDataRole.UserRole + 1, kind)
        item.setToolTip(path)
        self._list.addItem(item)
        self._roots.append(path)
        self._refresh_summary()
        return True

    def _on_add_folder(self) -> None:
        start = self._last_dir()
        folder = QFileDialog.getExistingDirectory(self, "Choose folder to scan", start)
        if folder:
            self._add_path(folder)

    def _on_add_files(self) -> None:
        start = self._last_dir()
        files, _ = QFileDialog.getOpenFileNames(self, "Choose files to scan", start)
        for path in files:
            self._add_path(path)

    def _last_dir(self) -> str:
        if self._roots:
            last = self._roots[-1]
            return last if os.path.isdir(last) else os.path.dirname(last)
        return os.path.expanduser("~")

    def _on_remove_selected(self) -> None:
        for item in self._list.selectedItems():
            row = self._list.row(item)
            path = item.data(Qt.ItemDataRole.UserRole)
            self._list.takeItem(row)
            if path in self._roots:
                self._roots.remove(path)
                self._seen.discard(path)
        self._refresh_summary()

    def _on_clear(self) -> None:
        self._list.clear()
        self._roots.clear()
        self._seen.clear()
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        folders = sum(1 for p in self._roots if os.path.isdir(p))
        files = len(self._roots) - folders
        if not self._roots:
            self._summary.setText("No locations selected yet.")
        else:
            parts = []
            if folders:
                parts.append(f"{folders} folder{'s' if folders != 1 else ''}")
            if files:
                parts.append(f"{files} file{'s' if files != 1 else ''}")
            self._summary.setText(f"{len(self._roots)} location(s) · " + " · ".join(parts))
        ok = (
            self._buttons.button(QDialogButtonBox.StandardButton.Ok)
            if self._buttons is not None
            else None
        )
        if ok is not None:
            ok.setEnabled(bool(self._roots))

    def _on_accept(self) -> None:
        if not self._roots:
            QMessageBox.information(
                self, "Nothing selected", "Add at least one folder or file to scan."
            )
            return
        self.accept()
