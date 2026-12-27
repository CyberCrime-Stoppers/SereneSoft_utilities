"""Tests for the duplicate finder engine.

Run from the repo root:  python3 -m unittest test_dupfinder -v
"""

from __future__ import annotations

import os
import tempfile
import unittest

from serenesoft.dupfinder.engine import DuplicateFinder, _hash_file


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


class DuplicateFinderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_finds_content_duplicates(self) -> None:
        _write(os.path.join(self.root, "a", "one.txt"), b"hello world" * 100)
        _write(os.path.join(self.root, "b", "two.txt"), b"hello world" * 100)
        _write(os.path.join(self.root, "c", "unique.txt"), b"something else entirely" * 100)

        result = DuplicateFinder(min_size=0).find([self.root])

        self.assertEqual(result.duplicate_groups, 1)
        self.assertEqual(len(result.groups[0].paths), 2)
        self.assertEqual(result.wasted_bytes, result.groups[0].size)

    def test_ignores_same_size_different_content(self) -> None:
        _write(os.path.join(self.root, "x.bin"), b"A" * 5000)
        _write(os.path.join(self.root, "y.bin"), b"B" * 5000)

        result = DuplicateFinder(min_size=0).find([self.root])
        self.assertEqual(result.duplicate_groups, 0)

    def test_min_size_filter(self) -> None:
        _write(os.path.join(self.root, "a.txt"), b"small")
        _write(os.path.join(self.root, "b.txt"), b"small")
        _write(os.path.join(self.root, "c.bin"), b"Z" * 2048)
        _write(os.path.join(self.root, "d.bin"), b"Z" * 2048)

        result = DuplicateFinder(min_size=1024).find([self.root])
        self.assertEqual(result.duplicate_groups, 1)
        self.assertEqual(len(result.groups[0].paths), 2)

    def test_hidden_files_excluded_when_asked(self) -> None:
        _write(os.path.join(self.root, ".hidden"), b"dup content")
        _write(os.path.join(self.root, "visible"), b"dup content")

        result = DuplicateFinder(min_size=0, include_hidden=False).find([self.root])
        self.assertEqual(result.duplicate_groups, 0)

        result = DuplicateFinder(min_size=0, include_hidden=True).find([self.root])
        self.assertEqual(result.duplicate_groups, 1)

    def test_cancellation(self) -> None:
        for i in range(30):
            _write(os.path.join(self.root, f"f{i}.bin"), b"same bytes" * 200)

        state = {"n": 0}

        def cancel_check() -> bool:
            state["n"] += 1
            return state["n"] > 5

        result = DuplicateFinder(min_size=0).find([self.root], cancel_check=cancel_check)
        self.assertTrue(result.cancelled)

    def test_hash_is_deterministic(self) -> None:
        path = os.path.join(self.root, "h.bin")
        _write(path, b"abc" * 1000)
        self.assertEqual(_hash_file(path), _hash_file(path))

    def test_missing_directory_is_ignored(self) -> None:
        result = DuplicateFinder(min_size=0).find([os.path.join(self.root, "nope")])
        self.assertEqual(result.duplicate_groups, 0)

    def test_accepts_individual_files_as_roots(self) -> None:
        a = os.path.join(self.root, "a.bin")
        b = os.path.join(self.root, "b.bin")
        c = os.path.join(self.root, "c.bin")
        _write(a, b"same content here")
        _write(b, b"same content here")
        _write(c, b"unique content data")

        result = DuplicateFinder(min_size=0).find([a, b, c])
        self.assertEqual(result.duplicate_groups, 1)
        self.assertEqual(len(result.groups[0].paths), 2)

    def test_mixed_folder_and_file_roots(self) -> None:
        folder_file = os.path.join(self.root, "folder", "one.bin")
        loose_file = os.path.join(self.root, "loose.bin")
        _write(folder_file, b"shared bytes" * 50)
        _write(loose_file, b"shared bytes" * 50)

        result = DuplicateFinder(min_size=0).find([os.path.join(self.root, "folder"), loose_file])
        self.assertEqual(result.duplicate_groups, 1)
        self.assertEqual(len(result.groups[0].paths), 2)

    def test_non_recursive_skips_subfolders(self) -> None:
        _write(os.path.join(self.root, "top.bin"), b"X" * 2048)
        _write(os.path.join(self.root, "sub", "deep.bin"), b"X" * 2048)

        recursive = DuplicateFinder(min_size=0).find([self.root])
        self.assertEqual(recursive.duplicate_groups, 1)

        flat = DuplicateFinder(min_size=0, recursive=False).find([self.root])
        self.assertEqual(flat.duplicate_groups, 0)

    def test_overlapping_roots_do_not_double_count(self) -> None:
        a = os.path.join(self.root, "a.bin")
        b = os.path.join(self.root, "b.bin")
        _write(a, b"identical" * 100)
        _write(b, b"identical" * 100)

        # The file is reachable both directly and through the folder root.
        result = DuplicateFinder(min_size=0).find([self.root, a])
        self.assertEqual(result.duplicate_groups, 1)
        self.assertEqual(len(result.groups[0].paths), 2)
        self.assertEqual(result.files_scanned, 2)


if __name__ == "__main__":
    unittest.main()
