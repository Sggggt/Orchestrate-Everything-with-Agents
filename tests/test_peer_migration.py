"""Upgrade a stopped v8 state without making any of its projects discoverable."""

from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from oea import ProjectSpec, RuntimeFault
from oea.migration.shared_files import schema as previous_schema
from oea.migration.peers import REVISION_20_START, SCHEMA_19, schema
from oea.migration.upgrade import upgrade_state
from oea.runtime.host import Host


class PeerStateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="oea-project-visibility-")))
        self.old = self.root / "old"
        self.old.mkdir()
        script, checksum = previous_schema()
        with closing(sqlite3.connect(self.old / "oea.sqlite")) as db, db:
            db.executescript(script)
            db.executemany("INSERT INTO metadata VALUES(?,?)",
                           [("protocol_version", "8.0"), ("schema_revision", "17"), ("schema_sha256", checksum)])
            db.execute("INSERT INTO projects(id,name,archived,created_at) VALUES('p','Project',0,1),('q','Archived',1,1)")
            db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('s','p','Group',2)")
            db.execute("INSERT INTO boards(id,project_id,session_id,scope,name,created_at) VALUES('b','p','s','session','Chat',3)")
            db.execute("""INSERT INTO messages(id,project_id,session_id,board_id,source_json,body,idempotency_key,input_hash,
                       created_at) VALUES('m','p','s','b','{}','Prior body','intent','hash',4)""")
            db.execute("INSERT INTO participant_deliveries VALUES('m','previous','external','Previous',5,6)")

    async def test_existing_projects_and_delivery_facts_are_kept_private(self):
        original = (self.old / "oea.sqlite").read_bytes()
        target = self.root / "new"
        self.assertTrue(upgrade_state(self.old)["changed"])
        upgrade_state(self.old, target=target, apply=True)
        self.assertEqual((self.old / "oea.sqlite").read_bytes(), original)
        self.assertFalse(upgrade_state(target)["changed"])
        with closing(sqlite3.connect(target / "oea.sqlite")) as db, closing(sqlite3.connect(":memory:")) as reference:
            reference.executescript(schema()[0])
            for table in ("runs", "workflow_runs", "participant_deliveries", "hosted_agent_bindings", "remote_agent_rooms"):
                info = f"PRAGMA table_info({table})"
                self.assertEqual(db.execute(info).fetchall(), reference.execute(info).fetchall())
            self.assertEqual(db.execute("SELECT visibility,approval_required FROM projects").fetchall(),
                             [("private", 1), ("private", 1)])
            self.assertEqual(db.execute("SELECT delivered_at,read_at,status FROM participant_deliveries").fetchone(),
                             (5, 6, None))
            db.execute("""INSERT INTO participant_deliveries(message_id,member_id,kind,name,delivered_at,status)
                       VALUES('m','next','remote_provider','Example',7,'queued_offline')""")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        async with Host(target) as host:
            value = await host.registry.call("projects.create", ProjectSpec(name="New").model_dump())
            self.assertEqual((value["visibility"], value["share_scope"], value["approval_required"]),
                             ("private", "all_peers", True))
            with self.assertRaises(RuntimeFault):
                await host.registry.call("projects.create", {"name": "New", "approval_required": False})
            with self.assertRaises(RuntimeFault):
                await host.registry.call("projects.update", {"project_id": "p", "name": "Project", "visibility": "shared"})
            with self.assertRaises(RuntimeFault):
                await host.projects.create("Project", project_id="p", visibility="shared")
            self.assertEqual((await host.projects.get("p"))["visibility"], "private")

    async def test_upgrade_keeps_sharing_history_and_does_not_infer_privileged_modes(self):
        source = self.root / "previous"
        source.mkdir()
        with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
            db.executescript(schema()[0].partition(REVISION_20_START)[0])
            db.executemany("INSERT INTO metadata VALUES(?,?)",
                           [("protocol_version", "9.0"), ("schema_revision", "19"), ("schema_sha256", SCHEMA_19)])
            db.execute("INSERT INTO projects(id,name,created_at,visibility) VALUES('p','Team',1,'shared')")
            db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('s','p','Session',2)")
            db.execute("""INSERT INTO provider_conversations(session_id,provider,folder,thread_id,managed,updated_at)
                          VALUES('s','example','','thread',1,3)""")
            db.execute("INSERT INTO provider_messages(conversation_id,item_json) VALUES(1,'{}')")
        target = self.root / "current"
        self.assertEqual(upgrade_state(source)["source_schema_revision"], "19")
        upgrade_state(source, target=target, apply=True)
        self.assertFalse(upgrade_state(target)["changed"])
        async with Host(target) as host:
            self.assertEqual((await host.projects.get("p"))["visibility"], "shared")
            self.assertEqual((await host.projects.create("Private"))["visibility"], "private")
            record = await host.store.call(lambda db: db.execute("""SELECT launch_mode,controls_json,item_json
                FROM provider_conversations c JOIN provider_messages m ON c.id=m.conversation_id""").fetchone())
            self.assertEqual(record, {"launch_mode": None, "controls_json": "{}", "item_json": "{}"})

    def test_failed_credential_copy_restores_the_vault_and_rolls_back_schema(self):
        old = self.old / "mobile-pair.enc"
        old.write_bytes(b"temporary")
        vault = self.old / "peer-keys.enc"
        vault.write_bytes(b"original")
        def fail(root, db):
            (root / "peer-keys.enc").write_bytes(b"changed")
            raise RuntimeError("storage failure")
        with patch("oea.peer.store.migrate_mobile", fail), self.assertRaisesRegex(RuntimeError, "storage failure"):
            upgrade_state(self.old, in_place=True, backup_dir=self.root / "backup", apply=True)
        self.assertEqual(old.read_bytes(), b"temporary")
        self.assertEqual(vault.read_bytes(), b"original")
        with closing(sqlite3.connect(self.old / "oea.sqlite")) as db:
            self.assertEqual(dict(db.execute("SELECT key,value FROM metadata"))["schema_revision"], "17")
            self.assertNotIn("visibility", [column[1] for column in db.execute("PRAGMA table_info(projects)")])
