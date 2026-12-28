## DO NOT INSTALL IF YOU DON'T KNOW WHAT YOUR DOING, THIS IS STILL IN EARLY DEVELOPMENT, USE IT AT YOUR OWN RISK. TESTING STAGES.
## AI DRIVEN, THEN A HUMAN WILL GO THROUGH AND FIX, DEBUG FOR BETTERING FOR POWER USERS, AND ITS FUTURE GOAL

# SereneSoft_Utilities Summory.
SereneSoft it's like a Glarysoft Win Util. for Linux. It's for finding - bugs, Malware, Disk Cleanup, Duplicate Finder, etc.... It's available for KDE/Arch and SereneOS Based Systems.

### SereneSoft Utilities, Version Release.
 - Version: v1.0.0.0-4
 - Release: 12-27-2026 [MM/DD/YYYY]
 - Version Date: v1.0.0.0-1(Duplicate File Finder) 12-27-2026 [MM/DD/YYYY]
 - Version Date: v1.0.0.0-2(Disk Cleanup) 12-27-2026 [MM/DD/YYYY]
 - Version Date: v1.0.0.0-3(Malware Scanner) 12-27-2026 [MM/DD/YYYY]
 - Version Date: v1.0.0.0-4(Startup & Services) 12-27-2026 [MM/DD/YYYY]
 - Version Date: v1.0.0.0-4(Package Uninstaller) 12-28-2026 [MM/DD/YYYY]
 - Created By: SereneForge, Scott Dev, and SereneOS Team.
 - Product Name: SereneSoft_utilities
 - Supported OS: Arch/KDE + With Qt Capatabilities.
 - Code Languages: .
 - Code Libraries: .
 
# SereneSoft Utilities

A calm, privacy-respecting maintenance suite for Linux —  Built with Python 3 and PySide6 (Qt6).

No telemetry, no accounts, no network calls. Everything runs on your machine.

## Modules

| Module | Status |
| --- | --- |
| Duplicate File Finder | **v1 — working** |
| Disk Cleanup | **v1 — working** |
| Malware Scanner | **v1 — working** |
| Startup & Services | **v1 — working** |
| Package Uninstaller | **v1 — working** |

## Requirements

- Python 3.10+
- PySide6 (`pip install PySide6` or your distro's `python3-pyside6` package)
- Optional: `send2trash` (`pip install send2trash`) for the freedesktop trash
  implementation. Without it a built-in XDG trash fallback is used.
- Optional: `clamscan`/`clamdscan` and `yara` CLIs for the Malware Scanner.
  A VirusTotal API key (stored in the app, not in the repo) enables hash
  lookups for findings.

## Run it

From the repo root:

```bash
python3 -m serenesoft
```

## Run the tests

```bash
python3 -m unittest test_dupfinder -v
python3 -m unittest test_cleanup -v
python3 -m unittest test_malware -v
python3 -m unittest test_startup -v
```

## How the Duplicate Finder works

1. **Choose locations** — *Choose Locations…* opens a setup dialog where you
   build the scan set: any mix of folders and individual files, added with
   the picker buttons or by dragging them onto the list. The same dialog
   holds the options (minimum size, recursive subfolders, hidden files,
   follow symlinks). The set is remembered between runs.
2. **Size pass** — walk the chosen locations, collect every file and group
   them by size. A file whose size is unique cannot have a duplicate, so it
   is dropped without ever being read. Files reachable from more than one
   location (overlapping folders, the same file picked twice) are counted
   once.
3. **Hash pass** — only the files whose size matches at least one other file
   are hashed, using BLAKE2b in 1 MiB chunks (large files never need to fit in
   memory).
4. **Grouping** — files that share size and digest become a duplicate group,
   sorted by recoverable space.

### Safety

- Nothing is deleted until you tick or select files and confirm a dialog.
- Deletion always goes through the desktop Trash (XDG), so files can be
  restored. There is no "delete permanently" path.
- Scanning runs on a background thread and can be stopped at any time.

## Project layout

```
serenesoft/
  app.py            entry point: QApplication, settings, theme
  main_window.py    sidebar navigation + stacked pages
  theme.py          Serene dark/light theme (QSS + palette)
  registry.py       module catalogue (what exists, what is planned)
  utils.py          shared helpers (human_size)
  dupfinder/
    engine.py       pure-Python duplicate finder (no Qt, unit-tested)
    worker.py       Qt thread wrapper around the engine
    scan_dialog.py  popup: pick folders/files + scan options
    page.py         the Duplicate File Finder page
test_dupfinder.py   unit tests for the engine
```

## Design notes

- The suite shell is deliberately generic: `registry.py` lists every module,
  and `main_window.py` builds a page for each one marked `available=True`.
  Adding Disk Cleanup or the Malware Scanner means writing its page and
  flipping that flag.
- The engine is Qt-free on purpose, so it can be driven from a CLI or a test
  without a display server.

## License

GPL-3.0 — see `LICENSE`.
