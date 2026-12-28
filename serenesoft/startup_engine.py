"""Startup & Services engine: XDG autostart entries and systemd units.

Pure Python (no Qt) so it can be tested, scripted or driven by the GUI.

The engine only *lists* and *toggles* what the desktop already knows about:

* **Autostart apps** — ``.desktop`` files in ``~/.config/autostart`` (user) and
  the ``autostart`` sub-directories of ``$XDG_CONFIG_DIRS`` (system, usually
  ``/etc/xdg/autostart``).  A user file with the same file name overrides the
  system file (XDG autostart spec).  Disabling writes ``Hidden=true`` into the
  user copy; enabling clears it.  A system-only entry is copied into the user
  folder the first time it is changed, so the system file is never touched.
* **systemd user services** — ``systemctl --user list-unit-files``; enable /
  disable / start / stop run through ``systemctl --user`` (no admin needed).
* **systemd system services** — listed for information only; changing them
  needs administrator rights, so the engine hands back the exact command.

Nothing here escalates privileges.  Every change either stays in the user's
own configuration or fails with a message telling the user what to run.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable

DESKTOP_ENTRY = "Desktop Entry"

# ``systemctl list-units --plain`` line, e.g.
#   ● foo.service  loaded failed failed  Some description
# The leading bullet marks failed units.
_UNIT_LINE = re.compile(r"^[\s\u25cf*]*(\S+\.service)\s+\S+\s+(\S+)\s+\S+\s*(.*)$")
_UNIT_FILE_LINE = re.compile(r"^[\s\u25cf*]*(\S+\.service)\s+(\S+)")

# systemd unit-file states that cannot be changed with enable/disable.
_UNCHANGEABLE_STATES = ("static", "masked", "alias", "generated", "transient")


# --------------------------------------------------------------------------
# XDG directories
# --------------------------------------------------------------------------


def _xdg_config_home() -> str:
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )


def _xdg_config_dirs() -> list[str]:
    raw = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
    dirs = [d for d in raw.split(":") if d]
    return dirs or ["/etc/xdg"]


def user_autostart_dir() -> str:
    """``$XDG_CONFIG_HOME/autostart`` (the user's own autostart folder)."""
    return os.path.join(_xdg_config_home(), "autostart")


def system_autostart_dirs() -> list[str]:
    """Every system autostart folder, highest priority first."""
    return [os.path.join(d, "autostart") for d in _xdg_config_dirs()]


# --------------------------------------------------------------------------
# .desktop parsing / editing (line based — keeps the file intact)
# --------------------------------------------------------------------------


def _read_desktop(path: str) -> dict[str, str]:
    """Read ``key=value`` pairs from the ``[Desktop Entry]`` group."""
    values: dict[str, str] = {}
    in_group = False
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    in_group = line[1:-1].strip() == DESKTOP_ENTRY
                    continue
                if not in_group or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                values.setdefault(key.strip(), value.strip())
    except OSError:
        pass
    return values


def _is_true(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes")


def _set_desktop_key(path: str, key: str, value: str) -> None:
    """Set *key* inside the ``[Desktop Entry]`` group of a .desktop file.

    The file is rewritten line by line so comments, translations and every
    other key stay exactly as they were.  When the key is new it is appended
    to the group (or a group is created at the top of the file).
    """
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        lines = handle.read().splitlines()

    out: list[str] = []
    in_group = False
    seen_group = False
    done = False

    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_group and not done:
                out.append(f"{key}={value}")
                done = True
            in_group = stripped[1:-1].strip() == DESKTOP_ENTRY
            seen_group = seen_group or in_group
            out.append(raw)
            continue
        if in_group and "=" in stripped and not stripped.startswith("#"):
            existing = stripped.partition("=")[0].strip()
            if existing == key:
                if not done:
                    out.append(f"{key}={value}")
                    done = True
                continue
        out.append(raw)

    if not done:
        if seen_group:
            out.append(f"{key}={value}")
        else:
            out.insert(0, f"[{DESKTOP_ENTRY}]")
            out.insert(1, f"{key}={value}")

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(out) + "\n")


def _desktop_files(directory: str) -> list[str]:
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return []
    return [
        os.path.join(directory, name)
        for name in names
        if name.endswith(".desktop")
        and os.path.isfile(os.path.join(directory, name))
    ]


# --------------------------------------------------------------------------
# Autostart entries
# --------------------------------------------------------------------------


@dataclass
class AutostartEntry:
    """One autostart entry (a ``.desktop`` file in an autostart folder)."""

    desktop_id: str
    name: str
    exec_line: str
    comment: str
    path: str
    user_path: str
    system_path: str
    scope: str          # "user" or "system"
    enabled: bool

    @property
    def has_user_file(self) -> bool:
        return os.path.isfile(self.user_path)

    @property
    def has_system_file(self) -> bool:
        return bool(self.system_path) and os.path.isfile(self.system_path)


def _entry_from_file(
    desktop_id: str,
    path: str,
    user_path: str,
    system_path: str,
    scope: str,
    fallback: AutostartEntry | None = None,
) -> AutostartEntry | None:
    values = _read_desktop(path)
    if not values and fallback is None:
        return None

    def pick(key: str, fallback_attr: str) -> str:
        value = values.get(key, "").strip()
        if value:
            return value
        if fallback is not None:
            return getattr(fallback, fallback_attr)
        return ""

    hidden = _is_true(values.get("Hidden", ""))
    gnome_off = (
        values.get("X-GNOME-Autostart-enabled", "").strip().lower() == "false"
    )
    return AutostartEntry(
        desktop_id=desktop_id,
        name=pick("Name", "name") or desktop_id,
        exec_line=pick("Exec", "exec_line"),
        comment=pick("Comment", "comment"),
        path=path,
        user_path=user_path,
        system_path=system_path,
        scope=scope,
        enabled=not (hidden or gnome_off),
    )


def list_autostart() -> list[AutostartEntry]:
    """Every autostart entry, with user files overriding system ones.

    The returned entries are ordered by name.  Entries that are switched off
    are included (``enabled=False``) so they can be switched back on.
    """
    user_dir = user_autostart_dir()
    entries: dict[str, AutostartEntry] = {}

    # System folders: lower priority first, so a file in a higher priority
    # folder replaces the same file name from a lower priority one.
    for base in reversed(system_autostart_dirs()):
        for path in _desktop_files(base):
            desktop_id = os.path.basename(path)
            entry = _entry_from_file(
                desktop_id=desktop_id,
                path=path,
                user_path=os.path.join(user_dir, desktop_id),
                system_path=path,
                scope="system",
            )
            if entry is not None:
                entries[desktop_id] = entry

    # A user file always wins over the system file with the same name.
    for path in _desktop_files(user_dir):
        desktop_id = os.path.basename(path)
        previous = entries.get(desktop_id)
        entry = _entry_from_file(
            desktop_id=desktop_id,
            path=path,
            user_path=path,
            system_path=previous.system_path if previous else "",
            scope="user",
            fallback=previous,
        )
        if entry is not None:
            entries[desktop_id] = entry

    return sorted(entries.values(), key=lambda e: e.name.lower())


def _copy_to_user(entry: AutostartEntry) -> None:
    """Make sure a user copy of the entry exists (copying the system file)."""
    if os.path.isfile(entry.user_path):
        return
    source = entry.path if os.path.isfile(entry.path) else entry.system_path
    if not source or not os.path.isfile(source):
        raise FileNotFoundError(f"File not found: {entry.path}")
    os.makedirs(os.path.dirname(entry.user_path), exist_ok=True)
    shutil.copy2(source, entry.user_path)


def set_autostart_enabled(entry: AutostartEntry, enabled: bool) -> tuple[bool, str]:
    """Enable or disable an autostart entry by editing the user copy.

    Never touches a system file: a system entry is copied into
    ``~/.config/autostart`` first and the copy is changed from there.
    """
    try:
        _copy_to_user(entry)
        if enabled:
            _set_desktop_key(entry.user_path, "Hidden", "false")
            values = _read_desktop(entry.user_path)
            if values.get("X-GNOME-Autostart-enabled", "").strip().lower() == "false":
                _set_desktop_key(entry.user_path, "X-GNOME-Autostart-enabled", "true")
            return True, f"Enabled {entry.name}"
        _set_desktop_key(entry.user_path, "Hidden", "true")
        return True, f"Disabled {entry.name}"
    except OSError as exc:
        return False, str(exc)


def reset_autostart_entry(entry: AutostartEntry) -> tuple[bool, str]:
    """Remove the user override so the system entry (or default) applies again."""
    if not entry.system_path:
        return False, (
            "This entry only exists in your user folder — there is no system "
            "default to go back to."
        )
    if not os.path.isfile(entry.user_path):
        return False, "There is no user override to remove."
    try:
        os.remove(entry.user_path)
    except OSError as exc:
        return False, str(exc)
    return True, f"Removed the user override for {entry.name}"


# --------------------------------------------------------------------------
# systemd units
# --------------------------------------------------------------------------


def systemctl_available() -> bool:
    """Is the ``systemctl`` command installed?"""
    return shutil.which("systemctl") is not None


def _systemctl_args(scope: str, *args: str) -> list[str]:
    cmd = ["systemctl"]
    if scope == "user":
        cmd.append("--user")
    cmd.extend(["--no-pager", "--no-legend", "--plain", *args])
    return cmd


def _run(cmd: list[str], timeout: float = 15.0) -> tuple[int, str, str]:
    """Run a command, returning ``(returncode, stdout, stderr)``.

    ``LC_ALL=C`` keeps the column layout of systemd's tables predictable so
    the parsing below does not depend on the desktop language.
    """
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            env=env,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)


@dataclass
class ServiceUnit:
    """One systemd service unit and what is known about it."""

    unit: str
    scope: str          # "user" or "system"
    state: str          # unit-file state: enabled / disabled / static / masked …
    active: str         # runtime state: active / inactive / failed …
    description: str = ""

    @property
    def is_enabled(self) -> bool:
        return self.state.startswith("enabled")

    @property
    def is_active(self) -> bool:
        return self.active == "active"

    @property
    def can_change(self) -> bool:
        return self.scope == "user" and self.state not in _UNCHANGEABLE_STATES


def list_services(scope: str = "user") -> list[ServiceUnit]:
    """List service units for *scope* (``"user"`` or ``"system"``).

    Returns an empty list when ``systemctl`` is unavailable or the unit
    listing fails (for example when no systemd user session is running).
    Enabled units come first.
    """
    if not systemctl_available():
        return []

    states: dict[str, str] = {}
    rc, out, _err = _run(_systemctl_args(scope, "list-unit-files", "--type=service"))
    if rc != 0:
        return []
    for line in out.splitlines():
        match = _UNIT_FILE_LINE.match(line)
        if match:
            states[match.group(1)] = match.group(2)

    active: dict[str, str] = {}
    description: dict[str, str] = {}
    rc, out, _err = _run(_systemctl_args(scope, "list-units", "--type=service", "--all"))
    if rc == 0:
        for line in out.splitlines():
            match = _UNIT_LINE.match(line)
            if not match:
                continue
            unit, active_state, desc = match.group(1), match.group(2), match.group(3)
            active[unit] = active_state
            if desc.strip():
                description[unit] = desc.strip()

    units = sorted(
        set(states) | set(active),
        key=lambda unit: (0 if states.get(unit, "").startswith("enabled") else 1, unit),
    )
    return [
        ServiceUnit(
            unit=unit,
            scope=scope,
            state=states.get(unit, "—"),
            active=active.get(unit, "—"),
            description=description.get(unit, ""),
        )
        for unit in units
    ]


def suggest_command(unit: str, scope: str, action: str) -> str:
    """The command line that would change *unit* if the user ran it themselves."""
    prefix = "systemctl --user" if scope == "user" else "sudo systemctl"
    return f"{prefix} {action} {unit}"


def set_service_enabled(unit: str, scope: str, enabled: bool) -> tuple[bool, str]:
    """Enable or disable a service unit (user scope only — system needs admin)."""
    verb = "enable" if enabled else "disable"
    if scope != "user":
        command = suggest_command(unit, scope, verb)
        return False, (
            f"System services need administrator rights — run this in a "
            f"terminal:\n\n{command}"
        )
    if not systemctl_available():
        return False, "systemctl is not available on this system."
    rc, out, err = _run(_systemctl_args("user", verb, unit))
    message = (err or out).strip()
    if rc != 0:
        return False, message or f"systemctl {verb} {unit} failed."
    return True, f"{'Enabled' if enabled else 'Disabled'} {unit}"


def set_service_active(unit: str, scope: str, active: bool) -> tuple[bool, str]:
    """Start or stop a service unit (user scope only — system needs admin)."""
    verb = "start" if active else "stop"
    if scope != "user":
        command = suggest_command(unit, scope, verb)
        return False, (
            f"System services need administrator rights — run this in a "
            f"terminal:\n\n{command}"
        )
    if not systemctl_available():
        return False, "systemctl is not available on this system."
    rc, out, err = _run(_systemctl_args("user", verb, unit))
    message = (err or out).strip()
    if rc != 0:
        return False, message or f"systemctl {verb} {unit} failed."
    return True, f"{'Started' if active else 'Stopped'} {unit}"


# --------------------------------------------------------------------------
# One snapshot of everything the page shows
# --------------------------------------------------------------------------


@dataclass
class StartupSnapshot:
    """Everything the Startup & Services page needs for one refresh."""

    autostart: list[AutostartEntry] = field(default_factory=list)
    user_services: list[ServiceUnit] = field(default_factory=list)
    system_services: list[ServiceUnit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def collect_snapshot(stage: Callable[[str], None] | None = None) -> StartupSnapshot:
    """Read autostart entries and both service lists into one snapshot.

    *stage* is called with a short progress text before each step (used by
    the worker to keep the UI informed).
    """
    snapshot = StartupSnapshot()

    if stage is not None:
        stage("Reading autostart entries…")
    snapshot.autostart = list_autostart()

    if not systemctl_available():
        snapshot.notes.append(
            "systemctl was not found — the service lists are empty."
        )
        return snapshot

    if stage is not None:
        stage("Reading systemd user services…")
    snapshot.user_services = list_services("user")

    if stage is not None:
        stage("Reading systemd system services…")
    snapshot.system_services = list_services("system")

    if not snapshot.user_services:
        snapshot.notes.append(
            "No systemd user services were listed — is a systemd user "
            "session running?"
        )

    return snapshot
