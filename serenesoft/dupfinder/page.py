"""Duplicate File Finder page."""

from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QGroupBox,
    QLabel,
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
from .scan_dialog import ScanSetupDialog
from .worker import DuplicateScanJob


class DuplicateFinderPage(QWidget):
    def __init__(self, settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._job: DuplicateScanJob | None = None
        self._result: FindResult | None = None
        self._items: dict[str, QTreeWidgetItem] = {}
        self._items_for_group: dict[str, QTreeWidgetItem] = {}

        # Scan setup, restored from settings below.
        self._roots: list[str] = []
        self._min_size_kb: int = 1
        self._include_hidden: bool = True
        self._recursive: bool = True
        self._follow_symlinks: bool = False

        self._build_ui()
        self._restore_settings()
        self._refresh_roots_label()

    # -- UI ---------------------------------------------------------------

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)

        header = QLabel("Duplicate File Finder")
        header.setObjectName("title")
        outer.addWidget(header)

        sub = QLabel(
            "Scan folders and/or files for identical content. Nothing is deleted "
            "until you pick it and confirm."
        )
        sub.setObjectName("subtitle")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        # ---- options card ------------------------------------------------
        options = QGroupBox("Scan")
        grid = QVBoxLayout(options)

        roots_row = QHBoxLayout()
        roots_row.addWidget(QLabel("Locations:"))
        self._roots_label = QLabel("No locations selected.")
        self._roots_label.setObjectName("muted")
        self._roots_label.setWordWrap(True)
        roots_row.addWidget(self._roots_label, 1)
        self._setup_btn = QPushButton("Choose Locations…")
        self._setup_btn.clicked.connect(self._on_setup)
        roots_row.addWidget(self._setup_btn)
        grid.addLayout(roots_row)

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

        side_layout.addWidget(self._muted_label("Files in this group:"))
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

    # -- settings ----------------------------------------------------------

    def _restore_settings(self) -> None:
        raw = self._settings.value("dupfinder/roots", [])
        roots: list[str] = []
        if isinstance(raw, (list, tuple)):
            roots = [str(r) for r in raw if str(r)]
        elif isinstance(raw, str) and raw.strip():
            # QSettings returns a plain string when only one entry was stored.
            roots = [raw.strip()]
        if not roots:
            # Migrate the old single-folder setting.
            old = self._settings.value("dupfinder/root", "", type=str)
            if old:
                roots = [old]
        if not roots:
            home = os.path.expanduser("~")
            for candidate in (
                os.path.join(home, "Downloads"),
                os.path.join(home, "Pictures"),
                home,
            ):
                if os.path.isdir(candidate):
                    roots = [candidate]
                    break
        self._roots = [r for r in roots if os.path.exists(r)]
        self._min_size_kb = self._settings.value("dupfinder/min_size_kb", 1, type=int)
        self._include_hidden = self._settings.value("dupfinder/include_hidden", True, type=bool)
        self._recursive = self._settings.value("dupfinder/recursive", True, type=bool)
        self._follow_symlinks = self._settings.value(
            "dupfinder/follow_symlinks", False, type=bool
        )

    def _save_settings(self) -> None:
        self._settings.setValue("dupfinder/roots", list(self._roots))
        self._settings.setValue("dupfinder/min_size_kb", int(self._min_size_kb))
        self._settings.setValue("dupfinder/include_hidden", bool(self._include_hidden))
        self._settings.setValue("dupfinder/recursive", bool(self._recursive))
        self._settings.setValue("dupfinder/follow_symlinks", bool(self._follow_symlinks))
        # Keep the legacy key in sync for older copies of the app.
        self._settings.setValue("dupfinder/root", self._roots[0] if len(self._roots) == 1 else "")

    # -- scan setup ---------------------------------------------------------

    def _refresh_roots_label(self) -> None:
        if not self._roots:
            self._roots_label.setText("No locations selected.")
            self._roots_label.setToolTip("")
            return
        folders = [r for r in self._roots if os.path.isdir(r)]
        files = [r for r in self._roots if not os.path.isdir(r)]
        parts = []
        if folders:
            parts.append(f"{len(folders)} folder{'s' if len(folders) != 1 else ''}")
        if files:
            parts.append(f"{len(files)} file{'s' if len(files) != 1 else ''}")
        shown = ", ".join(self._roots[:2])
        if len(self._roots) > 2:
            shown += f" … (+{len(self._roots) - 2} more)"
        self._roots_label.setText(f"{' · '.join(parts)} — {shown}")
        self._roots_label.setToolTip("\n".join(self._roots))

    def _on_setup(self) -> None:
        if self._job is not None:
            return
        dialog = ScanSetupDialog(
            roots=list(self._roots),
            min_size_kb=self._min_size_kb,
            include_hidden=self._include_hidden,
            recursive=self._recursive,
            follow_symlinks=self._follow_symlinks,
            parent=self,
        )
        if not dialog.exec():
            return
        self._roots = dialog.roots()
        self._min_size_kb = dialog.min_size_bytes() // 1024
        self._include_hidden = dialog.include_hidden()
        self._recursive = dialog.recursive()
        self._follow_symlinks = dialog.follow_symlinks()
        self._save_settings()
        self._refresh_roots_label()
        # "Start Scan" in the dialog goes straight into the scan.
        self._on_scan()

    # -- scan --------------------------------------------------------------

    def _collect_options(self) -> DuplicateFinder:
        return DuplicateFinder(
            min_size=self._min_size_kb * 1024,
            include_hidden=self._include_hidden,
            follow_symlinks=self._follow_symlinks,
            recursive=self._recursive,
        )

    def _on_scan(self) -> None:
        if self._job is not None:
            return
        if not self._roots:
            QMessageBox.information(
                self, "No locations", "Choose at least one folder or file to scan."
            )
            return
        missing = [r for r in self._roots if not os.path.exists(r)]
        if missing:
            QMessageBox.warning(
                self,
                "Location not found",
                "These locations no longer exist and will be skipped:\n\n"
                + "\n".join(missing),
            )
            self._roots = [r for r in self._roots if os.path.exists(r)]
            if not self._roots:
                self._refresh_roots_label()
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
        self._status.setText(f"Collecting files under {len(self._roots)} location(s) …")
        self._scan_btn.setEnabled(False)
        self._stop_btn.setEnabled(True)

        job = DuplicateScanJob(self._collect_options(), list(self._roots), self)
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
            [
                f"{len(group.paths)} copies",
                human_size(group.size),
                f"{human_size(group.wasted_bytes)} wasted",
            ],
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
            path
            for path, item in self._items.items()
            if item.checkState(0) == Qt.CheckState.Checked
        ]

    # -- lifecycle ----------------------------------------------------------

    def shutdown(self) -> None:
        """Called by MainWindow on close: stop the scan thread cleanly.

        Destroying a QThread that is still running crashes the process with
        "Segmentation fault (core dumped)", so we cancel and wait for it.
        """
        job = self._job
        if job is None:
            return
        job.cancel()
        self._status.setText("Waiting for the scan to stop…")
        job.wait(30000)
        self._job = None

    # -- deletion ----------------------------------------------------------

    def _on_delete(self) -> None:
        paths = self._checked_paths()
        if not paths:
            paths = self._selected_paths()
        if not paths:
            QMessageBox.information(
                self, "Nothing to move", "Tick or select some duplicate files first."
            )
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
