"""Tests for the Startup & Services engine.

Run from the repo root:  python3 -m unittest test_startup -v

The tests never touch the real desktop configuration: XDG directories are
pointed at a temporary folder and systemd calls are stubbed.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from serenesoft import startup_engine as se


DESKTOP = """[Desktop Entry]
Type=Application
Name={name}
Exec={exec_line}
Comment={comment}
"""


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class _TempXDGMixin:
    """Point XDG_CONFIG_HOME / XDG_CONFIG_DIRS at a temporary tree."""

    def _setup_xdg(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.config_home = os.path.join(self.root, "config")
        self.config_dirs = os.path.join(self.root, "etc_xdg")
        os.makedirs(self.config_home, exist_ok=True)
        os.makedirs(self.config_dirs, exist_ok=True)
        self._pad = (
            mock.patch.dict(
                os.environ,
                {
                    "XDG_CONFIG_HOME": self.config_home,
                    "XDG_CONFIG_DIRS": self.config_dirs,
                },
            )
        )
        self._pad.start()
        self.addCleanup(self._pad.stop)
        self.addCleanup(self._tmp.cleanup)

    # helpers -----------------------------------------------------------------

    def user_dir(self) -> str:
        return se.user_autostart_dir()

    def system_dir(self) -> str:
        return se.system_autostart_dirs()[0]


class DesktopEntryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "test.desktop")
        _write(self.path, DESKTOP.format(name="Test App", exec_line="/usr/bin/test", comment="hi"))

    def test_read_desktop_values(self) -> None:
        values = se._read_desktop(self.path)
        self.assertEqual(values["Name"], "Test App")
        self.assertEqual(values["Exec"], "/usr/bin/test")

    def test_set_desktop_key_adds_key_to_group(self) -> None:
        se._set_desktop_key(self.path, "Hidden", "true")
        values = se._read_desktop(self.path)
        self.assertEqual(values["Hidden"], "true")
        # other keys untouched
        self.assertEqual(values["Name"], "Test App")

    def test_set_desktop_key_replaces_existing(self) -> None:
        se._set_desktop_key(self.path, "Hidden", "true")
        se._set_desktop_key(self.path, "Hidden", "false")
        values = se._read_desktop(self.path)
        self.assertEqual(values["Hidden"], "false")
        with open(self.path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(text.count("Hidden="), 1)

    def test_set_desktop_key_does_not_leak_into_other_group(self) -> None:
        _write(
            self.path,
            "[Desktop Entry]\nName=X\nExec=y\n\n[Desktop Action new]\nName=New\nExec=z\n",
        )
        se._set_desktop_key(self.path, "Hidden", "true")
        text = _read(self.path)
        before_action = text.split("[Desktop Action new]")[0]
        self.assertIn("Hidden=true", before_action)

    def test_set_desktop_key_creates_group_when_missing(self) -> None:
        _write(self.path, "Name=No Group\n")
        se._set_desktop_key(self.path, "Hidden", "true")
        text = _read(self.path)
        self.assertIn("[Desktop Entry]", text)
        self.assertIn("Hidden=true", text)


class AutostartTests(_TempXDGMixin, unittest.TestCase):
    def setUp(self) -> None:
        self._setup_xdg()

    def test_list_empty(self) -> None:
        self.assertEqual(se.list_autostart(), [])

    def test_user_entry_listed_and_enabled(self) -> None:
        _write(
            os.path.join(self.user_dir(), "foo.desktop"),
            DESKTOP.format(name="Foo", exec_line="foo --run", comment=""),
        )
        entries = se.list_autostart()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry.desktop_id, "foo.desktop")
        self.assertEqual(entry.name, "Foo")
        self.assertEqual(entry.scope, "user")
        self.assertTrue(entry.enabled)

    def test_user_entry_with_hidden_true_is_disabled(self) -> None:
        _write(
            os.path.join(self.user_dir(), "foo.desktop"),
            "[Desktop Entry]\nName=Foo\nExec=foo\nHidden=true\n",
        )
        entries = se.list_autostart()
        self.assertFalse(entries[0].enabled)

    def test_system_entry_listed_when_no_user_copy(self) -> None:
        _write(
            os.path.join(self.system_dir(), "sys.desktop"),
            DESKTOP.format(name="SysApp", exec_line="sysapp", comment=""),
        )
        entries = se.list_autostart()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].scope, "system")
        self.assertTrue(entries[0].enabled)
        self.assertTrue(entries[0].has_system_file)

    def test_user_copy_overrides_system_entry(self) -> None:
        _write(
            os.path.join(self.system_dir(), "dual.desktop"),
            "[Desktop Entry]\nName=System Name\nExec=sysapp\n",
        )
        _write(
            os.path.join(self.user_dir(), "dual.desktop"),
            "[Desktop Entry]\nName=User Name\nExec=userapp\nHidden=true\n",
        )
        entries = se.list_autostart()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry.scope, "user")
        self.assertEqual(entry.name, "User Name")
        self.assertFalse(entry.enabled)
        self.assertTrue(entry.has_system_file)
        self.assertTrue(entry.has_user_file)

    def test_disable_user_entry_sets_hidden(self) -> None:
        _write(
            os.path.join(self.user_dir(), "foo.desktop"),
            DESKTOP.format(name="Foo", exec_line="foo", comment=""),
        )
        entry = se.list_autostart()[0]
        ok, _msg = se.set_autostart_enabled(entry, False)
        self.assertTrue(ok)
        self.assertEqual(se._read_desktop(entry.user_path)["Hidden"], "true")
        # still listed, now disabled
        entries = se.list_autostart()
        self.assertEqual(len(entries), 1)
        self.assertFalse(entries[0].enabled)

    def test_enable_user_entry_clears_hidden(self) -> None:
        _write(
            os.path.join(self.user_dir(), "foo.desktop"),
            "[Desktop Entry]\nName=Foo\nExec=foo\nHidden=true\n",
        )
        entry = se.list_autostart()[0]
        ok, _msg = se.set_autostart_enabled(entry, True)
        self.assertTrue(ok)
        self.assertEqual(se._read_desktop(entry.user_path)["Hidden"], "false")
        self.assertTrue(se.list_autostart()[0].enabled)

    def test_disable_system_entry_creates_user_copy_and_keeps_system_file(self) -> None:
        system_file = os.path.join(self.system_dir(), "sys.desktop")
        _write(system_file, DESKTOP.format(name="SysApp", exec_line="sysapp", comment=""))
        before = _read(system_file)

        entry = se.list_autostart()[0]
        ok, _msg = se.set_autostart_enabled(entry, False)
        self.assertTrue(ok)

        # system file untouched
        self.assertEqual(_read(system_file), before)
        # user override written
        user_file = os.path.join(self.user_dir(), "sys.desktop")
        self.assertTrue(os.path.isfile(user_file))
        self.assertEqual(se._read_desktop(user_file)["Hidden"], "true")

        entries = se.list_autostart()
        self.assertEqual(entries[0].scope, "user")
        self.assertFalse(entries[0].enabled)

    def test_reset_removes_user_override(self) -> None:
        _write(
            os.path.join(self.system_dir(), "sys.desktop"),
            DESKTOP.format(name="SysApp", exec_line="sysapp", comment=""),
        )
        entry = se.list_autostart()[0]
        se.set_autostart_enabled(entry, False)

        entries = se.list_autostart()
        ok, _msg = se.reset_autostart_entry(entries[0])
        self.assertTrue(ok)
        self.assertFalse(os.path.isfile(os.path.join(self.user_dir(), "sys.desktop")))
        # back to the system entry
        entries = se.list_autostart()
        self.assertEqual(entries[0].scope, "system")
        self.assertTrue(entries[0].enabled)

    def test_reset_without_system_file_fails(self) -> None:
        _write(
            os.path.join(self.user_dir(), "foo.desktop"),
            DESKTOP.format(name="Foo", exec_line="foo", comment=""),
        )
        entry = se.list_autostart()[0]
        ok, _msg = se.reset_autostart_entry(entry)
        self.assertFalse(ok)

    def test_x_gnome_autostart_enabled_false_disables(self) -> None:
        _write(
            os.path.join(self.user_dir(), "gnome.desktop"),
            "[Desktop Entry]\nName=G\nExec=g\nX-GNOME-Autostart-enabled=false\n",
        )
        self.assertFalse(se.list_autostart()[0].enabled)

    def test_enable_also_clears_gnome_flag(self) -> None:
        _write(
            os.path.join(self.user_dir(), "gnome.desktop"),
            "[Desktop Entry]\nName=G\nExec=g\nX-GNOME-Autostart-enabled=false\n",
        )
        entry = se.list_autostart()[0]
        se.set_autostart_enabled(entry, True)
        values = se._read_desktop(entry.user_path)
        self.assertEqual(values["X-GNOME-Autostart-enabled"], "true")

    def test_non_desktop_files_ignored(self) -> None:
        _write(os.path.join(self.user_dir(), "notes.txt"), "hello")
        self.assertEqual(se.list_autostart(), [])


class ServiceTests(unittest.TestCase):
    """Service listing/parsing is tested without systemd — the runner is stubbed."""

    _UNIT_FILES = (
        "ssh-agent.service                     enabled  enabled\n"
        "gpg-agent.service                     disabled enabled\n"
        "dbus.socket                           static   enabled\n"
    )
    _UNITS = (
        "ssh-agent.service  loaded active running SSH agent\n"
        "gpg-agent.service  loaded inactive dead    GnuPG agent\n"
    )

    def _fake_run(self, cmd, timeout=15.0):
        if "list-unit-files" in cmd:
            return 0, self._UNIT_FILES, ""
        if "list-units" in cmd:
            return 0, self._UNITS, ""
        return 0, "", ""

    def test_list_services_parses_units(self) -> None:
        with mock.patch.object(se, "systemctl_available", return_value=True), \
                mock.patch.object(se, "_run", side_effect=self._fake_run):
            units = se.list_services("user")

        self.assertEqual([u.unit for u in units], ["ssh-agent.service", "gpg-agent.service"])
        ssh = units[0]
        self.assertEqual(ssh.state, "enabled")
        self.assertEqual(ssh.active, "active")
        self.assertTrue(ssh.is_enabled)
        self.assertTrue(ssh.is_active)
        self.assertEqual(ssh.description, "SSH agent")

        gpg = units[1]
        self.assertEqual(gpg.state, "disabled")
        self.assertEqual(gpg.active, "inactive")
        self.assertFalse(gpg.is_enabled)
        self.assertFalse(gpg.is_active)

    def test_list_services_without_systemctl_is_empty(self) -> None:
        with mock.patch.object(se, "systemctl_available", return_value=False):
            self.assertEqual(se.list_services("user"), [])

    def test_list_services_failed_command_is_empty(self) -> None:
        with mock.patch.object(se, "systemctl_available", return_value=True), \
                mock.patch.object(se, "_run", return_value=(1, "", "Failed to connect")):
            self.assertEqual(se.list_services("user"), [])

    def test_set_service_enabled_user_scope_calls_systemctl(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, timeout=15.0):
            calls.append(cmd)
            return 0, "", ""

        with mock.patch.object(se, "systemctl_available", return_value=True), \
                mock.patch.object(se, "_run", side_effect=fake_run):
            ok, _msg = se.set_service_enabled("foo.service", "user", True)

        self.assertTrue(ok)
        self.assertIn("enable", calls[0])
        self.assertIn("--user", calls[0])
        self.assertIn("foo.service", calls[0])

    def test_set_service_enabled_system_scope_refuses_with_command(self) -> None:
        with mock.patch.object(se, "systemctl_available", return_value=True):
            ok, msg = se.set_service_enabled("foo.service", "system", True)
        self.assertFalse(ok)
        self.assertIn("sudo systemctl", msg)
        self.assertIn("enable", msg)

    def test_set_service_active_runs_start(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, timeout=15.0):
            calls.append(cmd)
            return 0, "", ""

        with mock.patch.object(se, "systemctl_available", return_value=True), \
                mock.patch.object(se, "_run", side_effect=fake_run):
            ok, _msg = se.set_service_active("foo.service", "user", True)

        self.assertTrue(ok)
        self.assertIn("start", calls[0])

    def test_static_units_cannot_change(self) -> None:
        unit = se.ServiceUnit(unit="x.service", scope="user", state="static", active="inactive")
        self.assertFalse(unit.can_change)
        unit2 = se.ServiceUnit(unit="y.service", scope="user", state="enabled", active="active")
        self.assertTrue(unit2.can_change)
        unit3 = se.ServiceUnit(unit="z.service", scope="system", state="enabled", active="active")
        self.assertFalse(unit3.can_change)

    def test_suggest_command(self) -> None:
        self.assertEqual(
            se.suggest_command("x.service", "user", "enable"),
            "systemctl --user enable x.service",
        )
        self.assertEqual(
            se.suggest_command("x.service", "system", "disable"),
            "sudo systemctl disable x.service",
        )


class SnapshotTests(_TempXDGMixin, unittest.TestCase):
    def setUp(self) -> None:
        self._setup_xdg()

    def test_snapshot_without_systemctl(self) -> None:
        _write(
            os.path.join(self.user_dir(), "foo.desktop"),
            DESKTOP.format(name="Foo", exec_line="foo", comment=""),
        )
        with mock.patch.object(se, "systemctl_available", return_value=False):
            snap = se.collect_snapshot()
        self.assertEqual(len(snap.autostart), 1)
        self.assertEqual(snap.user_services, [])
        self.assertTrue(snap.notes)

    def test_snapshot_stage_callback(self) -> None:
        stages: list[str] = []
        with mock.patch.object(se, "systemctl_available", return_value=False):
            se.collect_snapshot(stage=stages.append)
        self.assertTrue(stages)


if __name__ == "__main__":
    unittest.main()
