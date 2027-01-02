"""Setup owns a private runtime and cannot overwrite a live Host or unrelated files."""

import importlib.util
from contextlib import ExitStack
import io
import json
import sqlite3
import sys
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from oea.security.lock import WorkspaceLock
from oea.plugins.providers import catalog, compatibility


def setup_module(name):
    source = Path(__file__).parents[1] / "scripts/setup" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


maintenance = setup_module("maintenance")
with patch.dict(sys.modules, {"maintenance": maintenance}):
    setup = setup_module("install")
    uninstall = setup_module("uninstall")
desktop = setup_module("desktop")


class CustomInstallationTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.base / "自定义 OEA"
        self.location = self.base / ".oea/install-location"
        self.enterContext(patch.dict(os.environ, {"OEA_HOME": ""}))
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        for module in (maintenance, uninstall):
            self.enterContext(patch.object(module, "POINTER", self.location))
            self.enterContext(patch.object(module, "register_windows"))

        def stage_shortcuts(args, check):
            (args[-1] / "entries.json").write_bytes(b"[]")
        self.enterContext(patch.object(maintenance.subprocess, "run", side_effect=stage_shortcuts))

    def register(self, home, *, rollback=False):
        command = home / "runtime" / setup.PROGRAMS / setup.COMMAND
        command.parent.mkdir(parents=True)
        command.touch()
        (home / "bin").mkdir()
        for name in maintenance.PROGRAMS:
            (home / "bin" / name).write_bytes(name.encode())
        with ExitStack() as undo:
            maintenance.integrate(home, "1.0.0", "", self.base, sys.executable, {}, undo)
            if not rollback:
                undo.pop_all()

    def test_uninstall_before_first_launch_allows_another_custom_install(self):
        self.register(self.home)
        self.assertEqual(self.location.read_text(encoding="utf-8"), str(self.home))
        self.assertFalse((self.home / "data").exists())
        uninstall.uninstall(self.home, False)
        self.assertFalse(self.location.exists())
        other = self.base / "New installation"
        self.register(other)
        self.assertEqual(self.location.read_text(encoding="utf-8"), str(other))

    def test_host_lock_alone_only_blocks_uninstall_while_held(self):
        self.register(self.home)
        data = self.home / "data"
        data.mkdir()
        lock = WorkspaceLock(data)
        lock.acquire()
        try:
            with self.assertRaisesRegex(RuntimeError, "Close OEA"):
                uninstall.uninstall(self.home, False)
            self.assertEqual(self.location.read_text(encoding="utf-8"), str(self.home))
        finally:
            lock.release()
        uninstall.uninstall(self.home, False)
        self.assertFalse(self.location.exists())

    def test_keep_data_preserves_the_location_until_confirmed_removal(self):
        self.register(self.home)
        database = self.home / "data/oea.sqlite"
        database.parent.mkdir()
        database.write_bytes(b"retained")
        uninstall.uninstall(self.home, False)
        self.assertEqual(self.location.read_text(encoding="utf-8"), str(self.home))
        self.assertEqual(database.read_bytes(), b"retained")
        self.register(self.home)
        uninstall.uninstall(self.home, True)
        self.assertFalse(self.location.exists())
        self.assertFalse(database.exists())

    def test_legacy_location_can_be_replaced_or_removed_transactionally(self):
        self.location.parent.mkdir()
        self.location.write_text(str(self.home), encoding="utf-8")
        self.register(self.base / "Retry", rollback=True)
        self.assertEqual(self.location.read_text(encoding="utf-8"), str(self.home))
        self.register(self.base / "Replacement")
        self.assertEqual(self.location.read_text(encoding="utf-8"), str(self.base / "Replacement"))
        self.location.write_text(str(self.home), encoding="utf-8")
        self.home.mkdir()
        unrelated = self.home / "keep.txt"
        unrelated.write_bytes(b"original")
        self.register(self.location.parent)
        self.assertFalse(self.location.exists())
        self.assertEqual(unrelated.read_bytes(), b"original")

    def test_another_installation_cannot_lose_its_registration(self):
        self.register(self.home)
        other = self.base / "Other"
        with self.assertRaisesRegex(ValueError, "already registered"):
            self.register(other)
        self.location.write_text(str(other), encoding="utf-8")
        uninstall.uninstall(self.home, False)
        self.assertEqual(self.location.read_text(encoding="utf-8"), str(other))


class DesktopSetupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.home = self.base / "personal setup"
        self.data = self.home / "data"
        self.data.mkdir(parents=True)
        self.previous = self.home / "runtime" / setup.PROGRAMS / setup.COMMAND
        self.previous.parent.mkdir(parents=True)
        self.previous.write_bytes(b"previous")
        self.bundle = self.base / "package.pyz"
        with zipfile.ZipFile(self.bundle, "w") as archive:
            archive.writestr("schema.txt", "21")
        self.args = [str(self.bundle), str(self.home), "1.0.0", "", "decline"]

    def test_remote_session_check_precedes_replacement_and_is_separate_from_data_upgrade(self):
        bundled = {key.removeprefix("provider-"): value for key, value in catalog.BUNDLED.items()}
        before = dict(bundled["antigravity"], version="5.2.3")
        with zipfile.ZipFile(self.bundle, "a") as archive:
            archive.writestr("compatibility.json", json.dumps([bundled, {}]))
        db = sqlite3.connect(self.data / "oea.sqlite")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE metadata(key,value);
            INSERT INTO metadata VALUES ('schema_revision','21'),('protocol_version','9.0');
            CREATE TABLE hosted_provider_projections(provider,local_project_id,state,workspace_json);
            CREATE TABLE plugins(id,official,version,revision,enabled,removed,manifest_json);
            CREATE TABLE plugin_versions(plugin_id,revision,manifest_json);
        """)
        db.execute("INSERT INTO plugins VALUES ('provider-antigravity',1,'5.2.3',4,1,0,?)", (json.dumps(before),))
        db.executemany("INSERT INTO hosted_provider_projections VALUES ('antigravity',?,?,?)", [
            (project, state, json.dumps(dict(build=build, revision=revision))) for project, state, build, revision in (
                (None, "active", "1.5.31", 4), (None, "signed_out", "1.6.7", 4),
                (None, "deleting", "other", 4), ("local", "active", "other", 4))])
        db.commit()
        with patch.object(setup, "ROOT", self.base), patch.dict(sys.modules, {"compatibility": compatibility}), \
                patch("sys.argv", self.args), patch("sys.stdout", new_callable=io.StringIO) as output:
            with zipfile.ZipFile(self.bundle) as archive:
                archive.extractall(self.base)
            self.assertFalse(setup.confirm_upgrade(self.data))
            self.assertFalse(output.getvalue())
            db.execute("UPDATE hosted_provider_projections SET workspace_json=? WHERE state='signed_out'",
                       (json.dumps(dict(build="another-version", revision=4)),))
            db.commit()
            self.args[4] = "approve"
            with self.assertRaisesRegex(ValueError, "--allow-incompatible-sessions"):
                setup.install(self.home, "5.2.4")
            self.assertEqual(self.previous.read_bytes(), b"previous")
            self.assertFalse((self.home / "backups").exists())
            self.args[4] = "wizard"
            with patch("sys.stdin", io.StringIO("no\n")), self.assertRaisesRegex(ValueError, "cancelled"):
                setup.confirm_upgrade(self.data)
            self.assertIn('OEA_SESSIONS {"antigravity": 1}', output.getvalue())
            with patch("sys.stdin", io.StringIO("yes\n")):
                self.assertFalse(setup.confirm_upgrade(self.data))
            self.args[4:] = ["decline", "--allow-incompatible-sessions"]
            self.assertFalse(setup.confirm_upgrade(self.data))

    def test_running_host_refuses_updates_before_unpacking(self):
        lock = WorkspaceLock(self.data)
        lock.acquire()
        try:
            with self.assertRaisesRegex(RuntimeError, "Close OEA"):
                setup.install(self.home, "1.0.0")
        finally:
            lock.release()
        self.assertEqual(self.previous.read_bytes(), b"previous")

    def test_failed_install_reinstates_the_previous_runtime(self):
        evidence = self.data / "original"
        evidence.write_text("untouched", encoding="utf-8")
        with patch.object(setup, "ROOT", self.base), patch("sys.argv", self.args), \
             patch.object(setup, "prepare", side_effect=RuntimeError("failed")):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                setup.install(self.home, "1.0.0")
        self.assertEqual(self.previous.read_bytes(), b"previous")
        self.assertEqual(evidence.read_text(encoding="utf-8"), "untouched")

    def test_unrecognized_runtime_is_left_alone(self):
        self.previous.unlink()
        other = self.previous.parent / "other"
        other.write_bytes(b"user file")
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            setup.install(self.home, "1.0.0")
        self.assertEqual(other.read_bytes(), b"user file")

    def test_source_directory_is_rejected(self):
        (self.base / ".git").mkdir()
        with self.assertRaisesRegex(ValueError, "outside Git"):
            setup.install(self.home, "1.0.0")
        self.assertFalse((self.home / "setup.lock").exists())

    @unittest.skipIf(os.name == "nt", "Linux XDG desktop format")
    def test_xdg_preserves_collisions_and_escapes_field_codes(self):
        folder = self.base / "Desktop"
        folder.mkdir()
        (folder / "OEA.desktop").write_bytes(b"unrelated")
        home = self.base / "Demo 100% $USER"
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.base / "menu")}):
            for _ in range(2):
                with tempfile.TemporaryDirectory(dir=self.base) as stage, ExitStack() as undo:
                    for row in desktop.linux(home, folder, Path(stage)):
                        maintenance.change_file(undo, Path(row["destination"]),
                                                (Path(stage) / row["source"]).read_bytes(), 0o755)
                    undo.pop_all()
        entry = folder / "OEA (2).desktop"
        self.assertTrue(os.access(entry, os.X_OK))
        self.assertIn("100%%", entry.read_text(encoding="utf-8"))
        self.assertEqual((folder / "OEA.desktop").read_bytes(), b"unrelated")
        self.assertEqual(len(list(folder.iterdir())), 2)

    def test_shell_rollback_preserves_existing_and_concurrently_edited_files(self):
        old, new, edited = (self.base / name for name in ("shortcut", "menu", "edited"))
        old.write_bytes(b"previous")
        with ExitStack() as undo:
            for target in (old, new, edited):
                maintenance.change_file(undo, target, b"installed")
            edited.write_bytes(b"user edit")
        self.assertEqual(old.read_bytes(), b"previous")
        self.assertFalse(new.exists())
        self.assertEqual(edited.read_bytes(), b"user edit")

    def test_no_uninstall_of_an_unrecognized_directory(self):
        with self.assertRaisesRegex(ValueError, "installation record"):
            uninstall.uninstall(self.home, True)
        self.assertTrue(self.data.exists())
        self.assertTrue(self.previous.is_file())
