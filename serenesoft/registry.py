"""Module registry for the SereneSoft Utilities suite.

Every tool in the suite is described here. ``available`` modules get a real
page; the rest are shown as planned in the dashboard and sidebar.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModuleInfo:
    key: str
    name: str
    blurb: str
    available: bool = False


MODULES: list[ModuleInfo] = [
    ModuleInfo(
        key="dupfinder",
        name="Duplicate File Finder",
        blurb="Find identical files by content, preview them and reclaim disk space safely.",
        available=True,
    ),
    ModuleInfo(
        key="cleanup",
        name="Disk Cleanup",
        blurb="One-click cleaning of caches, journal logs, temporary files and trash.",
        available=True,
    ),
    ModuleInfo(
        key="malware",
        name="Malware Scanner",
        blurb="ClamAV and YARA powered scans with a quarantine folder and reports.",
        available=True,
    ),
    ModuleInfo(
        key="startup",
        name="Startup & Services",
        blurb="Manage autostart apps, systemd user units and background services.",
        available=True,
    ),
    ModuleInfo(
        key="uninstall",
        name="Package Uninstaller",
        blurb="Browse installed packages (apt, dnf, flatpak, snap) and remove leftovers.",
        available=True,
    ),
]
