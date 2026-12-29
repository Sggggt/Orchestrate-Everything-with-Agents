"""Setup owns a private runtime and cannot overwrite a live Host or unrelated files."""

import importlib.util
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from oea.security.lock import WorkspaceLock


def setup_module(name):
    source = Path(__file__).parents[1] / "scripts/setup" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


setup = setup_module("install")
desktop = setup_module("desktop")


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
            archive.writestr("schema.txt", "20")
        self.args = [str(self.bundle), str(self.home), "1.0.0", "", "decline"]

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
            desktop.linux(home, folder)
            desktop.linux(home, folder)
        entry = folder / "OEA (2).desktop"
        self.assertTrue(os.access(entry, os.X_OK))
        self.assertIn("100%%", entry.read_text(encoding="utf-8"))
        self.assertEqual((folder / "OEA.desktop").read_bytes(), b"unrelated")
        self.assertEqual(len(list(folder.iterdir())), 2)
