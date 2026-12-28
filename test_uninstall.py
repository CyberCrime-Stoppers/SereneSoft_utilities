"""Tests for the Package Uninstaller engine.

Run from the repo root:  python3 -m unittest test_uninstall -v

The tests never run a real package manager: ``uninstall_engine._run`` and
``shutil.which`` are stubbed, so listing and removal commands are checked
against fixed text output only.
"""

from __future__ import annotations

import unittest
from unittest import mock

from serenesoft import uninstall_engine as ue


DPKG_OUT = (
    "bash\t5.2-1\t6000\tGNU Bourne Again SHell\tinstall ok installed\n"
    "zlib1g\t1:1.3-1\t200\tcompression library\tinstall ok installed\n"
    "removed-pkg\t1.0\t100\told config leftovers\tdeinstall ok config-files\n"
)

RPM_OUT = (
    "bash\t5.2-1.fc40\t6400000\tGNU Bourne Again SHell\n"
    "coreutils\t9.5-1.fc40\t12000000\tGNU core utilities\n"
)

PACMAN_OUT = (
    "Name            : bash\n"
    "Version         : 5.2.026-2\n"
    "Description     : The GNU Bourne Again shell\n"
    "Installed Size  : 8.34 MiB\n"
    "\n"
    "Name            : coreutils\n"
    "Version         : 9.5-1\n"
    "Description     : GNU core utilities\n"
    "Installed Size  : 12.00 MiB\n"
)

FLATPAK_OUT = (
    "org.mozilla.firefox\tFirefox\t126.0\tsystem\t250.5 MiB\n"
    "com.example.app\tExample\t1.0\tuser\t10.0 MiB\n"
)

SNAP_OUT = (
    "Name       Version   Rev   Tracking   Publisher   Notes\n"
    "firefox    126.0     4000  stable     mozilla✓    -\n"
    "core22     202405    1560  latest     canonical✓  base\n"
)


def _fake_run_factory(rc: int, out: str, err: str = ""):
    def fake_run(cmd, timeout=120.0):
        return rc, out, err

    return fake_run


class ParserTests(unittest.TestCase):
    def test_dpkg_parser_skips_config_files_status(self) -> None:
        with mock.patch.object(ue, "_run", _fake_run_factory(0, DPKG_OUT)):
            packages = ue._list_dpkg()
        self.assertEqual([p.name for p in packages], ["bash", "zlib1g"])
        bash = packages[0]
        self.assertEqual(bash.version, "5.2-1")
        self.assertEqual(bash.size_bytes, 6000 * 1024)
        self.assertEqual(bash.description, "GNU Bourne Again SHell")
        self.assertEqual(bash.backend, "dpkg")

    def test_rpm_parser(self) -> None:
        with mock.patch.object(ue, "_run", _fake_run_factory(0, RPM_OUT)):
            packages = ue._list_rpm()
        self.assertEqual([p.name for p in packages], ["bash", "coreutils"])
        self.assertEqual(packages[0].size_bytes, 6400000)
        self.assertEqual(packages[1].description, "GNU core utilities")

    def test_pacman_parser(self) -> None:
        with mock.patch.object(ue, "_run", _fake_run_factory(0, PACMAN_OUT)):
            packages = ue._list_pacman()
        self.assertEqual([p.name for p in packages], ["bash", "coreutils"])
        self.assertEqual(packages[0].version, "5.2.026-2")
        self.assertEqual(packages[0].size_bytes, int(8.34 * 1024 ** 2))
        self.assertEqual(packages[1].size_bytes, 12 * 1024 ** 2)

    def test_flatpak_parser_reads_scope_and_size(self) -> None:
        with mock.patch.object(ue, "_run", _fake_run_factory(0, FLATPAK_OUT)):
            packages = ue._list_flatpak()
        self.assertEqual(len(packages), 2)
        firefox = packages[0]
        self.assertEqual(firefox.name, "org.mozilla.firefox")
        self.assertEqual(firefox.scope, "system")
        self.assertEqual(firefox.description, "Firefox")
        self.assertEqual(firefox.size_bytes, int(250.5 * 1024 ** 2))
        self.assertEqual(packages[1].scope, "user")

    def test_flatpak_old_without_size_column(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, timeout=120.0):
            calls.append(cmd)
            if any("size" in part for part in cmd):
                return 1, "", "unknown column"
            return 0, "org.mozilla.firefox\tFirefox\t126.0\tsystem\n", ""

        with mock.patch.object(ue, "_run", fake_run):
            packages = ue._list_flatpak()
        self.assertEqual(len(calls), 2)
        self.assertEqual(packages[0].size_bytes, 0)

    def test_snap_parser_skips_header(self) -> None:
        with mock.patch.object(ue, "_run", _fake_run_factory(0, SNAP_OUT)):
            packages = ue._list_snap()
        self.assertEqual([p.name for p in packages], ["firefox", "core22"])
        self.assertEqual(packages[0].version, "126.0")
        self.assertIn("mozilla", packages[0].description)

    def test_parse_size_formatting(self) -> None:
        self.assertEqual(ue._parse_size("1.5 GiB"), int(1.5 * 1024 ** 3))
        self.assertEqual(ue._parse_size("250.5 MiB"), int(250.5 * 1024 ** 2))
        self.assertEqual(ue._parse_size("512"), 512)
        self.assertEqual(ue._parse_size(""), 0)
        self.assertEqual(ue._parse_size("nonsense"), 0)


class BackendDetectionTests(unittest.TestCase):
    def test_available_backends_lists_only_installed_tools(self) -> None:
        def fake_which(name):
            return "/usr/bin/" + name if name in ("dpkg", "dpkg-query", "flatpak") else None

        with mock.patch.object(ue.shutil, "which", fake_which):
            self.assertEqual(ue.available_backends(), ["dpkg", "flatpak"])

    def test_collect_packages_with_no_backends_adds_note(self) -> None:
        with mock.patch.object(ue, "available_backends", return_value=[]):
            snapshot = ue.collect_packages()
        self.assertEqual(snapshot.packages, [])
        self.assertTrue(snapshot.notes)


class CollectTests(unittest.TestCase):
    def test_collect_packages_sorts_and_merges(self) -> None:
        def fake_run(cmd, timeout=120.0):
            if cmd[0] == "dpkg-query":
                return 0, DPKG_OUT, ""
            return 0, FLATPAK_OUT, ""

        with mock.patch.object(ue, "_run", fake_run):
            snapshot = ue.collect_packages(["dpkg", "flatpak"])
        names = [p.name for p in snapshot.packages]
        self.assertEqual(
            names, ["bash", "com.example.app", "org.mozilla.firefox", "zlib1g"]
        )
        self.assertEqual(snapshot.notes, [])

    def test_collect_packages_stage_callback(self) -> None:
        stages: list[str] = []
        with mock.patch.object(ue, "_run", _fake_run_factory(0, DPKG_OUT)):
            ue.collect_packages(["dpkg"], stage=stages.append)
        self.assertTrue(stages)
        self.assertIn("APT", stages[0])

    def test_failing_backend_adds_note_not_exception(self) -> None:
        def boom():
            raise RuntimeError("kaboom")

        with mock.patch.dict(ue._LISTERS, {"dpkg": boom}):
            snapshot = ue.collect_packages(["dpkg"])
        self.assertEqual(snapshot.packages, [])
        self.assertTrue(any("kaboom" in note for note in snapshot.notes))


class RemoveCommandTests(unittest.TestCase):
    def _pkg(self, backend: str, scope: str = "") -> ue.Package:
        return ue.Package(name="foo", version="1.0", backend=backend, scope=scope)

    def test_dpkg_prefers_apt_get(self) -> None:
        with mock.patch.object(ue.shutil, "which", lambda n: "/usr/bin/apt-get"):
            cmd = ue.build_remove_command(self._pkg("dpkg"))
        self.assertEqual(cmd, ["apt-get", "remove", "-y", "foo"])

    def test_dpkg_purge(self) -> None:
        with mock.patch.object(ue.shutil, "which", lambda n: "/usr/bin/apt-get"):
            cmd = ue.build_remove_command(self._pkg("dpkg"), purge=True)
        self.assertEqual(cmd, ["apt-get", "purge", "-y", "foo"])

    def test_dpkg_falls_back_to_dpkg_itself(self) -> None:
        with mock.patch.object(ue.shutil, "which", lambda n: None):
            cmd = ue.build_remove_command(self._pkg("dpkg"))
        self.assertEqual(cmd, ["dpkg", "--remove", "foo"])

    def test_rpm_prefers_dnf(self) -> None:
        with mock.patch.object(ue.shutil, "which", lambda n: "/usr/bin/dnf"):
            cmd = ue.build_remove_command(self._pkg("rpm"))
        self.assertEqual(cmd, ["dnf", "remove", "-y", "foo"])

    def test_rpm_falls_back_to_rpm(self) -> None:
        with mock.patch.object(ue.shutil, "which", lambda n: None):
            cmd = ue.build_remove_command(self._pkg("rpm"))
        self.assertEqual(cmd, ["rpm", "-e", "foo"])

    def test_pacman_command(self) -> None:
        cmd = ue.build_remove_command(self._pkg("pacman"))
        self.assertEqual(cmd, ["pacman", "-Rns", "--noconfirm", "foo"])

    def test_flatpak_user_scope_has_no_admin(self) -> None:
        package = self._pkg("flatpak", "user")
        self.assertFalse(ue.needs_admin(package))
        self.assertEqual(
            ue.build_remove_command(package),
            ["flatpak", "uninstall", "-y", "--user", "foo"],
        )

    def test_flatpak_system_scope_needs_admin(self) -> None:
        package = self._pkg("flatpak", "system")
        self.assertTrue(ue.needs_admin(package))
        self.assertEqual(
            ue.build_remove_command(package),
            ["flatpak", "uninstall", "-y", "--system", "foo"],
        )

    def test_snap_needs_admin(self) -> None:
        self.assertTrue(ue.needs_admin(self._pkg("snap")))
        self.assertEqual(ue.build_remove_command(self._pkg("snap")), ["snap", "remove", "foo"])

    def test_unknown_backend_raises(self) -> None:
        with self.assertRaises(ValueError):
            ue.build_remove_command(self._pkg("nope"))


class RemoveRunTests(unittest.TestCase):
    def _pkg(self) -> ue.Package:
        return ue.Package(name="foo", version="1.0", backend="flatpak", scope="user")

    def test_remove_user_flatpak_runs_directly(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, timeout=120.0):
            calls.append(cmd)
            return 0, "", ""

        with mock.patch.object(ue, "_run", fake_run):
            ok, msg = ue.remove_package(self._pkg())
        self.assertTrue(ok)
        self.assertIn("Removed foo", msg)
        self.assertEqual(calls[0][0], "flatpak")

    def test_remove_admin_with_pkexec_and_display(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, timeout=120.0):
            calls.append(cmd)
            return 0, "", ""

        package = ue.Package(name="foo", version="1.0", backend="dpkg")
        with mock.patch.object(ue, "_run", fake_run), \
                mock.patch.object(ue.shutil, "which", lambda n: "/usr/bin/" + n), \
                mock.patch.dict(ue.os.environ, {"DISPLAY": ":0", "WAYLAND_DISPLAY": ""}):
            ok, _msg = ue.remove_package(package)
        self.assertTrue(ok)
        self.assertEqual(calls[0][0], "pkexec")
        self.assertIn("apt-get", calls[0])

    def test_remove_admin_without_pkexec_returns_command(self) -> None:
        package = ue.Package(name="foo", version="1.0", backend="snap")
        with mock.patch.object(ue, "_run") as run_mock, \
                mock.patch.object(ue.shutil, "which", lambda n: None), \
                mock.patch.dict(ue.os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            ok, msg = ue.remove_package(package)
        self.assertFalse(ok)
        self.assertIn("sudo snap remove foo", msg)
        run_mock.assert_not_called()

    def test_remove_failure_reports_exit_code(self) -> None:
        with mock.patch.object(ue, "_run", _fake_run_factory(100, "", "E: unable to locate package")):
            ok, msg = ue.remove_package(self._pkg())
        self.assertFalse(ok)
        self.assertIn("unable to locate", msg)

    def test_remove_cancelled_auth(self) -> None:
        with mock.patch.object(ue, "_run", _fake_run_factory(126, "", "")):
            ok, msg = ue.remove_package(self._pkg())
        self.assertFalse(ok)
        self.assertIn("cancelled", msg.lower())

    def test_describe_remove_has_sudo_for_system(self) -> None:
        package = ue.Package(name="foo", version="1.0", backend="snap")
        self.assertTrue(ue.describe_remove(package).startswith("sudo snap remove"))


if __name__ == "__main__":
    unittest.main()
