"""Real SQLite upgrades preserve historical facts and restore execution DDL."""

import asyncio
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from oea import AgentDefinition, WorkflowBuilder, Workspace
from oea.contracts.errors import RuntimeFault
from oea.migration.structure import execution_repairs, repair_execution_tables
from oea.migration.upgrade import upgrade_state
from oea.runtime.host import Host


class StructureMigrationTests(unittest.IsolatedAsyncioTestCase):
    def source(self, root):
        root.mkdir()
        script = Path(__file__).parents[1].joinpath("src/oea/migration/schema-v5.sql").read_text(encoding="utf-8")
        legacy = script.replace("execution_version TEXT NOT NULL DEFAULT '5.0'", "execution_version TEXT NOT NULL DEFAULT '3.0'")
        legacy = legacy.replace("handled_at INTEGER,UNIQUE(workflow_id", "UNIQUE(workflow_id")
        definition = AgentDefinition(id="worker", name="Worker", project_id="p", workspace=Workspace(read_scope="configured", environment_mode="isolated", network="deny")).model_dump_json()
        graph = WorkflowBuilder().node("start", "start").node("end", "end", outputs={}).connect("start", "end").build().model_dump_json()
        with closing(sqlite3.connect(root / "oea.sqlite")) as db, db:
            db.executescript(legacy)
            db.executemany("INSERT INTO metadata VALUES(?,?)", [("protocol_version", "5.0"), ("schema_revision", "9"),
                ("schema_sha256", hashlib.sha256(script.encode()).hexdigest())])
            db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Example',1)")
            db.execute("INSERT INTO agent_definitions VALUES('worker','p',?,1,1)", (definition,))
            db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('s','p','Example',1)")
            db.execute("INSERT INTO instances(id,project_id,session_id,agent_id,name,role,config_json,workspace_json,created_at) VALUES('i','p','s','worker','Example','main',?,'{}',1)", (definition,))
            db.execute("INSERT INTO budgets(id,project_id,root_run_id,policy_json,created_at) VALUES('b','p','r','{}',1)")
            db.execute("INSERT INTO runs(rowid,id,instance_id,root_run_id,budget_id,state,input_json,idempotency_key,input_hash,model_role,created_at,updated_at,config_json,execution_version) VALUES(19,'r','i','r','b','needs_review','{}','old','hash','main',1,2,?,'3.0-pre-architecture')", (definition,))
            db.execute("INSERT INTO actions(id,run_id,operation_key,name,input_hash,input_json,side_effects,state,created_at,updated_at) VALUES('a','r','old','model.complete','hash','{}','external','needs_review',1,2)")
            db.execute("INSERT INTO workflows(id,project_id,name,revision,graph_json,created_at,updated_at) VALUES('w','p','Example',1,?,1,2)", (graph,))
            db.execute("INSERT INTO budgets(id,project_id,root_workflow_run_id,policy_json,created_at) VALUES('bw','p','wr','{}',1)")
            db.execute("INSERT INTO workflow_runs(rowid,id,workflow_id,session_id,budget_id,root_workflow_run_id,revision,graph_json,inputs_json,state,idempotency_key,input_hash,created_at,updated_at,execution_version) VALUES(61,'wr','w','s','bw','wr',1,?,'{}','completed','old-workflow','hash',1,2,'3.0-pre-architecture')", (graph,))
            db.execute("CREATE INDEX retained_index ON runs(updated_at)")
            db.execute("CREATE TRIGGER retained_trigger AFTER UPDATE OF state ON runs BEGIN SELECT 1; END")
        return root

    async def test_stamped_current_schema_repairs_defaults_and_preserves_rows_and_indexes(self):
        with tempfile.TemporaryDirectory(prefix="oea-structure-") as temporary:
            root = Path(temporary)
            source = self.source(root / "source")
            original = (source / "oea.sqlite").read_bytes()
            dry = upgrade_state(source, in_place=True)
            self.assertEqual(dry["execution_tables_repaired"], ["runs", "workflow_runs"])
            self.assertEqual((source / "oea.sqlite").read_bytes(), original)
            applied = upgrade_state(source, in_place=True, apply=True, backup_dir=root / "backup")
            self.assertTrue(applied["applied"])
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, closing(sqlite3.connect(root / "backup/oea.sqlite")) as old:
                self.assertEqual(execution_repairs(db), [])
                for table in ("actions", "budgets"):
                    self.assertEqual(db.execute(f"SELECT rowid,* FROM {table}").fetchall(), old.execute(f"SELECT rowid,* FROM {table}").fetchall())
                run_columns = ",".join('"' + row[1] + '"' for row in old.execute("PRAGMA table_info(runs)"))
                self.assertEqual(db.execute(f"SELECT rowid,{run_columns} FROM runs").fetchall(), old.execute(f"SELECT rowid,{run_columns} FROM runs").fetchall())
                self.assertEqual(dict(db.execute("SELECT key,value FROM metadata"))["protocol_version"], "8.0")
                prior_columns = ",".join('"' + row[1] + '"' for row in old.execute("PRAGMA table_info(workflow_runs)"))
                self.assertEqual(db.execute(f"SELECT rowid,{prior_columns} FROM workflow_runs").fetchall(), old.execute(f"SELECT rowid,{prior_columns} FROM workflow_runs").fetchall())
                self.assertIsNone(db.execute("SELECT handled_at FROM workflow_runs").fetchone()[0])
                self.assertEqual(db.execute("SELECT name,sql FROM sqlite_master WHERE name LIKE 'retained_%' ORDER BY name").fetchall(), old.execute("SELECT name,sql FROM sqlite_master WHERE name LIKE 'retained_%' ORDER BY name").fetchall())
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                for table in ("runs", "workflow_runs"):
                    self.assertEqual(next(row[4] for row in db.execute(f"PRAGMA table_info({table})") if row[1] == "execution_version"), "'8.0'")
                self.assertIn("handled_at", {row[1] for row in db.execute("PRAGMA table_info(workflow_runs)")})
            self.assertFalse(upgrade_state(source, in_place=True, apply=True, backup_dir=root / "backup")["changed"])

    async def test_failed_repair_rolls_back_ddl_and_keeps_verified_backup(self):
        with tempfile.TemporaryDirectory(prefix="oea-structure-") as temporary:
            root = Path(temporary)
            source = self.source(root / "source")
            def fail(db, **options):
                repair_execution_tables(db, **options)
                raise RuntimeError("Synthetic failure after DDL")
            with patch("oea.migration.workflows.rebuild", side_effect=RuntimeError("Synthetic failure after DDL")):
                with self.assertRaises(RuntimeError):
                    upgrade_state(source, in_place=True, apply=True, backup_dir=root / "backup")
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, closing(sqlite3.connect(root / "backup/oea.sqlite")) as old:
                self.assertEqual(execution_repairs(db), ["runs", "workflow_runs"])
                self.assertEqual(db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall(), old.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall())
                self.assertEqual(db.execute("SELECT rowid,* FROM runs").fetchall(), old.execute("SELECT rowid,* FROM runs").fetchall())

    async def test_unknown_column_is_rejected_without_discarding_it(self):
        with tempfile.TemporaryDirectory(prefix="oea-structure-") as temporary:
            root = Path(temporary)
            source = self.source(root / "source")
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                db.execute("ALTER TABLE runs ADD COLUMN unknown_field TEXT")
            with self.assertRaises(RuntimeFault):
                upgrade_state(source, in_place=True, apply=True, backup_dir=root / "backup")
            self.assertFalse((root / "backup").exists())

    async def test_new_workflow_uses_current_protocol_and_resumes_on_repaired_state(self):
        with tempfile.TemporaryDirectory(prefix="oea-structure-") as temporary:
            root = Path(temporary)
            source = self.source(root / "source")
            upgrade_state(source, in_place=True, apply=True, backup_dir=root / "backup")
            async with Host(source) as host:
                graph = (WorkflowBuilder().node("start", "start").node("wait", "wait", prompt="Confirm")
                         .node("end", "end", outputs={"reply": "{{nodes.wait}}"}).connect("start", "wait").connect("wait", "end"))
                saved = await host.workflows.create("p", "Example", graph.build())
                run = await host.registry.call("workflows.run", {"workflow_id": saved["id"], "inputs": {}, "idempotency_key": "new-work", "project_id": "p"}, user_initiated=True)
                async with asyncio.timeout(15):
                    while True:
                        changed = host.workflows.signal(run["id"])
                        current = await host.workflows.get_run(run["id"], project_id="p")
                        if current["state"] == "waiting":
                            break
                        self.assertNotIn(current["state"], {"failed", "needs_review", "cancelled"})
                        await changed.wait()
                version = await host.store.call(lambda db: db.execute("SELECT execution_version FROM workflow_runs WHERE id=?", (run["id"],)).fetchone()["execution_version"])
                self.assertEqual(version, "8.0")
                await host.registry.call("workflows.resume", {"workflow_run_id": run["id"], "idempotency_key": "reply", "project_id": "p", "input": {"confirm": True}}, user_initiated=True)
                result = await host.workflows.result(run["id"], project_id="p", timeout=15)
                self.assertIn("reply", result)
