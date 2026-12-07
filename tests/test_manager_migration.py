"""Offline role migration retains evidence and separates model probes."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from oea.contracts.configuration import Budget, Tools
from oea.contracts.errors import RuntimeFault
from oea.migration.configuration_v4 import AgentDefinition, Manager, RunConfiguration, manager_snapshot
from oea.migration.upgrade import upgrade_state
from oea.runtime.host import Host


class ManagerMigrationTests(unittest.IsolatedAsyncioTestCase):
    def source(self, root):
        root.mkdir()
        script = Path(__file__).parents[1].joinpath("src/oea/storage/schema-v4.sql").read_text(encoding="utf-8")
        definition = AgentDefinition(id="worker", name="Worker", project_id="p", tools=Tools(local=("exec_command",)), manager=Manager())
        ordinary = RunConfiguration.model_validate(definition.model_dump(mode="json")).model_dump_json()
        manager = RunConfiguration.model_validate(manager_snapshot(definition).model_dump(mode="json")).model_dump_json()
        with closing(sqlite3.connect(root / "oea.sqlite")) as db, db:
            db.executescript(script)
            db.executemany("INSERT INTO metadata VALUES(?,?)", (("protocol_version", "4.0"), ("schema_revision", "8"), ("schema_sha256", hashlib.sha256(script.encode()).hexdigest())))
            db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Project',1)")
            db.execute("INSERT INTO agent_definitions VALUES('worker','p',?,1,1)", (definition.model_dump_json(),))
            db.execute("INSERT INTO sessions(id,project_id,name,mode,created_at) VALUES('session','p','Session','collaborative',1)")
            for identity, role, active in (("ordinary", "main", None), ("probe", "main", None), ("manager", "manager", "manager-run")):
                db.execute("INSERT INTO instances(id,project_id,session_id,agent_id,name,role,config_json,workspace_json,active_run_id,created_at) VALUES(?,'p','session','worker',?,?,?,'{}',?,1)",
                    (identity, identity, role, definition.model_dump_json(), active))
                run = identity + "-run"
                db.execute("INSERT INTO budgets(id,project_id,session_id,root_run_id,policy_json,created_at) VALUES(?,'p','session',?,?,1)", (identity + "-budget", run, Budget().model_dump_json()))
                db.execute("INSERT INTO runs(id,instance_id,root_run_id,budget_id,state,input_json,idempotency_key,input_hash,model_role,created_at,updated_at,config_json,stopped_at) VALUES(?,?,?,?,?,'\"Goal\"',?,'hash',?,1,1,?,?)",
                    (run, identity, run, identity + "-budget", "waiting" if role == "manager" else "completed", run, role, manager if role == "manager" else ordinary, None if role == "manager" else 1))
            db.execute("INSERT INTO events(kind,project_id,session_id,instance_id,run_id,data_json,created_at) VALUES('run.accepted','p','session','probe','probe-run','{\"purpose\":\"model_probe\"}',1)")
            db.execute("INSERT INTO actions(id,run_id,operation_key,name,input_hash,input_json,side_effects,state,created_at,updated_at) VALUES('unknown','manager-run','original','mcp.fixture','hash','{}','external','needs_review',1,1)")
        with closing(sqlite3.connect(root / "graphs.sqlite")) as graphs, graphs:
            graphs.execute("CREATE TABLE retained_evidence(id TEXT PRIMARY KEY,body TEXT)")
            graphs.execute("INSERT INTO retained_evidence VALUES('position','original')")
        return hashlib.sha256((root / "oea.sqlite").read_bytes()).hexdigest(), manager

    async def test_copy_archives_configs_and_keeps_unknown_actions_and_checkpoints(self):
        with tempfile.TemporaryDirectory(prefix="oea-manager-migration-") as temporary:
            source, target = Path(temporary) / "source", Path(temporary) / "target"
            digest, original_manager = self.source(source)
            dry = upgrade_state(source)
            self.assertFalse(dry["applied"])
            self.assertTrue(dry["schema_changed"])
            self.assertEqual(dry["probe_instances"], 1)
            self.assertEqual(hashlib.sha256((source / "oea.sqlite").read_bytes()).hexdigest(), digest)
            applied = upgrade_state(source, target=target, apply=True)
            self.assertTrue(applied["applied"])
            self.assertTrue(applied["schema_changed"])
            self.assertEqual((target / "graphs.sqlite").read_bytes(), (source / "graphs.sqlite").read_bytes())
            with closing(sqlite3.connect(target / "oea.sqlite")) as db:
                self.assertEqual(dict(db.execute("SELECT key,value FROM metadata"))["protocol_version"], "8.0")
                self.assertEqual(db.execute("SELECT purpose FROM instances WHERE id='probe'").fetchone()[0], "model_probe")
                self.assertIsNone(db.execute("SELECT active_run_id FROM instances WHERE id='manager'").fetchone()[0])
                state, version, config = db.execute("SELECT state,execution_version,config_json FROM runs WHERE id='manager-run'").fetchone()
                self.assertEqual((state, version, config), ("needs_review", "4.0", original_manager))
                self.assertEqual(db.execute("SELECT state FROM actions WHERE id='unknown'").fetchone()[0], "needs_review")
                current = json.loads(db.execute("SELECT config_json FROM agent_definitions").fetchone()[0])
                self.assertNotIn("tools", current["manager"])
                archived = json.loads(db.execute("SELECT row_json FROM imported_history WHERE table_name='runs_v4' AND row_key='manager-run'").fetchone()[0])
                self.assertEqual(archived["config_json"], original_manager)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM budgets").fetchone()[0], 3)
            async with Host(target) as host:
                self.assertEqual({item["id"] for item in (await host.instances.list("session"))["items"]}, {"ordinary", "manager"})
                with self.assertRaises(RuntimeFault) as error:
                    await host.runs.resume("manager-run", "no-business-replay")
                self.assertEqual(error.exception.code, "EXECUTION_VERSION_UNSUPPORTED")
                switched = await host.sessions.set_mode("session", "direct", 0)
                self.assertEqual(switched["mode"], "direct")

    async def test_in_place_requires_backup_and_preserves_source_identity(self):
        with tempfile.TemporaryDirectory(prefix="oea-manager-migration-") as temporary:
            source, backup = Path(temporary) / "source", Path(temporary) / "backup"
            digest, _ = self.source(source)
            dry = upgrade_state(source, in_place=True)
            self.assertFalse(dry["applied"])
            self.assertEqual(hashlib.sha256((source / "oea.sqlite").read_bytes()).hexdigest(), digest)
            with self.assertRaises(RuntimeFault):
                upgrade_state(source, in_place=True, apply=True)
            applied = upgrade_state(source, in_place=True, backup_dir=backup, apply=True)
            self.assertTrue(applied["applied"])
            self.assertEqual(hashlib.sha256((backup / "oea.sqlite").read_bytes()).hexdigest(), digest)
            self.assertEqual((backup / "graphs.sqlite").read_bytes(), (source / "graphs.sqlite").read_bytes())
            self.assertFalse(upgrade_state(source)["changed"])

    async def test_application_archives_remain_hidden_from_platform_history(self):
        with tempfile.TemporaryDirectory(prefix="oea-manager-migration-") as temporary:
            source, target = Path(temporary) / "source", Path(temporary) / "target"
            self.source(source)
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                config = db.execute("SELECT config_json FROM instances WHERE id='ordinary'").fetchone()[0]
                snapshot = db.execute("SELECT config_json FROM runs WHERE id='ordinary-run'").fetchone()[0]
                db.execute("INSERT INTO sessions(id,project_id,name,created_at,source) VALUES('app-session','p','Private',1,'application')")
                db.execute("INSERT INTO instances(id,project_id,session_id,agent_id,name,role,config_json,workspace_json,created_at) VALUES('app-instance','p','app-session','worker','Private','main',?,'{}',1)", (config,))
                db.execute("INSERT INTO budgets(id,project_id,session_id,root_run_id,policy_json,created_at) VALUES('app-budget','p','app-session','app-run','{}',1)")
                db.execute("INSERT INTO runs(id,instance_id,root_run_id,budget_id,state,input_json,idempotency_key,input_hash,model_role,created_at,updated_at,config_json,stopped_at) VALUES('app-run','app-instance','app-run','app-budget','completed','\"Private application input\"','app-key','hash','main',1,1,?,1)", (snapshot,))
            upgrade_state(source, target=target, apply=True)
            with closing(sqlite3.connect(target / "oea.sqlite")) as db:
                position = db.execute("SELECT position FROM imported_history WHERE table_name='runs_v4' AND row_key='app-run'").fetchone()[0]
                self.assertEqual(db.execute("SELECT source FROM imported_history WHERE position=?", (position,)).fetchone()[0], "application")
                # Retiring live records must not expose their archived originals.
                db.execute("DELETE FROM runs WHERE id='app-run'")
                db.execute("DELETE FROM instances WHERE id='app-instance'")
                db.execute("DELETE FROM budgets WHERE id='app-budget'")
                db.execute("DELETE FROM sessions WHERE id='app-session'")
                db.commit()
            async with Host(target) as host:
                records = await host.history.list("p", "runs_v4")
                self.assertNotIn("app-run", {row["row_key"] for row in records["items"]})
                self.assertEqual((await host.history.list("p", "instances_v4", session_id="app-session"))["items"], [])
                self.assertEqual((await host.history.list("p", "application_runs_v4"))["items"], [])
                with self.assertRaises(RuntimeFault):
                    await host.history.get("p", position)
