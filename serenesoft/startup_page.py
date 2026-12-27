"""Startup & Services page: autostart apps and systemd units.

Three tabs:

* **Autostart** — the XDG autostart entries (``~/.config/autostart`` and
  ``/etc/xdg/autostart``).  Tick to enable, untick to disable; disabling a
  system entry writes a user override, the system file is never touched.
* **User services** — ``systemctl --user`` service units; enable/disable and
  start/stop need no administrator rights.
* **System services** — the system-wide unit list for information; changing
  one shows the exact ``sudo systemctl …`` command to run.
"""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QGroupBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .startup_engine import (
    AutostartEntry,
    ServiceUnit,
    StartupSnapshot,
    reset_autostart_entry,
    set_autostart_enabled,
    set_service_active,
    set_service_enabled,
    suggest_command,
)
from .startup_worker import StartupRefreshJob


class StartupPage(QWidget):
    def __init__(self, settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._job: StartupRefreshJob | None = None
        self._snapshot: StartupSnapshot | None = None

        self._autostart_items: dict[str, QTreeWidgetItem] = {}
        self._user_service_items: dict[str, QTreeWidgetItem] = {}
        self._system_service_items: dict[str, QTreeWidgetItem] = {}
        self._loading = False

        self._build_ui()
        self._refresh()

    # -- UI ------------------------------------------------------------------

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)

        header = QLabel("Startup & Services")
        header.setObjectName("title")
        outer.addWidget(header)

        sub = QLabel(
            "Control what starts with your session and which systemd services "
            "run in the background. User-level changes never need a password; "
            "system services show the command to run instead."
        )
        sub.setObjectName("subtitle")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        options = QGroupBox("Startup & Services")
        opt_layout = QVBoxLayout(options)

        btn_row = QHBoxLayout()
        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.setProperty("class", "primary")
        self._refresh_btn.clicked.connect(self._on_refresh)
        btn_row.addWidget(self._refresh_btn)

        self._status = QLabel("Ready.")
        self._status.setObjectName("muted")
        self._status.setWordWrap(True)
        btn_row.addWidget(self._status, 1)
        opt_layout.addLayout(btn_row)
        outer.addWidget(options)

        self._tabs = QTabWidget()
        outer.addWidget(self._tabs, 1)

        # ---- Autostart tab ------------------------------------------------
        self._autostart_tab = QWidget()
        a_layout = QVBoxLayout(self._autostart_tab)
        a_layout.setContentsMargins(0, 8, 0, 0)

        self._autostart_summary = QLabel("No autostart entries yet.")
        self._autostart_summary.setObjectName("subtitle")
        a_layout.addWidget(self._autostart_summary)

        self._autostart_tree = QTreeWidget()
        self._autostart_tree.setHeaderLabels(["Application", "Command", "Scope", "State"])
        self._autostart_tree.setAlternatingRowColors(True)
        self._autostart_tree.setRootIsDecorated(False)
        self._autostart_tree.header().setStretchLastSection(False)
        self._autostart_tree.header().setSectionResizeMode(0, self._autostart_tree.header().ResizeMode.ResizeToContents)
        self._autostart_tree.header().setSectionResizeMode(1, self._autostart_tree.header().ResizeMode.Stretch)
        self._autostart_tree.header().setSectionResizeMode(2, self._autostart_tree.header().ResizeMode.ResizeToContents)
        self._autostart_tree.header().setSectionResizeMode(3, self._autostart_tree.header().ResizeMode.ResizeToContents)
        self._autostart_tree.itemChanged.connect(self._on_autostart_item_changed)
        self._autostart_tree.itemSelectionChanged.connect(self._on_autostart_selection)
        a_layout.addWidget(self._autostart_tree, 1)

        self._autostart_detail = QLabel("")
        self._autostart_detail.setObjectName("muted")
        self._autostart_detail.setWordWrap(True)
        a_layout.addWidget(self._autostart_detail)

        a_actions = QHBoxLayout()
        self._autostart_toggle_btn = QPushButton("Enable / Disable selected")
        self._autostart_toggle_btn.setEnabled(False)
        self._autostart_toggle_btn.clicked.connect(self._on_autostart_toggle)
        a_actions.addWidget(self._autostart_toggle_btn)

        self._autostart_reset_btn = QPushButton("Remove user override")
        self._autostart_reset_btn.setEnabled(False)
        self._autostart_reset_btn.clicked.connect(self._on_autostart_reset)
        a_actions.addWidget(self._autostart_reset_btn)

        a_actions.addStretch(1)
        a_layout.addLayout(a_actions)

        self._tabs.addTab(self._autostart_tab, "Autostart")

        # ---- User services tab --------------------------------------------
        self._user_tab = QWidget()
        u_layout = QVBoxLayout(self._user_tab)
        u_layout.setContentsMargins(0, 8, 0, 0)

        self._user_summary = QLabel("No user services loaded yet.")
        self._user_summary.setObjectName("subtitle")
        u_layout.addWidget(self._user_summary)

        self._user_tree = QTreeWidget()
        self._user_tree.setHeaderLabels(["Service", "State", "Active", "Description"])
        self._user_tree.setAlternatingRowColors(True)
        self._user_tree.setRootIsDecorated(False)
        self._user_tree.header().setStretchLastSection(False)
        self._user_tree.header().setSectionResizeMode(0, self._user_tree.header().ResizeMode.ResizeToContents)
        self._user_tree.header().setSectionResizeMode(1, self._user_tree.header().ResizeMode.ResizeToContents)
        self._user_tree.header().setSectionResizeMode(2, self._user_tree.header().ResizeMode.ResizeToContents)
        self._user_tree.header().setSectionResizeMode(3, self._user_tree.header().ResizeMode.Stretch)
        self._user_tree.itemSelectionChanged.connect(self._on_user_selection)
        u_layout.addWidget(self._user_tree, 1)

        u_actions = QHBoxLayout()
        self._user_enable_btn = QPushButton("Enable")
        self._user_enable_btn.setEnabled(False)
        self._user_enable_btn.clicked.connect(lambda: self._on_user_set_enabled(True))
        u_actions.addWidget(self._user_enable_btn)

        self._user_disable_btn = QPushButton("Disable")
        self._user_disable_btn.setEnabled(False)
        self._user_disable_btn.clicked.connect(lambda: self._on_user_set_enabled(False))
        u_actions.addWidget(self._user_disable_btn)

        self._user_start_btn = QPushButton("Start")
        self._user_start_btn.setEnabled(False)
        self._user_start_btn.clicked.connect(lambda: self._on_user_set_active(True))
        u_actions.addWidget(self._user_start_btn)

        self._user_stop_btn = QPushButton("Stop")
        self._user_stop_btn.setEnabled(False)
        self._user_stop_btn.clicked.connect(lambda: self._on_user_set_active(False))
        u_actions.addWidget(self._user_stop_btn)

        u_actions.addStretch(1)
        u_layout.addLayout(u_actions)

        self._tabs.addTab(self._user_tab, "User services")

        # ---- System services tab -------------------------------------------
        self._system_tab = QWidget()
        s_layout = QVBoxLayout(self._system_tab)
        s_layout.setContentsMargins(0, 8, 0, 0)

        s_note = QLabel(
            "These units are system-wide. Changing them needs administrator "
            "rights — select one to see the exact command to run."
        )
        s_note.setObjectName("muted")
        s_note.setWordWrap(True)
        s_layout.addWidget(s_note)

        self._system_summary = QLabel("No system services loaded yet.")
        self._system_summary.setObjectName("subtitle")
        s_layout.addWidget(self._system_summary)

        self._system_tree = QTreeWidget()
        self._system_tree.setHeaderLabels(["Service", "State", "Active", "Description"])
        self._system_tree.setAlternatingRowColors(True)
        self._system_tree.setRootIsDecorated(False)
        self._system_tree.header().setStretchLastSection(False)
        self._system_tree.header().setSectionResizeMode(0, self._system_tree.header().ResizeMode.ResizeToContents)
        self._system_tree.header().setSectionResizeMode(1, self._system_tree.header().ResizeMode.ResizeToContents)
        self._system_tree.header().setSectionResizeMode(2, self._system_tree.header().ResizeMode.ResizeToContents)
        self._system_tree.header().setSectionResizeMode(3, self._system_tree.header().ResizeMode.Stretch)
        self._system_tree.itemSelectionChanged.connect(self._on_system_selection)
        s_layout.addWidget(self._system_tree, 1)

        self._system_command = QLabel("")
        self._system_command.setObjectName("muted")
        self._system_command.setWordWrap(True)
        self._system_command.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        s_layout.addWidget(self._system_command)

        self._tabs.addTab(self._system_tab, "System services")

    # -- refresh -------------------------------------------------------------

    def _on_refresh(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        if self._job is not None:
            return
        self._refresh_btn.setEnabled(False)
        self._status.setText("Reading startup entries and services…")
        job = StartupRefreshJob(self)
        job.staged.connect(self._on_staged)
        job.finished.connect(self._on_refresh_finished)
        self._job = job
        job.start()

    def _on_staged(self, text: str) -> None:
        self._status.setText(text)

    def _on_refresh_finished(self, snapshot: StartupSnapshot) -> None:
        job = self._job
        self._job = None
        if job is not None:
            job.wait()
            job.deleteLater()
        self._refresh_btn.setEnabled(True)
        self._snapshot = snapshot

        notes = " · ".join(snapshot.notes)
        self._status.setText(
            f"{len(snapshot.autostart)} autostart entry(ies) · "
            f"{len(snapshot.user_services)} user service(s) · "
            f"{len(snapshot.system_services)} system service(s)"
            + (f" · {notes}" if notes else "")
        )

        self._populate_autostart()
        self._populate_services(self._user_tree, snapshot.user_services, self._user_service_items)
        self._populate_services(self._system_tree, snapshot.system_services, self._system_service_items)

        self._user_summary.setText(
            f"{len(snapshot.user_services)} user service(s) — "
            f"{sum(1 for s in snapshot.user_services if s.is_enabled)} enabled"
        )
        self._system_summary.setText(
            f"{len(snapshot.system_services)} system service(s) — "
            f"{sum(1 for s in snapshot.system_services if s.is_enabled)} enabled"
        )

    # -- autostart -----------------------------------------------------------

    def _populate_autostart(self) -> None:
        self._loading = True
        try:
            self._autostart_tree.clear()
            self._autostart_items.clear()
            entries = self._snapshot.autostart if self._snapshot else []
            enabled_count = 0
            for entry in entries:
                if entry.enabled:
                    enabled_count += 1
                item = QTreeWidgetItem([
                    entry.name,
                    entry.exec_line,
                    "user" if entry.scope == "user" else "system",
                    "Enabled" if entry.enabled else "Disabled",
                ])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    0, Qt.CheckState.Checked if entry.enabled else Qt.CheckState.Unchecked
                )
                item.setData(0, Qt.ItemDataRole.UserRole, entry)
                item.setToolTip(1, entry.exec_line)
                if entry.comment:
                    item.setToolTip(0, entry.comment)
                item.setToolTip(2, entry.path)
                self._autostart_tree.addTopLevelItem(item)
                self._autostart_items[entry.desktop_id] = item
            self._autostart_summary.setText(
                f"{len(entries)} autostart entry(ies) — {enabled_count} enabled"
            )
        finally:
            self._loading = False
        self._on_autostart_selection()

    def _selected_autostart(self) -> AutostartEntry | None:
        items = self._autostart_tree.selectedItems()
        if not items:
            return None
        entry = items[0].data(0, Qt.ItemDataRole.UserRole)
        return entry if isinstance(entry, AutostartEntry) else None

    def _on_autostart_selection(self) -> None:
        entry = self._selected_autostart()
        if entry is None:
            self._autostart_detail.setText("Select an entry to see its details.")
            self._autostart_toggle_btn.setEnabled(False)
            self._autostart_reset_btn.setEnabled(False)
            return
        lines = [f"{entry.name}", f"Command: {entry.exec_line}", f"File: {entry.path}"]
        if entry.comment:
            lines.append(entry.comment)
        if entry.has_system_file and entry.has_user_file:
            lines.append("A user override exists on top of the system entry.")
        self._autostart_detail.setText("\n".join(lines))
        self._autostart_toggle_btn.setEnabled(True)
        self._autostart_reset_btn.setEnabled(entry.has_system_file and entry.has_user_file)

    def _on_autostart_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        if self._loading:
            return
        entry = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(entry, AutostartEntry):
            return
        want = item.checkState(0) == Qt.CheckState.Checked
        ok, message = set_autostart_enabled(entry, want)
        self._loading = True
        try:
            if not ok:
                item.setCheckState(
                    0, Qt.CheckState.Unchecked if want else Qt.CheckState.Checked
                )
                QMessageBox.warning(self, "Could not change autostart", message)
                return
            entry.enabled = want
            item.setText(3, "Enabled" if want else "Disabled")
        finally:
            self._loading = False
        self._status.setText(message)
        self._on_autostart_selection()

    def _on_autostart_toggle(self) -> None:
        entry = self._selected_autostart()
        if entry is None:
            return
        item = self._autostart_items.get(entry.desktop_id)
        if item is None:
            return
        want = not entry.enabled
        self._loading = True
        try:
            item.setCheckState(
                0, Qt.CheckState.Checked if want else Qt.CheckState.Unchecked
            )
        finally:
            self._loading = False
        self._on_autostart_item_changed(item, 0)

    def _on_autostart_reset(self) -> None:
        entry = self._selected_autostart()
        if entry is None:
            return
        answer = QMessageBox.question(
            self,
            "Remove user override",
            f"Remove your override for \"{entry.name}\"?\n\n"
            "The system entry (if any) will apply again.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Ok:
            return
        ok, message = reset_autostart_entry(entry)
        if not ok:
            QMessageBox.warning(self, "Could not remove override", message)
            return
        self._status.setText(message)
        self._refresh()

    # -- services ------------------------------------------------------------

    def _populate_services(
        self,
        tree: QTreeWidget,
        units: list[ServiceUnit],
        store: dict[str, QTreeWidgetItem],
    ) -> None:
        tree.clear()
        store.clear()
        for unit in units:
            item = QTreeWidgetItem([
                unit.unit,
                unit.state,
                unit.active,
                unit.description,
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, unit)
            item.setToolTip(0, unit.unit)
            tree.addTopLevelItem(item)
            store[unit.unit] = item

    def _selected_unit(self, tree: QTreeWidget) -> ServiceUnit | None:
        items = tree.selectedItems()
        if not items:
            return None
        unit = items[0].data(0, Qt.ItemDataRole.UserRole)
        return unit if isinstance(unit, ServiceUnit) else None

    def _on_user_selection(self) -> None:
        unit = self._selected_unit(self._user_tree)
        if unit is None:
            self._user_enable_btn.setEnabled(False)
            self._user_disable_btn.setEnabled(False)
            self._user_start_btn.setEnabled(False)
            self._user_stop_btn.setEnabled(False)
            return
        can = unit.can_change
        self._user_enable_btn.setEnabled(can and not unit.is_enabled)
        self._user_disable_btn.setEnabled(can and unit.is_enabled)
        self._user_start_btn.setEnabled(can and not unit.is_active)
        self._user_stop_btn.setEnabled(can and unit.is_active)

    def _on_user_set_enabled(self, enabled: bool) -> None:
        unit = self._selected_unit(self._user_tree)
        if unit is None:
            return
        ok, message = set_service_enabled(unit.unit, unit.scope, enabled)
        if not ok:
            QMessageBox.warning(self, "Could not change service", message)
            return
        self._status.setText(message)
        self._refresh()

    def _on_user_set_active(self, active: bool) -> None:
        unit = self._selected_unit(self._user_tree)
        if unit is None:
            return
        ok, message = set_service_active(unit.unit, unit.scope, active)
        if not ok:
            QMessageBox.warning(self, "Could not change service", message)
            return
        self._status.setText(message)
        self._refresh()

    def _on_system_selection(self) -> None:
        unit = self._selected_unit(self._system_tree)
        if unit is None:
            self._system_command.setText("")
            return
        verb = "disable" if unit.is_enabled else "enable"
        self._system_command.setText(
            f"{suggest_command(unit.unit, unit.scope, verb)}   ·   "
            f"{suggest_command(unit.unit, unit.scope, 'start' if not unit.is_active else 'stop')}"
        )

    # -- lifecycle -----------------------------------------------------------

    def shutdown(self) -> None:
        job = self._job
        if job is not None:
            job.wait(10000)
            self._job = None
