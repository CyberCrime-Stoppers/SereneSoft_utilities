"""Disk Cleanup page: scan for reclaimable data, then clear what you pick."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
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

from .cleanup_engine import (
    CategoryResult,
    CleanReport,
    Cleaner,
    ScanReport,
)
from .cleanup_worker import CleanupCleanJob, CleanupScanJob
from .utils import human_size


class CleanupPage(QWidget):
    def __init__(self, settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._cleaner = Cleaner()
        self._report: ScanReport | None = None
        self._scan_job: CleanupScanJob | None = None
        self._clean_job: CleanupCleanJob | None = None
        self._items: dict[str, QTreeWidgetItem] = {}
        self._loading = False

        self._build_ui()
        self._refresh_summary()
        self._update_buttons()

    # -- UI ------------------------------------------------------------------

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)

        header = QLabel("Disk Cleanup")
        header.setObjectName("title")
        outer.addWidget(header)

        sub = QLabel(
            "Find rebuildable caches, temporary files and trash. Scanning only "
            "measures — nothing is deleted until you pick it and confirm."
        )
        sub.setObjectName("subtitle")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        options = QGroupBox("Cleanup")
        opt_layout = QVBoxLayout(options)

        btn_row = QHBoxLayout()
        self._scan_btn = QPushButton("Scan for Junk")
        self._scan_btn.setProperty("class", "primary")
        self._scan_btn.clicked.connect(self._on_scan)
        btn_row.addWidget(self._scan_btn)

        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._on_stop)
        btn_row.addWidget(self._stop_btn)
        btn_row.addStretch(1)
        opt_layout.addLayout(btn_row)

        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setValue(0)
        self._progress.setTextVisible(True)
        opt_layout.addWidget(self._progress)

        self._status = QLabel("Ready.")
        self._status.setObjectName("muted")
        self._status.setWordWrap(True)
        opt_layout.addWidget(self._status)

        outer.addWidget(options)

        self._summary = QLabel("No scan yet.")
        self._summary.setObjectName("subtitle")
        outer.addWidget(self._summary)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Category", "Size", "Files", ""])
        self._tree.setAlternatingRowColors(True)
        self._tree.setRootIsDecorated(False)
        self._tree.header().setStretchLastSection(False)
        self._tree.header().setSectionResizeMode(0, self._tree.header().ResizeMode.Stretch)
        self._tree.header().setSectionResizeMode(1, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.header().setSectionResizeMode(2, self._tree.header().ResizeMode.ResizeToContents)
        self._tree.itemSelectionChanged.connect(self._on_selection_changed)
        self._tree.itemChanged.connect(self._on_item_changed)
        splitter.addWidget(self._tree)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(8, 0, 0, 0)

        side_layout.addWidget(self._muted_label("Largest files in this category:"))
        self._preview = QListWidget()
        self._preview.setWordWrap(True)
        side_layout.addWidget(self._preview, 1)

        self._preview_caption = self._muted_label("Select a category to see its biggest files.")
        self._preview_caption.setWordWrap(True)
        side_layout.addWidget(self._preview_caption)

        splitter.addWidget(side)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        outer.addWidget(splitter, 1)

        actions = QHBoxLayout()
        self._select_all_btn = QPushButton("Select all")
        self._select_all_btn.clicked.connect(self._on_select_all)
        actions.addWidget(self._select_all_btn)

        self._clear_btn = QPushButton("Clear selection")
        self._clear_btn.clicked.connect(self._on_clear_selection)
        actions.addWidget(self._clear_btn)

        self._clean_btn = QPushButton("Clean selected")
        self._clean_btn.setProperty("class", "danger")
        self._clean_btn.setEnabled(False)
        self._clean_btn.clicked.connect(self._on_clean)
        actions.addWidget(self._clean_btn)

        actions.addStretch(1)
        outer.addLayout(actions)

        self._preview.setVisible(False)

    @staticmethod
    def _muted_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("muted")
        return label

    # -- scan ----------------------------------------------------------------

    def _on_scan(self) -> None:
        if self._scan_job is not None or self._clean_job is not None:
            return
        self._tree.clear()
        self._preview.clear()
        self._preview.setVisible(False)
        self._items.clear()
        self._report = None
        self._summary.setText("Scanning…")
        self._progress.setRange(0, 0)
        self._status.setText("Measuring caches, temporary files and trash …")
        self._scan_btn.setEnabled(False)
        self._stop_btn.setEnabled(True)

        job = CleanupScanJob(self._cleaner, None, self)
        job.progressed.connect(self._on_scan_progress)
        job.finished.connect(self._on_scan_finished)
        self._scan_job = job
        job.start()
        self._update_buttons()

    def _on_scan_progress(self, done: int, _total: int, path: str) -> None:
        self._progress.setRange(0, 0)
        self._status.setText(f"Scanning… {done} files · {path}")

    def _on_scan_finished(self, report: ScanReport) -> None:
        job = self._scan_job
        self._scan_job = None
        if job is not None:
            job.wait()
            job.deleteLater()

        self._report = report
        self._scan_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
        self._progress.setRange(0, 1)
        self._progress.setValue(1)

        if report.cancelled:
            self._summary.setText("Scan stopped.")
        else:
            self._summary.setText(
                f"{report.total_files} file(s) across {len(report.categories)} categories · "
                f"{human_size(report.total_bytes)} can be reclaimed"
            )
        self._status.setText(
            f"Scanned in {report.elapsed:.1f}s"
            + (f" · {report.total_errors} unreadable" if report.total_errors else "")
            + (" · stopped early" if report.cancelled else "")
        )

        saved = self._load_checked()
        self._loading = True
        try:
            for result in report.categories:
                self._add_row(result, saved)
        finally:
            self._loading = False
        self._refresh_summary()
        self._update_buttons()

    def _add_row(self, result: CategoryResult, saved: set[str] | None = None) -> None:
        item = QTreeWidgetItem(self._tree)
        item.setText(0, result.name)
        item.setToolTip(0, result.description + ("\n\n" + result.note if result.note else ""))
        item.setData(0, Qt.ItemDataRole.UserRole, result.key)

        if result.available:
            item.setText(1, human_size(result.bytes))
            item.setText(2, str(result.files))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            checked = result.default_checked
            if saved:
                checked = result.key in saved
            item.setCheckState(
                0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            )
            if result.needs_root:
                item.setText(3, "needs admin")
                item.setToolTip(1, result.hint or "Needs administrator rights.")
        else:
            item.setText(1, "—")
            item.setText(2, "—")
            item.setText(3, "not present")
            item.setToolTip(1, result.note)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)

        self._items[result.key] = item

    # -- selection -----------------------------------------------------------

    def _on_selection_changed(self) -> None:
        self._preview.clear()
        item = self._tree.currentItem()
        result = self._result_for_item(item)
        if result is None or not result.available:
            self._preview.setVisible(False)
            self._preview_caption.setText("Select a category to see its biggest files.")
            return
        for path, size in result.samples:
            self._preview.addItem(f"{human_size(size)}   {path}")
        self._preview.setVisible(bool(result.samples))
        self._preview_caption.setText(
            f"{result.files} file(s) · {human_size(result.bytes)}"
            + (f" · {result.errors} unreadable" if result.errors else "")
        )

    def _on_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        if self._loading:
            return
        self._save_checked()
        self._refresh_summary()
        self._update_buttons()

    def _result_for_item(self, item: QTreeWidgetItem | None) -> CategoryResult | None:
        if item is None or self._report is None:
            return None
        key = item.data(0, Qt.ItemDataRole.UserRole)
        for result in self._report.categories:
            if result.key == key:
                return result
        return None

    def _checked_keys(self) -> list[str]:
        keys: list[str] = []
        for key, item in self._items.items():
            if not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                continue
            if item.checkState(0) == Qt.CheckState.Checked:
                keys.append(key)
        return keys

    def _checked_bytes(self) -> int:
        if self._report is None:
            return 0
        wanted = set(self._checked_keys())
        return sum(c.bytes for c in self._report.categories if c.key in wanted)

    def _on_select_all(self) -> None:
        for item in self._items.values():
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(0, Qt.CheckState.Checked)

    def _on_clear_selection(self) -> None:
        for item in self._items.values():
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(0, Qt.CheckState.Unchecked)

    def _refresh_summary(self) -> None:
        if self._report is None:
            return
        chosen = self._checked_keys()
        self._summary.setText(
            f"{human_size(self._checked_bytes())} selected across {len(chosen)} category(ies) · "
            f"{human_size(self._report.total_bytes)} found in total"
        )

    def _update_buttons(self) -> None:
        busy = self._scan_job is not None or self._clean_job is not None
        has_checked = bool(self._checked_keys()) if self._report is not None else False
        self._clean_btn.setEnabled(not busy and has_checked)
        self._select_all_btn.setEnabled(not busy and self._report is not None)
        self._clear_btn.setEnabled(not busy and self._report is not None)

    # -- cleaning ------------------------------------------------------------

    def _on_clean(self) -> None:
        if self._scan_job is not None or self._clean_job is not None:
            return
        keys = self._checked_keys()
        if not keys:
            QMessageBox.information(
                self, "Nothing selected", "Tick at least one category to clean."
            )
            return

        chosen = self._checked_bytes()
        answer = QMessageBox.question(
            self,
            "Clean selected categories",
            f"Delete the contents of {len(keys)} category(ies)?\n\n"
            f"About {human_size(chosen)} will be freed.\n\n"
            "This removes cache files and trash permanently — they cannot be "
            "restored from the file manager afterwards.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Ok:
            return

        self._progress.setRange(0, 0)
        self._status.setText("Cleaning…")
        self._scan_btn.setEnabled(False)
        self._stop_btn.setEnabled(True)
        self._update_buttons()

        job = CleanupCleanJob(self._cleaner, keys, self)
        job.progressed.connect(self._on_clean_progress)
        job.finished.connect(self._on_clean_finished)
        self._clean_job = job
        job.start()

    def _on_clean_progress(self, done: int, _total: int, path: str) -> None:
        self._status.setText(f"Cleaning… {done} files · {path}")

    def _on_clean_finished(self, report: CleanReport) -> None:
        job = self._clean_job
        self._clean_job = None
        if job is not None:
            job.wait()
            job.deleteLater()

        self._stop_btn.setEnabled(False)
        self._scan_btn.setEnabled(True)
        self._progress.setRange(0, 1)
        self._progress.setValue(1)

        text = (
            f"Freed {human_size(report.freed_bytes)} — "
            f"{report.deleted_files} file(s) deleted in {report.elapsed:.1f}s"
        )
        if report.failed:
            text += f" · {report.failed} could not be removed"
        if report.cancelled:
            text += " · stopped early"
        self._status.setText(text)

        if report.messages:
            QMessageBox.information(
                self,
                "Some items need administrator rights",
                "These categories could not be completely cleaned:\n\n"
                + "\n".join(report.messages),
            )

        # Re-scan so the numbers reflect what is actually left.
        if not report.cancelled:
            self._on_scan()

    # -- stop ----------------------------------------------------------------

    def _on_stop(self) -> None:
        if self._scan_job is not None:
            self._scan_job.cancel()
            self._status.setText("Stopping…")
        elif self._clean_job is not None:
            self._clean_job.cancel()
            self._status.setText("Stopping…")

    # -- settings (remember which categories were ticked) --------------------

    def _load_checked(self) -> set[str]:
        raw = self._settings.value("cleanup/checked", [])
        if isinstance(raw, str):
            return {raw} if raw else set()
        if isinstance(raw, (list, tuple)):
            return {str(v) for v in raw}
        return set()

    def _save_checked(self) -> None:
        self._settings.setValue("cleanup/checked", self._checked_keys())
