"""Offline reader-state upgrades preserve the original execution database."""

from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest

from oea.migration.shared_files import schema
from oea.migration.upgrade import upgrade_state


class ContextMigrationTests(unittest.TestCase):
    def source(self, root):
        source = root / "source"
        source.mkdir()
        text = Path(__file__).parents[1].joinpath("src/oea/migration/schema-v8-r13.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
            db.executescript(text)
            db.executemany("INSERT INTO metadata VALUES(?,?)", [("protocol_version", "8.0"), ("schema_revision", "13"),
                ("schema_sha256", hashlib.sha256(text.encode()).hexdigest())])
            db.execute("INSERT INTO projects(id,name,created_at) VALUES('example','Example',1)")
        return source

    def verify(self, target):
        with closing(sqlite3.connect(target / "oea.sqlite")) as db:
            meta = dict(db.execute("SELECT key,value FROM metadata"))
            self.assertEqual((meta["protocol_version"], meta["schema_revision"], meta["schema_sha256"]), ("8.0", "16", schema()[1]))
            self.assertEqual(db.execute("SELECT id,name,created_at FROM projects").fetchall(), [("example", "Example", 1)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM input_request_reads").fetchone()[0], 0)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertFalse(upgrade_state(target)["changed"])

    def test_inspection_and_copy_do_not_change_source(self):
        with tempfile.TemporaryDirectory(prefix="oea-context-migration-") as temporary:
            root = Path(temporary)
            source = self.source(root)
            original = (source / "oea.sqlite").read_bytes()
            self.assertTrue(upgrade_state(source)["changed"])
            self.assertEqual((source / "oea.sqlite").read_bytes(), original)
            target = root / "target"
            report = upgrade_state(source, target=target, apply=True)
            self.assertEqual(report["schema_revision"], "16")
            self.assertEqual((source / "oea.sqlite").read_bytes(), original)
            self.verify(target)

    def test_explicit_in_place_upgrade_keeps_backup(self):
        with tempfile.TemporaryDirectory(prefix="oea-context-migration-") as temporary:
            root = Path(temporary)
            source = self.source(root)
            original = (source / "oea.sqlite").read_bytes()
            backup = root / "backup"
            report = upgrade_state(source, in_place=True, backup_dir=backup, apply=True)
            self.assertTrue(report["applied"])
            self.assertEqual((backup / "oea.sqlite").read_bytes(), original)
            self.verify(source)
