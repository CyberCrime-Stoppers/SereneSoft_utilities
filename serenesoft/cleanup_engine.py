"""Disk cleanup engine.

Pure Python (no Qt) so it can be tested, scripted or driven by the GUI.

A :class:`Category` describes one kind of reclaimable data: a set of
directories whose *contents* may be deleted because the owning application
rebuilds them (caches, thumbnails, trash).  Scanning only measures.  Cleaning
deletes the contents of the chosen categories and never removes a category
root directory itself.

Safety rules:
  * only paths inside the declared category roots are touched;
  * symlinks are never followed (a symlink is removed as a link, not its
    target);
  * excluded sub-trees (owned by a more specific category) are skipped so two
    categories never count or delete the same file twice;
  * the root directories themselves are kept so applications that expect a
    cache directory still find one.
"""

from __future__ import annotations

import heapq
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator

SAMPLE_COUNT = 12  # biggest files kept per category for the preview


# --------------------------------------------------------------------------
# Categories
# --------------------------------------------------------------------------

# Cache sub-directories that live under ~/.cache but belong to their own,
# more specific category.  "app-cache" excludes them so nothing is counted
# (or deleted) twice.
_OWNED_CACHE_DIRS = (
    "~/.cache/thumbnails",
    "~/.cache/google-chrome",
    "~/.cache/chromium",
    "~/.cache/mozilla",
    "~/.cache/BraveSoftware",
    "~/.cache/microsoft-edge",
    "~/.cache/vivaldi",
    "~/.cache/opera",
    "~/.cache/pip",
    "~/.cache/yarn",
    "~/.cache/node-gyp",
    "~/.cache/go-build",
)


@dataclass(frozen=True)
class Category:
    """One kind of reclaimable data."""

    key: str
    name: str
    description: str
    roots: tuple[str, ...]
    exclude: tuple[str, ...] = ()
    needs_root: bool = False
    default_checked: bool = True
    hint: str = ""


def default_categories() -> list[Category]:
    """The built-in cleanup categories for a Linux desktop."""

    return [
        Category(
            key="app-cache",
            name="Application caches",
            description=(
                "Generic application cache in ~/.cache — applications rebuild "
                "it on demand."
            ),
            roots=("~/.cache",),
            exclude=_OWNED_CACHE_DIRS,
        ),
        Category(
            key="thumbnails",
            name="Thumbnail cache",
            description="File-manager and photo previews; regenerated when needed.",
            roots=("~/.cache/thumbnails",),
        ),
        Category(
            key="browser-cache",
            name="Web browser caches",
            description=(
                "Cached web content for Chromium, Chrome, Firefox, Brave, "
                "Edge, Vivaldi and Opera."
            ),
            roots=(
                "~/.cache/google-chrome",
                "~/.cache/chromium",
                "~/.cache/mozilla",
                "~/.cache/BraveSoftware",
                "~/.cache/microsoft-edge",
                "~/.cache/vivaldi",
                "~/.cache/opera",
            ),
        ),
        Category(
            key="dev-cache",
            name="Developer tool caches",
            description="pip, npm, yarn, node-gyp, Go and Cargo download caches.",
            roots=(
                "~/.cache/pip",
                "~/.npm/_cacache",
                "~/.cache/yarn",
                "~/.cache/node-gyp",
                "~/.cache/go-build",
                "~/.cargo/registry/cache",
            ),
        ),
        Category(
            key="trash",
            name="Trash",
            description="Files and folders currently sitting in the XDG Trash.",
            roots=("~/.local/share/Trash/files", "~/.local/share/Trash/info"),
        ),
        Category(
            key="journal",
            name="Systemd journal",
            description="Archived system logs under /var/log/journal.",
            roots=("/var/log/journal",),
            needs_root=True,
            default_checked=False,
            hint="Needs administrator rights — run: sudo journalctl --vacuum-time=7d",
        ),
        Category(
            key="apt-cache",
            name="APT package cache",
            description="Downloaded .deb packages under /var/cache/apt/archives.",
            roots=("/var/cache/apt/archives",),
            needs_root=True,
            default_checked=False,
            hint="Needs administrator rights — run: sudo apt-get clean",
        ),
    ]


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


@dataclass
class CategoryResult:
    """What a scan found for one category."""

    key: str
    name: str
    description: str
    paths: list[str] = field(default_factory=list)
    bytes: int = 0
    files: int = 0
    errors: int = 0
    available: bool = True
    needs_root: bool = False
    default_checked: bool = True
    hint: str = ""
    note: str = ""
    samples: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class ScanReport:
    categories: list[CategoryResult] = field(default_factory=list)
    elapsed: float = 0.0
    cancelled: bool = False

    @property
    def total_bytes(self) -> int:
        return sum(c.bytes for c in self.categories)

    @property
    def total_files(self) -> int:
        return sum(c.files for c in self.categories)

    @property
    def total_errors(self) -> int:
        return sum(c.errors for c in self.categories)

    @property
    def available_categories(self) -> list[CategoryResult]:
        return [c for c in self.categories if c.available]


@dataclass
class CleanReport:
    freed_bytes: int = 0
    deleted_files: int = 0
    failed: int = 0
    per_category: dict[str, int] = field(default_factory=dict)
    messages: list[str] = field(default_factory=list)
    elapsed: float = 0.0
    cancelled: bool = False


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _expand(template: str) -> str:
    return os.path.abspath(os.path.expanduser(template))


def _is_excluded(path: str, excludes: list[str]) -> bool:
    for prefix in excludes:
        if path == prefix or path.startswith(prefix + os.sep):
            return True
    return False


def _iter_tree(
    root: str,
    excludes: list[str],
    onerror: Callable[[OSError], None] | None = None,
) -> Iterator[tuple[str, list[str], list[str]]]:
    """os.walk with symlinks off and excluded sub-trees pruned.

    Directory symlinks are reported as files: ``os.walk`` does not descend
    into them (``followlinks=False``) and the clean pass should remove the
    link itself, not try to ``rmdir`` its target.
    """

    for dirpath, dirnames, filenames in os.walk(
        root, topdown=True, followlinks=False, onerror=onerror
    ):
        if excludes:
            dirnames[:] = [
                d
                for d in dirnames
                if not _is_excluded(os.path.join(dirpath, d), excludes)
            ]
        links = [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]
        if links:
            dirnames[:] = [d for d in dirnames if d not in links]
            filenames = list(filenames) + links
        yield dirpath, dirnames, filenames


def _offer_sample(heap: list[tuple[int, str]], size: int, path: str) -> None:
    """Keep the SAMPLE_COUNT biggest (size, path) pairs in a small max-heap."""

    if len(heap) < SAMPLE_COUNT:
        heapq.heappush(heap, (size, path))
    elif size > heap[0][0]:
        heapq.heapreplace(heap, (size, path))


# --------------------------------------------------------------------------
# The cleaner
# --------------------------------------------------------------------------


class Cleaner:
    """Measure and clean reclaimable disk space."""

    def __init__(self, categories: Iterable[Category] | None = None) -> None:
        self.categories: list[Category] = list(
            default_categories() if categories is None else categories
        )

    # -- scan ----------------------------------------------------------------

    def scan(
        self,
        keys: Iterable[str] | None = None,
        progress: Callable[[int, int, str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> ScanReport:
        """Measure every (or the selected) category.  Never deletes anything."""

        started = time.monotonic()
        report = ScanReport()
        wanted = set(keys) if keys is not None else None

        for category in self.categories:
            if wanted is not None and category.key not in wanted:
                continue

            result = CategoryResult(
                key=category.key,
                name=category.name,
                description=category.description,
                needs_root=category.needs_root,
                default_checked=category.default_checked,
                hint=category.hint,
            )
            excludes = [_expand(p) for p in category.exclude]
            roots = [_expand(p) for p in category.roots]
            existing = [r for r in roots if os.path.isdir(r)]
            result.paths = existing

            if not existing:
                result.available = False
                result.note = category.hint or "Not present on this system."
                report.categories.append(result)
                continue

            samples: list[tuple[int, str]] = []
            last_emit = 0.0

            def onerror(_err: OSError) -> None:
                result.errors += 1

            for root in existing:
                for dirpath, _dirnames, filenames in _iter_tree(root, excludes, onerror):
                    if cancel_check is not None and cancel_check():
                        report.cancelled = True
                        report.elapsed = time.monotonic() - started
                        return report
                    for name in filenames:
                        if cancel_check is not None and cancel_check():
                            report.cancelled = True
                            report.elapsed = time.monotonic() - started
                            return report
                        path = os.path.join(dirpath, name)
                        try:
                            size = os.lstat(path).st_size
                        except OSError:
                            result.errors += 1
                            continue
                        result.files += 1
                        result.bytes += size
                        _offer_sample(samples, size, path)
                        if progress is not None and time.monotonic() - last_emit >= 0.05:
                            last_emit = time.monotonic()
                            progress(result.files, 0, path)

            result.samples = [(p, s) for s, p in sorted(samples, reverse=True)]
            report.categories.append(result)

        report.elapsed = time.monotonic() - started
        return report

    # -- clean ---------------------------------------------------------------

    def clean(
        self,
        keys: Iterable[str],
        progress: Callable[[int, int, str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> CleanReport:
        """Delete the contents of the selected categories.

        Files are removed for good (this is the point of a disk cleaner) but
        only inside the declared roots.  Directory roots stay in place and are
        emptied recursively.
        """

        started = time.monotonic()
        report = CleanReport()
        wanted = set(keys)

        for category in self.categories:
            if category.key not in wanted:
                continue

            excludes = [_expand(p) for p in category.exclude]
            before_failed = report.failed

            for root_template in category.roots:
                root = _expand(root_template)
                if not os.path.isdir(root):
                    continue
                if self._clean_root(root, excludes, category.key, report, progress, cancel_check):
                    if report.cancelled:
                        report.elapsed = time.monotonic() - started
                        return report

            # A category that could not be cleaned at all usually means it
            # needs administrator rights — hand the user the exact command.
            if report.failed > before_failed and category.hint:
                if category.hint not in report.messages:
                    report.messages.append(category.hint)

        report.elapsed = time.monotonic() - started
        return report

    def _clean_root(
        self,
        root: str,
        excludes: list[str],
        category_key: str,
        report: CleanReport,
        progress: Callable[[int, int, str], None] | None,
        cancel_check: Callable[[], bool] | None,
    ) -> bool:
        """Delete everything under *root*; returns True when cancelled."""

        directories: list[str] = []

        def onerror(_err: OSError) -> None:
            report.failed += 1

        for dirpath, _dirnames, filenames in _iter_tree(root, excludes, onerror):
            directories.append(dirpath)
            for name in filenames:
                if cancel_check is not None and cancel_check():
                    report.cancelled = True
                    return True
                path = os.path.join(dirpath, name)
                try:
                    size = os.lstat(path).st_size
                except OSError:
                    report.failed += 1
                    continue
                try:
                    os.remove(path)
                except OSError:
                    report.failed += 1
                    continue
                report.freed_bytes += size
                report.deleted_files += 1
                report.per_category[category_key] = (
                    report.per_category.get(category_key, 0) + size
                )
                if progress is not None:
                    progress(report.deleted_files, 0, path)

        # Remove the now-empty sub-directories, deepest first.  The root
        # itself stays.
        for directory in reversed(directories):
            if directory == root:
                continue
            try:
                os.rmdir(directory)
            except OSError:
                pass

        return False
