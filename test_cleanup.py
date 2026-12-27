"""Tests for the disk cleanup engine.

Run from the repo root:  python3 -m unittest test_cleanup -v
"""

from __future__ import annotations

import os
import tempfile
import unittest

from serenesoft.cleanup_engine import Category, Cleaner, _offer_sample, SAMPLE_COUNT


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


class CleanupEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _cleaner(self, *categories: Category) -> Cleaner:
        return Cleaner(list(categories))

    # -- scan -------------------------------------------------------------

    def test_scan_measures_files(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        _write(os.path.join(cat_root, "a.bin"), b"x" * 100)
        _write(os.path.join(cat_root, "sub", "b.bin"), b"y" * 250)

        cleaner = self._cleaner(Category("t", "Test", "desc", (cat_root,)))
        report = cleaner.scan()

        self.assertEqual(len(report.categories), 1)
        result = report.categories[0]
        self.assertTrue(result.available)
        self.assertEqual(result.files, 2)
        self.assertEqual(result.bytes, 350)
        self.assertEqual(report.total_bytes, 350)

    def test_scan_missing_root_is_unavailable(self) -> None:
        cleaner = self._cleaner(
            Category("t", "Test", "desc", (os.path.join(self.root, "nope"),))
        )
        report = cleaner.scan()
        self.assertFalse(report.categories[0].available)
        self.assertEqual(report.total_bytes, 0)

    def test_scan_does_not_delete(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        target = os.path.join(cat_root, "keep.bin")
        _write(target, b"data")

        self._cleaner(Category("t", "Test", "desc", (cat_root,))).scan()
        self.assertTrue(os.path.exists(target))

    def test_excluded_subtree_is_not_counted(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        owned = os.path.join(cat_root, "thumbnails")
        _write(os.path.join(cat_root, "other.bin"), b"a" * 100)
        _write(os.path.join(owned, "thumb.bin"), b"b" * 400)

        cleaner = self._cleaner(
            Category("app", "App cache", "desc", (cat_root,), exclude=(owned,))
        )
        report = cleaner.scan()
        self.assertEqual(report.categories[0].files, 1)
        self.assertEqual(report.categories[0].bytes, 100)

    def test_samples_are_the_biggest_files(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        for i, size in enumerate((10, 500, 3, 900, 40)):
            _write(os.path.join(cat_root, f"f{i}.bin"), b"z" * size)

        report = self._cleaner(Category("t", "Test", "desc", (cat_root,))).scan()
        sizes = [size for _path, size in report.categories[0].samples]
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        self.assertEqual(sizes[0], 900)
        self.assertLessEqual(len(sizes), SAMPLE_COUNT)

    def test_offer_sample_keeps_largest(self) -> None:
        heap: list[tuple[int, str]] = []
        for size in range(1, 30):
            _offer_sample(heap, size, f"p{size}")
        sizes = sorted(s for s, _ in heap)
        self.assertEqual(len(heap), SAMPLE_COUNT)
        self.assertEqual(sizes[0], 30 - SAMPLE_COUNT)
        self.assertEqual(sizes[-1], 29)

    def test_cancellation_during_scan(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        for i in range(50):
            _write(os.path.join(cat_root, f"f{i}.bin"), b"x" * 10)

        state = {"n": 0}

        def cancel_check() -> bool:
            state["n"] += 1
            return state["n"] > 5

        report = self._cleaner(Category("t", "Test", "desc", (cat_root,))).scan(
            cancel_check=cancel_check
        )
        self.assertTrue(report.cancelled)

    # -- clean --------------------------------------------------------------

    def test_clean_deletes_contents_but_keeps_root(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        _write(os.path.join(cat_root, "a.bin"), b"x" * 100)
        _write(os.path.join(cat_root, "nested", "b.bin"), b"y" * 50)

        cleaner = self._cleaner(Category("t", "Test", "desc", (cat_root,)))
        report = cleaner.clean(["t"])

        self.assertEqual(report.freed_bytes, 150)
        self.assertEqual(report.deleted_files, 2)
        self.assertTrue(os.path.isdir(cat_root))
        self.assertEqual(os.listdir(cat_root), [])

    def test_clean_respects_exclusions(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        owned = os.path.join(cat_root, "thumbnails")
        _write(os.path.join(cat_root, "junk.bin"), b"a" * 100)
        keep = os.path.join(owned, "thumb.bin")
        _write(keep, b"b" * 400)

        cleaner = self._cleaner(
            Category("app", "App cache", "desc", (cat_root,), exclude=(owned,))
        )
        report = cleaner.clean(["app"])

        self.assertEqual(report.freed_bytes, 100)
        self.assertTrue(os.path.exists(keep))
        self.assertFalse(os.path.exists(os.path.join(cat_root, "junk.bin")))

    def test_clean_ignores_unselected_categories(self) -> None:
        root_a = os.path.join(self.root, "a")
        root_b = os.path.join(self.root, "b")
        _write(os.path.join(root_a, "x.bin"), b"a" * 10)
        _write(os.path.join(root_b, "y.bin"), b"b" * 20)

        cleaner = self._cleaner(
            Category("a", "A", "desc", (root_a,)),
            Category("b", "B", "desc", (root_b,)),
        )
        report = cleaner.clean(["a"])

        self.assertEqual(report.freed_bytes, 10)
        self.assertEqual(report.per_category, {"a": 10})
        self.assertTrue(os.path.exists(os.path.join(root_b, "y.bin")))

    def test_clean_symlink_is_removed_without_touching_target(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        target = os.path.join(self.root, "outside.bin")
        _write(target, b"precious")
        os.makedirs(cat_root)
        link = os.path.join(cat_root, "link.bin")
        os.symlink(target, link)

        cleaner = self._cleaner(Category("t", "Test", "desc", (cat_root,)))
        cleaner.clean(["t"])

        self.assertFalse(os.path.lexists(link))
        self.assertTrue(os.path.exists(target))

    def test_clean_cancellation_stops_early(self) -> None:
        cat_root = os.path.join(self.root, "cache")
        for i in range(40):
            _write(os.path.join(cat_root, f"f{i}.bin"), b"x" * 10)

        state = {"n": 0}

        def cancel_check() -> bool:
            state["n"] += 1
            return state["n"] > 5

        report = self._cleaner(Category("t", "Test", "desc", (cat_root,))).clean(
            ["t"], cancel_check=cancel_check
        )
        self.assertTrue(report.cancelled)
        self.assertLess(report.deleted_files, 40)


if __name__ == "__main__":
    unittest.main()
