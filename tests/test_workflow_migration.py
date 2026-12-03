"""Offline workflow conversion retains errors, graph evidence and deletion intent."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from oea import AgentDefinition, Budget, Manager, WorkflowBuilder
from oea.migration.upgrade import upgrade_state
from oea.runtime.host import Host


class WorkflowMigrationTests(unittest.IsolatedAsyncioTestCase):
    def source(self, root, *, state):
        root.mkdir()
        schema = Path(__file__).parents[1].joinpath("src/oea/migration/schema-v5.sql").read_text(encoding="utf-8")
        graph = (WorkflowBuilder().node("start", "start").node("work", "agent", agent_id="worker")
                 .node("end", "end").connect("start", "work").connect("work", "end").build().model_dump(mode="json"))
        graph.pop("format_version")
        graph["nodes"][1]["config"]["role"] = "manager"
        definition = AgentDefinition(id="worker", name="Worker", project_id="p", manager=Manager()).model_dump_json()
        with closing(sqlite3.connect(root / "oea.sqlite")) as db, db:
            db.executescript(schema)
            db.executemany("INSERT INTO metadata VALUES(?,?)", [("protocol_version", "5.0"), ("schema_revision", "9"),
                ("schema_sha256", hashlib.sha256(schema.encode()).hexdigest())])
            db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Project',1)")
            db.execute("INSERT INTO agent_definitions VALUES('worker','p',?,1,1)", (definition,))
            db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('s','p','Original',1)")
            db.execute("INSERT INTO workflows(id,project_id,name,revision,graph_json,created_at,updated_at,state) VALUES('w','p','Retained',1,?,1,1,'deleted')", (json.dumps(graph),))
            db.execute("INSERT INTO budgets(id,project_id,session_id,root_workflow_run_id,policy_json,created_at) VALUES('b','p','s','wr',?,1)", (Budget().model_dump_json(),))
            result = json.dumps({"step_id": "step"}) if state == "completed" else None
            db.execute("INSERT INTO workflow_runs(id,workflow_id,session_id,budget_id,root_workflow_run_id,revision,graph_json,inputs_json,state,result_json,error_json,idempotency_key,input_hash,created_at,updated_at) VALUES('wr','w','s','b','wr',1,?,'{}',?,?,?,'original','hash',1,1)",
                (json.dumps(graph), state, result, json.dumps({"code": "ORIGINAL_WAIT", "safe_message": "Retained original reason"})))
            if state == "completed":
                reference = json.dumps({"kind": "value", "value": {"retained": True}})
                db.execute("INSERT INTO workflow_steps(id,workflow_run_id,node_id,operation_key,input_hash,checkpoint_id,native_step,state,ref_json,outcome_hash,created_at,updated_at) VALUES('step','wr','end','end:0','hash','checkpoint',3,'completed',?,'version',1,1)", (reference,))
        return hashlib.sha256((root / "oea.sqlite").read_bytes()).hexdigest(), graph

    async def test_unfinished_workflow_preserves_previous_error_and_deleted_definition(self):
        with tempfile.TemporaryDirectory(prefix="oea-workflow-upgrade-") as temporary:
            root = Path(temporary)
            source, target = root / "source", root / "target"
            original, graph = self.source(source, state="waiting")
            report = upgrade_state(source, target=target, apply=True)
            self.assertTrue(report["applied"])
            self.assertEqual(hashlib.sha256((source / "oea.sqlite").read_bytes()).hexdigest(), original)
            with closing(sqlite3.connect(target / "oea.sqlite")) as db:
                state, version, error, saved = db.execute("SELECT state,execution_version,error_json,graph_json FROM workflow_runs").fetchone()
                self.assertEqual((state, version), ("needs_review", "5.0"))
                self.assertEqual(json.loads(error)["details"]["previous_error"]["code"], "ORIGINAL_WAIT")
                self.assertEqual(json.loads(saved), graph)
                self.assertEqual(db.execute("SELECT state FROM workflows").fetchone()[0], "deleted")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    async def test_completed_legacy_result_remains_readable_without_compiling_its_graph(self):
        with tempfile.TemporaryDirectory(prefix="oea-workflow-history-") as temporary:
            root = Path(temporary)
            source, target = root / "source", root / "target"
            self.source(source, state="completed")
            upgrade_state(source, target=target, apply=True)
            async with Host(target) as host:
                self.assertEqual(await host.workflows.result("wr", project_id="p"), {"retained": True})
                observed = await host.workflows.inspect("wr", project_id="p")
                self.assertTrue(observed["legacy"])
                self.assertEqual(observed["native_next"], [])
                self.assertEqual(observed["graph"]["nodes"][1]["config"]["role"], "manager")
