"""Directed-message migration preserves historical notifications and receipts."""

from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest

from oea.migration.settings import PRE_DIRECTED_WORK_SCHEMA
from oea.migration.upgrade import upgrade_state


class MessageUpgradeTests(unittest.TestCase):
    def source(self, path):
        path.mkdir()
        schema = Path(__file__).parents[1].joinpath("src/oea/storage/schema-v4.sql").read_text(encoding="utf-8")
        schema = schema[:schema.index("ALTER TABLE messages ADD COLUMN notify_only")]
        self.assertEqual(hashlib.sha256(schema.encode()).hexdigest(), PRE_DIRECTED_WORK_SCHEMA)
        with closing(sqlite3.connect(path / "oea.sqlite")) as db, db:
            db.executescript(schema)
            db.executemany("INSERT INTO metadata VALUES(?,?)", [("protocol_version", "4.0"),
                ("schema_revision", "7"), ("schema_sha256", PRE_DIRECTED_WORK_SCHEMA)])
            db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Project',1)")
            db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('s','p','Session',1)")
            db.execute("INSERT INTO boards(id,project_id,session_id,name,scope,created_at) VALUES('b','p','s','Board','session',1)")
            db.execute("INSERT INTO messages(id,project_id,session_id,board_id,source_json,body,idempotency_key,input_hash,created_at) VALUES('m','p','s','b','{}','Original text','original','hash',1)")
        return (path / "oea.sqlite").read_bytes()

    def test_in_place_and_copy_keep_old_messages_as_notifications(self):
        for in_place in (True, False):
            with self.subTest(in_place=in_place), tempfile.TemporaryDirectory(prefix="oea-message-upgrade-") as directory:
                root = Path(directory)
                source, target = root / "source", root / "target"
                original = self.source(source)
                dry = upgrade_state(source, in_place=in_place)
                self.assertTrue(dry["changed"])
                self.assertEqual((source / "oea.sqlite").read_bytes(), original)
                kwargs = {"in_place": True, "backup_dir": root / "backup"} if in_place else {"target": target}
                result = upgrade_state(source, apply=True, **kwargs)
                self.assertTrue(result["applied"])
                with closing(sqlite3.connect((source if in_place else target) / "oea.sqlite")) as db:
                    self.assertEqual(db.execute("SELECT body,input_hash,notify_only FROM messages").fetchone(), ("Original text", "hash", 1))
                    self.assertEqual(dict(db.execute("SELECT key,value FROM metadata"))["schema_revision"], "16")
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)
                    self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertFalse(upgrade_state(source if in_place else target, in_place=True)["changed"])
                if in_place:
                    with closing(sqlite3.connect(root / "backup/oea.sqlite")) as db:
                        self.assertNotIn("notify_only", {row[1] for row in db.execute("PRAGMA table_info(messages)")})
                else:
                    self.assertEqual((source / "oea.sqlite").read_bytes(), original)
