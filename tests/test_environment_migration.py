"""Offline permission defaults preserve accepted work and original receipts."""

from contextlib import closing
import json
import asyncio
from pathlib import Path
import sqlite3
import tempfile
import unittest

from oea.contracts.configuration import Workspace, ProjectWorkspace
from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import Store
from oea.migration.context import schema
from oea.migration.upgrade import upgrade_state


class EnvironmentMigrationTests(unittest.TestCase):
    def test_revision_fourteen_copy_retains_configured_grants_and_original_facts(self):
        with tempfile.TemporaryDirectory(prefix="oea-policy-migration-") as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            text, checksum = schema()
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                db.executescript(text)
                db.executemany("INSERT INTO metadata VALUES(?,?)", [("protocol_version", "8.0"), ("schema_revision", "14"), ("schema_sha256", checksum)])
                db.execute("INSERT INTO projects(id,name,created_at) VALUES('project','Project',1)")
                db.execute("UPDATE projects SET workspace_json=?", (json.dumps({"network":"allow"}),))
                inherited = json.dumps({"id":"inherited", "name":"Inherited", "workspace":{"inherit_project":True,"network":None}})
                db.execute("INSERT INTO agent_definitions VALUES('inherited','project',?,1,1)", (inherited,))
                config = json.dumps({"id": "worker", "name": "Worker", "workspace": {"network": "allow"}})
                db.execute("INSERT INTO agent_definitions VALUES('worker','project',?,1,1)", (config,))
                db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('session','project','Session',1)")
                db.execute("INSERT INTO instances(id,project_id,session_id,agent_id,name,role,config_json,workspace_json,created_at) VALUES('instance','project','session','worker','Worker','main',?,'{}',1)", (config,))
                db.execute("INSERT INTO budgets(id,project_id,root_run_id,policy_json,created_at) VALUES('budget','project','run','{}',1)")
                db.execute("INSERT INTO runs(id,instance_id,root_run_id,budget_id,state,input_json,idempotency_key,input_hash,model_role,created_at,updated_at,config_json) VALUES('run','instance','run','budget','waiting','{}','original-key','original-hash','main',1,1,?)", (config,))
                db.execute("INSERT INTO actions(id,run_id,operation_key,name,input_hash,input_json,side_effects,state,created_at,updated_at) VALUES('action','run','original-operation','exec_command','effect-hash','{}','local','needs_review',1,1)")
            async def reject_old_state():
                with self.assertRaises(RuntimeFault) as failure:
                    await Store(source).open()
                self.assertEqual(failure.exception.code, "SCHEMA_MISMATCH")
            asyncio.run(reject_old_state())
            original = (source / "oea.sqlite").read_bytes()
            report = upgrade_state(source)
            self.assertEqual((report["schema_revision"], report["changed"]), ("16", True))
            self.assertEqual((source / "oea.sqlite").read_bytes(), original)
            target = root / "target"
            upgrade_state(source, target=target, apply=True)
            self.assertEqual((source / "oea.sqlite").read_bytes(), original)
            with closing(sqlite3.connect(target / "oea.sqlite")) as db:
                inherited = json.loads(db.execute("SELECT config_json FROM agent_definitions WHERE id='inherited'").fetchone()[0])
                project = ProjectWorkspace.model_validate_json(db.execute("SELECT workspace_json FROM projects").fetchone()[0])
                self.assertIsNone(inherited["workspace"]["network"])
                self.assertEqual(Workspace.model_validate(inherited["workspace"]).resolved(project).network, "allow")
                saved = json.loads(db.execute("SELECT config_json FROM runs").fetchone()[0])
                settings = Workspace.model_validate(saved["workspace"]).resolved()
                self.assertEqual((settings.read_scope, settings.environment_mode, settings.network), ("configured", "isolated", "allow"))
                self.assertEqual(db.execute("SELECT state,idempotency_key,input_hash FROM runs").fetchone(), ("waiting", "original-key", "original-hash"))
                self.assertEqual(db.execute("SELECT state,operation_key,input_hash FROM actions").fetchone(), ("needs_review", "original-operation", "effect-hash"))
                self.assertEqual(db.execute("SELECT workspace_json FROM instances").fetchone()[0], "{}")
            self.assertFalse(upgrade_state(target)["changed"])
