"""Duplicate File Finder page."""

from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..utils import human_size
from .engine import DuplicateFinder, DuplicateGroup, FindResult
from .worker import DuplicateScanJob


class DuplicateFinderPage(QWidget):
    def __init__(self, settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._job: DuplicateScanJob | None = None
        self._result: FindResult | None = None
        self._items: dict[str, QTreeWidgetItem] = {}
        self._items_for_group: dict[str, QTreeWidgetItem] = {}

        self._build_ui()
        self._restore_settings()

    # -- UI ---------------------------------------------------------------

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)

        header = QLabel("Duplicate File Finder")
        header.setObjectName("title")
        outer.addWidget(header)

        sub = QLabel(
            "Scan folders for identical files by content hash. Nothing is deleted "
            "until you pick it and confirm."
        )
        sub.setObjectName("subtitle")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        # ---- options card ------------------------------------------------
        options = QGroupBox("Scan")
        grid = QVBoxLayout(options)

        root_row = QHBoxLayout()
        root_row.addWidget(QLabel("Folder:"))
        self._root_edit = QLineEdit()
        self._root_edit.setPlaceholderText(os.path.expanduser("~"))
        self._root_edit.returnPressed.connect(self._on_scan)
        root_row.addWidget(self._root_edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._on_browse)
        root_row.addWidget(browse)
        grid.addLayout(root_row)

        opts_row = QHBoxLayout()
        self._min_size_box = QCheckBox("Min size (KB):")
        self._min_size_box.setChecked(True)
        self._min_size_spin = QLineEdit("1")
        self._min_size_spin.setFixedWidth(70)
        self._min_size_spin.setValidator(self._int_validator())
        opts_row.addWidget(self._min_size_box)
        opts_row.addWidget(self._min_size_spin)
        self._hidden_box = QCheckBox("Include hidden files")
        self._hidden_box.setChecked(True)
        opts_row.addWidget(self._hidden_box)
        opts_row.addStretch(1)
        grid.addLayout(opts_row)

        btn_row = QHBoxLayout()
        self._scan_btn = QPushButton("Scan")
        self._scan_btn.setProperty("class", "primary")
        self._scan_btn.clicked.connect(self._on_scan)
        btn_row.addWidget(self._scan_btn)
        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._on_stop)
        btn_row.addWidget(self._stop_btn)
        btn_row.addStretch(1)
        grid.addLayout(btn_row)

        self._progress = QProgressBar()
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._progress.setTextVisible(True)
        grid.addWidget(self._progress)

        self._status = QLabel("Ready.")
        self._status.setObjectName("muted")
        self._status.setWordWrap(True)
        grid.addWidget(self._status)

        outer.addWidget(options)

        # ---- results -----------------------------------------------------
        self._summary = QLabel("No scan yet.")
        self._summary.setObjectName("subtitle")
        outer.addWidget(self._summary)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Group / File", "Size", "Modified"])
        self._tree.setAlternatingRowColors(True)
        self._tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self._tree.header().setStretchLastSection(False)
        self._tree.header().setSectionResizeMode(0, self._tree.header().ResizeMode.Stretch)
        self._tree.header().setSectionResizeMode(1, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.header().setSectionResizeMode(2, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.itemSelectionChanged.connect(self._on_selection_changed)
        splitter.addWidget(self._tree)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(8, 0, 0, 0)

        side_layout.addWidget(self._muted_label("Optimal keep-set in this group:"))
        self._preview = QListWidget()
        self._preview.setWordWrap(True)
        side_layout.addWidget(self._preview, 1)

        self._preview_caption = self._muted_label("Select a duplicate group to see its files.")
        self._preview_caption.setWordWrap(True)
        side_layout.addWidget(self._preview_caption)

        splitter.addWidget(side)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        outer.addWidget(splitter, 1)

        # ---- actions -----------------------------------------------------
        actions = QHBoxLayout()
        self._select_btn = QPushButton("Select all duplicates but one")
        self._select_btn.clicked.connect(self._on_select_all_but_one)
        actions.addWidget(self._select_btn)
        self._clear_btn = QPushButton("Clear selection")
        self._clear_btn.clicked.connect(self._on_clear_selection)
        actions.addWidget(self._clear_btn)
        self._trash_btn = QPushButton("Move selected to Trash")
        self._trash_btn.setProperty("class", "danger")
        self._trash_btn.setEnabled(False)
        self._trash_btn.clicked.connect(self._on_delete)
        actions.addWidget(self._trash_btn)
        actions.addStretch(1)
        outer.addLayout(actions)

        self._preview.setVisible(False)

    @staticmethod
    def _muted_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("muted")
        return label

    @staticmethod
    def _int_validator():
        from PySide6.QtGui import QIntValidator

        return QIntValidator(1, 1024 * 1024 * 1024)

    # -- settings ----------------------------------------------------------

    def _restore_settings(self) -> None:
        root = self._settings.value("dupfinder/root", "", type=str)
        if root:
            self._root_edit.setText(root)
            return
        home = os.path.expanduser("~")
        for candidate in (os.path.join(home, "Downloads"), os.path.join(home, "Pictures"), home):
            if os.path.isdir(candidate):
                self._root_edit.setText(candidate)
                break

    def _save_settings(self) -> None:
        self._settings.setValue("dupfinder/root", self._root_edit.text().strip())

    # -- scan --------------------------------------------------------------

    def _collect_options(self) -> DuplicateFinder:
        min_size = 0
        if self._min_size_box.isChecked():
            try:
                min_size = max(int(self._min_size_spin.text() or "1"), 0) * 1024
            except ValueError:
                min_size = 1024
        return DuplicateFinder(
            min_size=min_size,
            include_hidden=self._hidden_box.isChecked(),
        )

    def _on_browse(self) -> None:
        start = self._root_edit.text().strip() or os.path.expanduser("~")
        folder = QFileDialog.getExistingDirectory(self, "Choose folder to scan", start)
        if folder:
            self._root_edit.setText(folder)

    def _on_scan(self) -> None:
        if self._job is not None:
            return
        root = self._root_edit.text().strip() or os.path.expanduser("~")
        if not os.path.isdir(root):
            QMessageBox.warning(self, "Folder not found", f"“{root}” is not a directory.")
            return
        self._save_settings()
        self._tree.clear()
        self._preview.clear()
        self._preview.setVisible(False)
        self._items.clear()
        self._items_for_group.clear()
        self._result = None
        self._summary.setText("Scanning…")
        self._progress.setRange(0, 0)
        self._status.setText(f"Collecting files under {root} …")
        self._scan_btn.setEnabled(False)
        self._stop_btn.setEnabled(True)

        job = DuplicateScanJob(self._collect_options(), [root], self)
        job.progressed.connect(self._on_progress)
        job.finished.connect(self._on_finished)
        self._job = job
        job.start()

    def _on_stop(self) -> None:
        if self._job is not None:
            self._job.cancel()
            self._status.setText("Stopping…")

    def _on_progress(self, done: int, total: int, path: str) -> None:
        if total > 0:
            self._progress.setRange(0, total)
            self._progress.setValue(done)
            self._status.setText(f"Hashing {done}/{total}: {path}")
        else:
            self._status.setText(f"Collecting files… {done} found · {path}")

    def _on_finished(self, result: FindResult) -> None:
        self._result = result
        job = self._job
        self._job = None
        if job is not None:
            job.wait()
            job.deleteLater()
        self._scan_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
        self._progress.setRange(0, 1)
        self._progress.setValue(1)

        if result.cancelled:
            self._summary.setText("Scan stopped.")
        else:
            self._summary.setText(
                f"{result.duplicate_groups} duplicate groups · "
                f"{result.duplicate_files} recoverable files · "
                f"{human_size(result.wasted_bytes)} can be reclaimed"
            )
        self._status.setText(
            f"Scanned {result.files_scanned} files, hashed {result.files_hashed} "
            f"({human_size(result.bytes_hashed)}) in {result.elapsed:.1f}s"
            + (f" · {result.errors} unreadable" if result.errors else "")
            + (" · stopped early" if result.cancelled else "")
        )

        for group in result.groups:
            self._add_group(group)
        self._on_selection_changed()

    # -- results tree ------------------------------------------------------

    def _add_group(self, group: DuplicateGroup) -> None:
        from time import strftime, localtime

        group_item = QTreeWidgetItem(
            self._tree,
            [f"{len(group.paths)} copies", human_size(group.size), f"{human_size(group.wasted_bytes)} wasted"],
        )
        group_item.setData(0, Qt.ItemDataRole.UserRole, None)
        group_item.setFirstColumnSpanned(False)
        self._items_for_group[group.digests] = group_item

        for path in group.paths:
            try:
                mtime = localtime(os.path.getmtime(path))
                stamp = strftime("%Y-%m-%d %H:%M", mtime)
            except OSError:
                stamp = "—"
            child = QTreeWidgetItem([path, human_size(group.size), stamp])
            child.setData(0, Qt.ItemDataRole.UserRole, path)
            child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            child.setCheckState(0, Qt.CheckState.Unchecked)
            group_item.addChild(child)
            self._items[path] = child
        group_item.setExpanded(True)

    def _on_selection_changed(self) -> None:
        paths = self._selected_paths()
        self._preview.clear()
        if paths:
            self._preview_caption.setText(f"{len(paths)} file(s) selected.")
        else:
            paths = self._paths_of_selected_groups()
            if paths:
                self._preview_caption.setText(f"{len(paths)} file(s) in this group.")
        for path in paths:
            self._preview.addItem(path)
        self._preview.setVisible(bool(paths))
        self._trash_btn.setEnabled(bool(self._selected_paths()))

    def _paths_of_selected_groups(self) -> list[str]:
        """Paths belonging to any group header that is selected."""
        if self._result is None:
            return []
        selected = set(self._tree.selectedItems())
        paths: list[str] = []
        for group in self._result.groups:
            header = self._items_for_group.get(group.digests)
            if header in selected:
                paths.extend(group.paths)
        return paths

    def _selected_paths(self) -> list[str]:
        paths: list[str] = []
        for item in self._tree.selectedItems():
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(path, str):
                paths.append(path)
        return paths

    def _on_select_all_but_one(self) -> None:
        if self._result is None:
            return
        for group in self._result.groups:
            items = [self._items[p] for p in group.paths if p in self._items]
            if len(items) < 2:
                continue
            items[0].setCheckState(0, Qt.CheckState.Unchecked)
            for item in items[1:]:
                item.setCheckState(0, Qt.CheckState.Checked)

    def _on_clear_selection(self) -> None:
        for item in self._items.values():
            item.setCheckState(0, Qt.CheckState.Unchecked)
        self._tree.clearSelection()

    def _checked_paths(self) -> list[str]:
        return [
            path for path, item in self._items.items()
            if item.checkState(0) == Qt.CheckState.Checked
        ]

    # -- deletion ----------------------------------------------------------

    def _on_delete(self) -> None:
        paths = self._checked_paths()
        if not paths:
            paths = self._selected_paths()
        if not paths:
            QMessageBox.information(self, "Nothing to move", "Tick or select some duplicate files first.")
            return

        total = sum(os.path.getsize(p) for p in paths if os.path.exists(p))
        answer = QMessageBox.question(
            self,
            "Move to Trash",
            f"Move {len(paths)} file(s) — {human_size(total)} — to Trash?\n\n"
            "They can be restored from the file manager's Trash.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Ok:
            return

        moved = 0
        failed = 0
        for path in paths:
            ok = self._trash_file(path)
            if ok:
                moved += 1
                self._remove_item(path)
            else:
                failed += 1
        self._status.setText(
            f"Moved {moved} file(s) to Trash" + (f" · {failed} failed" if failed else "")
        )

    @staticmethod
    def _trash_file(path: str) -> bool:
        """Send a file to the XDG Trash if possible.

        Never deletes permanently: if no trash route works we return False and
        the caller reports it as failed so the file is left untouched.
        """
        try:
            from send2trash import send2trash

            send2trash(path)
            return True
        except Exception:
            pass
        # Fallback: XDG trash directory by hand.
        try:
            import shutil
            import time

            home = os.path.expanduser("~")
            trash_files = os.path.join(home, ".local", "share", "Trash", "files")
            trash_info = os.path.join(home, ".local", "share", "Trash", "info")
            os.makedirs(trash_files, exist_ok=True)
            os.makedirs(trash_info, exist_ok=True)
            base = os.path.basename(path)
            target = os.path.join(trash_files, base)
            if os.path.exists(target):
                target = os.path.join(trash_files, f"{base}.{int(time.time())}")
            shutil.move(path, target)
            with open(os.path.join(trash_info, os.path.basename(target) + ".trashinfo"), "w", encoding="utf-8") as fh:
                fh.write("[Trash Info]\n")
                fh.write(f"Path={path}\n")
                fh.write(f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
            return True
        except OSError:
            return False

    def _remove_item(self, path: str) -> None:
        item = self._items.pop(path, None)
        if item is not None:
            parent = item.parent()
            if parent is not None:
                parent.removeChild(item)
            else:
                self._tree.takeTopLevelItem(self._tree.indexOfTopLevelItem(item))
        for row in range(self._preview.count()):
            if self._preview.item(row).text() == path:
                self._preview.takeItem(row)
                break
