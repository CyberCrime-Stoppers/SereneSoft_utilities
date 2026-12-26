"""Duplicate file finder engine.

Pure Python (no Qt) so it can be tested, scripted or driven by the GUI.

Strategy:
  1. Walk the scan roots and collect candidate files, grouped by size.
     Files whose size is unique cannot have duplicates, so they are dropped.
  2. Hash only the files in size groups with 2+ members (blake2b, read in
     chunks so very large files do not need to fit in memory).
  3. Group by digest; anything with 2+ paths is a duplicate group.

Optional filters (``min_size``, ``max_size``, ``include_hidden``,
``follow_symlinks``) narrow the search without changing correctness.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Callable, Iterable

CHUNK_SIZE = 1024 * 1024  # 1 MiB

# Directories we never descend into when they appear as scan roots themselves;
# they are only skipped when they are *inside* a chosen root.
_SKIP_DIRS = {
    "proc", "sys", "dev", "run", "lost+found",
}


@dataclass
class DuplicateGroup:
    """A set of files with identical content."""

    digests: str
    size: int
    paths: list[str] = field(default_factory=list)

    @property
    def wasted_bytes(self) -> int:
        """Space that would be freed by keeping one copy."""
        return self.size * max(len(self.paths) - 1, 0)


@dataclass
class FindResult:
    groups: list[DuplicateGroup] = field(default_factory=list)
    files_scanned: int = 0
    files_hashed: int = 0
    bytes_hashed: int = 0
    elapsed: float = 0.0
    cancelled: bool = False
    errors: int = 0

    @property
    def duplicate_groups(self) -> int:
        return len(self.groups)

    @property
    def duplicate_files(self) -> int:
        return sum(len(g.paths) - 1 for g in self.groups)

    @property
    def wasted_bytes(self) -> int:
        return sum(g.wasted_bytes for g in self.groups)


class Cancelled(Exception):
    """Raised internally when the caller asks to stop the scan."""


def _hash_file(
    path: str,
    cancel_check: Callable[[], bool] | None = None,
    chunk_size: int = CHUNK_SIZE,
) -> str:
    digest = hashlib.blake2b()
    with open(path, "rb") as handle:
        while True:
            if cancel_check is not None and cancel_check():
                raise Cancelled()
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


class DuplicateFinder:
    """Find duplicate files under one or more roots."""

    def __init__(
        self,
        min_size: int = 1024,
        max_size: int | None = None,
        include_hidden: bool = True,
        follow_symlinks: bool = False,
        chunk_size: int = CHUNK_SIZE,
    ) -> None:
        self.min_size = min_size
        self.max_size = max_size
        self.include_hidden = include_hidden
        self.follow_symlinks = follow_symlinks
        self.chunk_size = chunk_size

    # -- public API ---------------------------------------------------------

    def find(
        self,
        roots: Iterable[str],
        progress: Callable[[int, int, str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> FindResult:
        import time

        started = time.monotonic()
        result = FindResult()

        by_size: dict[int, list[str]] = {}
        try:
            for root in roots:
                self._collect(root, by_size, result, progress, cancel_check)
        except Cancelled:
            result.cancelled = True
            result.elapsed = time.monotonic() - started
            return result

        candidates = [(size, paths) for size, paths in by_size.items() if len(paths) > 1]
        total_hashes = sum(len(p) for _, p in candidates)
        done = 0
        hashed_bytes = 0

        by_digest: dict[tuple[int, str], DuplicateGroup] = {}
        for size, paths in candidates:
            for path in paths:
                if cancel_check is not None and cancel_check():
                    result.cancelled = True
                    result.elapsed = time.monotonic() - started
                    return result
                try:
                    digest = _hash_file(path, cancel_check, self.chunk_size)
                except Cancelled:
                    result.cancelled = True
                    result.elapsed = time.monotonic() - started
                    return result
                except OSError:
                    result.errors += 1
                    done += 1
                    continue
                done += 1
                hashed_bytes += size
                result.files_hashed += 1
                key = (size, digest)
                group = by_digest.get(key)
                if group is None:
                    group = DuplicateGroup(digests=digest, size=size, paths=[path])
                    by_digest[key] = group
                else:
                    group.paths.append(path)
                if progress is not None:
                    progress(done, total_hashes, path)

        result.bytes_hashed = hashed_bytes
        result.groups = sorted(
            (g for g in by_digest.values() if len(g.paths) > 1),
            key=lambda g: g.wasted_bytes,
            reverse=True,
        )
        result.elapsed = time.monotonic() - started
        return result

    # -- internals ----------------------------------------------------------

    def _collect(
        self,
        root: str,
        by_size: dict[int, list[str]],
        result: FindResult,
        progress: Callable[[int, int, str], None] | None,
        cancel_check: Callable[[], bool] | None,
    ) -> None:
        root = os.path.abspath(os.path.expanduser(root))
        if not os.path.isdir(root):
            return
        for dirpath, dirnames, filenames in os.walk(root, followlinks=self.follow_symlinks):
            if cancel_check is not None and cancel_check():
                raise Cancelled()
            dirnames[:] = [
                d for d in dirnames
                if d not in _SKIP_DIRS and (self.include_hidden or not d.startswith("."))
            ]
            for name in filenames:
                if cancel_check is not None and cancel_check():
                    raise Cancelled()
                if not self.include_hidden and name.startswith("."):
                    continue
                path = os.path.join(dirpath, name)
                try:
                    if not self.follow_symlinks and os.path.islink(path):
                        continue
                    stat = os.stat(path)
                except OSError:
                    result.errors += 1
                    continue
                if not os.path.isfile(path):
                    continue
                size = stat.st_size
                if size < self.min_size:
                    continue
                if self.max_size is not None and size > self.max_size:
                    continue
                result.files_scanned += 1
                by_size.setdefault(size, []).append(path)
                if progress is not None:
                    progress(result.files_scanned, 0, path)
