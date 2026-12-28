"""Package Uninstaller engine: list installed packages and remove them.

Pure Python (no Qt) so it can be tested, scripted or driven by the GUI.

Backends are detected from the CLI tools that are on PATH:

* **dpkg** (Debian/Ubuntu, KDE Neon) — ``dpkg-query`` lists,
  ``apt-get remove`` / ``apt-get purge`` removes (falls back to ``dpkg -r``
  / ``dpkg --purge``).
* **rpm** (Fedora, openSUSE, RHEL) — ``rpm -qa`` lists, ``dnf remove`` removes
  (falls back to ``rpm -e``).
* **pacman** (Arch) — ``pacman -Qi`` lists, ``pacman -Rns`` removes.
* **flatpak** — ``flatpak list --app`` lists, ``flatpak uninstall`` removes.
* **snap** — ``snap list`` lists, ``snap remove`` removes.

Removing a system package needs administrator rights.  The engine never calls
``sudo``: when a graphical session is available the command is wrapped in
``pkexec`` (a normal administrator password dialog); otherwise the exact
``sudo …`` command is returned for the user to run in a terminal.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable

BACKEND_LABELS: dict[str, str] = {
    "dpkg": "APT (dpkg)",
    "rpm": "RPM / DNF",
    "pacman": "Pacman",
    "flatpak": "Flatpak",
    "snap": "Snap",
}

# Backends whose remove command must run as root.
_ADMIN_BACKENDS = ("dpkg", "rpm", "pacman", "snap")

_SIZE_UNITS = {
    "B": 1,
    "KiB": 1024,
    "MiB": 1024 ** 2,
    "GiB": 1024 ** 3,
    "TiB": 1024 ** 4,
    "KB": 1000,
    "MB": 1000 ** 2,
    "GB": 1000 ** 3,
    "TB": 1000 ** 4,
}


@dataclass
class Package:
    """One installed package (from any backend)."""

    name: str
    version: str = ""
    description: str = ""
    size_bytes: int = 0
    backend: str = ""
    scope: str = ""  # flatpak: "system" or "user"

    @property
    def label(self) -> str:
        return BACKEND_LABELS.get(self.backend, self.backend)


@dataclass
class PackageSnapshot:
    """Everything the Package Uninstaller page needs for one refresh."""

    packages: list[Package] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Command runner
# --------------------------------------------------------------------------


def _run(cmd: list[str], timeout: float = 120.0) -> tuple[int, str, str]:
    """Run a command, returning ``(returncode, stdout, stderr)``.

    ``LC_ALL=C`` keeps the CLI output in English so the parsing below does not
    depend on the desktop language.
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


def _parse_size(text: str) -> int:
    """Parse a size like ``"12.34 MiB"`` (or a bare byte count) into bytes."""
    text = (text or "").strip()
    if not text:
        return 0
    parts = text.split()
    if len(parts) == 1:
        try:
            return int(float(parts[0]))
        except ValueError:
            return 0
    if len(parts) != 2:
        return 0
    try:
        value = float(parts[0])
    except ValueError:
        return 0
    return int(value * _SIZE_UNITS.get(parts[1], 0))


# --------------------------------------------------------------------------
# Backend detection
# --------------------------------------------------------------------------


def available_backends() -> list[str]:
    """Every package backend whose CLI tools are installed."""
    backends: list[str] = []
    if shutil.which("dpkg-query") and shutil.which("dpkg"):
        backends.append("dpkg")
    if shutil.which("rpm"):
        backends.append("rpm")
    if shutil.which("pacman"):
        backends.append("pacman")
    if shutil.which("flatpak"):
        backends.append("flatpak")
    if shutil.which("snap"):
        backends.append("snap")
    return backends


# --------------------------------------------------------------------------
# Listing per backend
# --------------------------------------------------------------------------

_DPKG_FORMAT = r"${Package}\t${Version}\t${Installed-Size}\t${binary:Summary}\t${Status}\n"
_RPM_FORMAT = r"%{NAME}\t%{VERSION}-%{RELEASE}\t%{SIZE}\t%{SUMMARY}\n"


def _list_dpkg() -> list[Package]:
    rc, out, _err = _run(["dpkg-query", "-W", "--showformat=" + _DPKG_FORMAT])
    if rc != 0 and not out.strip():
        return []
    packages: list[Package] = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        name, version, size_kib, summary, status = parts[:5]
        # Removed packages whose config files remain are still listed by
        # dpkg-query — only "install ok installed" is a real installation.
        if status.strip() != "install ok installed":
            continue
        try:
            size_bytes = int(size_kib) * 1024
        except ValueError:
            size_bytes = 0
        packages.append(
            Package(
                name=name,
                version=version,
                description=summary.strip(),
                size_bytes=size_bytes,
                backend="dpkg",
            )
        )
    return packages


def _list_rpm() -> list[Package]:
    rc, out, _err = _run(["rpm", "-qa", "--qf", _RPM_FORMAT])
    if rc != 0 and not out.strip():
        return []
    packages: list[Package] = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        name, version, size, summary = parts[:4]
        try:
            size_bytes = int(size)
        except ValueError:
            size_bytes = 0
        packages.append(
            Package(
                name=name,
                version=version,
                description=summary.strip(),
                size_bytes=size_bytes,
                backend="rpm",
            )
        )
    return packages


def _list_pacman() -> list[Package]:
    rc, out, _err = _run(["pacman", "-Qi"])
    if rc != 0 and not out.strip():
        return []
    packages: list[Package] = []
    for block in out.split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
        name = fields.get("Name")
        if not name:
            continue
        packages.append(
            Package(
                name=name,
                version=fields.get("Version", ""),
                description=fields.get("Description", ""),
                size_bytes=_parse_size(fields.get("Installed Size", "")),
                backend="pacman",
            )
        )
    return packages


def _list_flatpak() -> list[Package]:
    columns = "application,name,version,installation,size"
    rc, out, _err = _run(["flatpak", "list", "--app", f"--columns={columns}"])
    with_size = True
    if rc != 0:
        # Older flatpak builds may not know the size column.
        columns = "application,name,version,installation"
        rc, out, _err = _run(["flatpak", "list", "--app", f"--columns={columns}"])
        with_size = False
    if rc != 0:
        return []
    packages: list[Package] = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        app_id, name, version, installation = parts[0], parts[1], parts[2], parts[3]
        size_bytes = 0
        if with_size and len(parts) >= 5:
            size_bytes = _parse_size(parts[4])
        packages.append(
            Package(
                name=app_id,
                version=version,
                description=name,
                size_bytes=size_bytes,
                backend="flatpak",
                scope=installation.strip().lower(),
            )
        )
    return packages


def _list_snap() -> list[Package]:
    rc, out, _err = _run(["snap", "list"])
    if rc != 0 and not out.strip():
        return []
    packages: list[Package] = []
    lines = out.splitlines()
    for line in lines[1:]:  # first line is the header
        parts = line.split()
        if len(parts) < 2:
            continue
        description = f"Publisher: {parts[4]}" if len(parts) > 4 else ""
        packages.append(
            Package(
                name=parts[0],
                version=parts[1],
                description=description,
                backend="snap",
            )
        )
    return packages


_LISTERS: dict[str, Callable[[], list[Package]]] = {
    "dpkg": _list_dpkg,
    "rpm": _list_rpm,
    "pacman": _list_pacman,
    "flatpak": _list_flatpak,
    "snap": _list_snap,
}


def collect_packages(
    backends: list[str] | None = None,
    stage: Callable[[str], None] | None = None,
) -> PackageSnapshot:
    """Read every requested backend into one snapshot.

    *stage* is called with a short progress text before each backend (used by
    the worker to keep the UI informed).  A backend that fails or lists nothing
    adds a note instead of aborting the whole refresh.
    """
    snapshot = PackageSnapshot()
    wanted = list(backends) if backends is not None else available_backends()
    if not wanted:
        snapshot.notes.append(
            "No supported package manager was found (dpkg, rpm, pacman, flatpak, snap)."
        )
        return snapshot

    for backend in wanted:
        label = BACKEND_LABELS.get(backend, backend)
        if stage is not None:
            stage(f"Reading {label} packages…")
        lister = _LISTERS.get(backend)
        if lister is None:
            continue
        try:
            found = lister()
        except Exception as exc:  # noqa: BLE001 - keep the other backends working
            snapshot.notes.append(f"{label}: {exc}")
            continue
        if not found:
            snapshot.notes.append(f"No {label} packages were listed.")
        snapshot.packages.extend(found)

    snapshot.packages.sort(key=lambda p: (p.name.lower(), p.backend))
    return snapshot


# --------------------------------------------------------------------------
# Removing
# --------------------------------------------------------------------------


def build_remove_command(package: Package, purge: bool = False) -> list[str]:
    """The command (without any admin prefix) that removes *package*."""
    name = package.name
    backend = package.backend

    if backend == "dpkg":
        if shutil.which("apt-get"):
            return ["apt-get", "purge" if purge else "remove", "-y", name]
        return ["dpkg", "--purge" if purge else "--remove", name]
    if backend == "rpm":
        if shutil.which("dnf"):
            return ["dnf", "remove", "-y", name]
        return ["rpm", "-e", name]
    if backend == "pacman":
        return ["pacman", "-Rns", "--noconfirm", name]
    if backend == "flatpak":
        cmd = ["flatpak", "uninstall", "-y"]
        if package.scope == "system":
            cmd.append("--system")
        elif package.scope == "user":
            cmd.append("--user")
        cmd.append(name)
        return cmd
    if backend == "snap":
        return ["snap", "remove", name]
    raise ValueError(f"Unknown package backend: {backend}")


def needs_admin(package: Package) -> bool:
    """Does removing *package* need administrator rights?"""
    if package.backend == "flatpak":
        return package.scope == "system"
    return package.backend in _ADMIN_BACKENDS


def describe_remove(package: Package, purge: bool = False) -> str:
    """A human readable command line for the page's detail line."""
    try:
        cmd = build_remove_command(package, purge)
    except ValueError:
        return ""
    text = " ".join(shlex.quote(part) for part in cmd)
    return f"sudo {text}" if needs_admin(package) else text


def _has_display() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def remove_package(package: Package, purge: bool = False) -> tuple[bool, str]:
    """Remove *package* now, or return the command to run by hand.

    * When administrator rights are needed and a graphical session plus
      ``pkexec`` are available, the command is run through ``pkexec`` (a
      normal administrator password dialog).
    * Otherwise — no ``pkexec``, no display, or a user-level flatpak — the
      command runs directly, or, for a system backend without a way to
      authenticate, the exact ``sudo …`` command is returned.
    """
    try:
        cmd = build_remove_command(package, purge)
    except ValueError as exc:
        return False, str(exc)

    if needs_admin(package):
        if shutil.which("pkexec") and _has_display():
            cmd = ["pkexec", *cmd]
        else:
            text = " ".join(shlex.quote(part) for part in cmd)
            return False, (
                "Removing this package needs administrator rights — run this "
                f"in a terminal:\n\nsudo {text}"
            )

    rc, out, err = _run(cmd, timeout=900.0)
    if rc == 0:
        return True, f"Removed {package.name}"
    if rc == 126:
        return False, "Administrator authentication was cancelled."
    if rc == 127:
        return False, "Not authorised to remove this package."
    message = (err or out).strip()
    if message:
        tail = "\n".join(message.splitlines()[-6:])
        return False, f"{cmd[0]} failed (exit {rc}):\n{tail}"
    return False, f"{cmd[0]} failed (exit {rc})."
