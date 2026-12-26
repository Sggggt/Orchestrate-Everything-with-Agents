"""Workbench reader and context contracts through real ASGI, SQLite and graphs."""

import json
import hashlib
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import httpx

from model_support import register_model
from oea import AgentDefinition, ApplicationBinding, ApplicationClient, Completion, Model, PlatformClient, Tools, Workspace
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.storage.persistence import one
from oea.web.app import create_app


class ProtocolModel:
    def __init__(self):
        self.wait = False
        self.text = "Retained result"
        self.usage = {"prompt_tokens": 4321, "completion_tokens": 7}

    async def complete(self, model, messages, **options):
        if self.wait:
            return Completion(tool_calls=({"id": "question", "type": "function", "function": {
                "name": "wait_for_input", "arguments": json.dumps({"mode": "agent", "prompt": "Choose a format"})}},),
                finish_reason="tool_calls", usage=self.usage)
        return Completion(text=self.text, usage=self.usage)


class WorkbenchContextHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-workbench-http-")
        self.root = Path(self.temporary.name) / "state"
        self.model = ProtocolModel()
        self.clients = []
        await self.open_host()
        await self.a.call("projects.create", {"project_id": "p", "name": "Example"})
        reference = await register_model(self.host, Model(base_url="https://model.invalid", model="fixture", context_window_tokens=100000))
        await self.a.call("agents.save", {"definition": AgentDefinition(id="worker", name="Worker", project_id="p",
            model_ref=reference, tools=Tools(loading="eager"), workspace=Workspace(read_scope="configured", environment_mode="isolated", network="deny")).model_dump(mode="json")})
        self.session = await self.a.call("sessions.create", {"project_id": "p"})
        self.instance = await self.a.call("instances.create", {"session_id": self.session["id"], "agent_id": "worker"})

    async def open_host(self):
        self.host = await Host(self.root, model_api=self.model).__aenter__()
        self.app = create_app(host=self.host)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.transport = httpx.ASGITransport(app=self.app)
        self.a = await PlatformClient("http://127.0.0.1:8899", self.app.state.token, transport=self.transport, consumer_id="reader-a").__aenter__()
        self.b = await PlatformClient("http://127.0.0.1:8899", self.app.state.token, transport=self.transport, consumer_id="reader-b").__aenter__()
        self.clients = [self.a, self.b]

    async def close_host(self):
        for client in self.clients:
            await client.aclose()
        self.clients = []
        await self.lifespan.__aexit__(None, None, None)
        await self.host.aclose()

    async def asyncTearDown(self):
        await self.close_host()
        self.temporary.cleanup()

    async def submit(self, goal="Complete the work", key="work"):
        run = await self.a.call("runs.submit", {"spec": {"instance_id": self.instance["id"], "input": goal, "idempotency_key": key}})
        async for frame in self.host.events(run["id"]):
            pass
        return run

    async def test_input_read_is_per_reader_durable_and_does_not_answer(self):
        self.model.wait = True
        run = await self.submit()
        state = await self.a.call("runs.get", {"run_id": run["id"]})
        self.assertEqual(state["state"], "waiting", state)
        request_id = state["wait"]["request_id"]
        params = {"request_id": request_id, "project_id": "p"}
        self.assertTrue((await self.a.call("inputs.get", params))["unread"])
        await self.a.call("inputs.mark_read", params)
        await self.a.call("inputs.mark_read", params)
        self.assertFalse((await self.a.call("inputs.get", params))["unread"])
        self.assertTrue((await self.b.call("inputs.get", params))["unread"])
        self.assertFalse((await self.a.call("inputs.list", {"project_id": "p"}))["items"][0]["unread"])
        self.assertTrue((await self.b.call("inputs.list", {"project_id": "p"}))["items"][0]["unread"])
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM run_resumptions")["n"]), 0)
        await self.close_host()
        await self.open_host()
        value = await self.a.call("inputs.get", params)
        self.assertFalse(value["unread"])
        self.assertEqual(value["state"], "pending")
        self.assertIsNone(value["reply"])
        self.assertTrue((await self.b.call("inputs.get", params))["unread"])
        removed = await self.a.call("projects.delete", {"project_id": "p", "confirm_name": "Example", "idempotency_key": "delete"})
        self.assertTrue(removed["deleted"])
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM input_request_reads")["n"]), 0)

    async def test_partial_provider_input_is_not_replaced_by_an_estimate(self):
        self.model.usage = {"prompt_tokens": 4321}
        await self.submit()
        history = await self.a.call("instances.history", {"instance_id": self.instance["id"], "project_id": "p"})
        self.assertEqual(history["context_usage"]["input_tokens"], 4321)
        self.assertFalse(history["context_usage"]["estimated"])
        self.assertEqual(history["context_usage"]["context_window_tokens"], 100000)

    async def test_reported_context_total_keeps_cached_input(self):
        self.model.usage = {"prompt_tokens": 4321, "completion_tokens": 7,
                            "prompt_tokens_details": {"cached_tokens": 4000}}
        await self.submit()
        history = await self.a.call("instances.history", {"instance_id": self.instance["id"], "project_id": "p"})
        self.assertEqual(history["context_usage"]["input_tokens"], 4321)
        self.assertFalse(history["context_usage"]["estimated"])

    async def test_revision13_copy_preserves_populated_execution_and_input_records(self):
        from oea.migration.upgrade import upgrade_state
        self.model.wait = True
        run = await self.submit()
        source = self.root.parent / "revision13"
        source.mkdir()
        await self.close_host()
        try:
            archived = Path(__file__).parents[1].joinpath("src/oea/migration/schema-v8-r13.sql").read_text(encoding="utf-8")
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                db.executescript(archived)
                db.executemany("INSERT INTO metadata VALUES(?,?)", [
                    ("protocol_version", "8.0"), ("schema_revision", "13"),
                    ("schema_sha256", hashlib.sha256(archived.encode()).hexdigest())])
                db.execute("ATTACH DATABASE ? AS populated", (str(self.root / "oea.sqlite"),))
                # Copy only the fields that existed in revision 13, preserving row positions.
                names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='metadata' ORDER BY name")]
                original = {}
                for name in names:
                    columns = ",".join(f'"{row[1]}"' for row in db.execute(f'PRAGMA main.table_info("{name}")'))
                    db.execute(f'INSERT INTO main."{name}" (rowid,{columns}) SELECT rowid,{columns} FROM populated."{name}"')
                    original[name] = columns, db.execute(f'SELECT {columns} FROM populated."{name}" ORDER BY rowid').fetchall()
                for table in ("runs", "workflow_runs"):
                    db.execute(f"UPDATE {table} SET execution_version='8.0'")
            original_bytes = (source / "oea.sqlite").read_bytes()
            target = self.root.parent / "upgraded"
            report = upgrade_state(source, target=target, apply=True)
            self.assertTrue(report["applied"])
            self.assertEqual((source / "oea.sqlite").read_bytes(), original_bytes)
            with closing(sqlite3.connect(target / "oea.sqlite")) as db:
                for name, (columns, records) in original.items():
                    self.assertEqual(db.execute(f'SELECT {columns} FROM "{name}" ORDER BY rowid').fetchall(), records, name)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM input_request_reads").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT state FROM runs WHERE id=?", (run["id"],)).fetchone()[0], "waiting")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            await self.open_host()

    async def test_context_estimate_unread_goal_and_full_result_use_original_receipts(self):
        self.model.usage = {}
        self.model.text = "Original output " * 1800
        goal = "Original goal " * 1800
        run = await self.submit(goal)
        history = await self.a.call("instances.history", {"instance_id": self.instance["id"], "project_id": "p"})
        self.assertTrue(history["context_usage"]["estimated"])
        self.assertGreater(history["context_usage"]["input_tokens"], 0)
        inspected = await self.a.call("runs.inspect", {"run_id": run["id"]})
        self.assertEqual(inspected["goal"], goal[:16384])
        self.assertTrue(inspected["goal_truncated"])
        result = await self.a.call("runs.result", {"run_id": run["id"], "timeout": 10})
        self.assertEqual(result["text"], self.model.text)
        scope = {"session_id": self.session["id"], "project_id": "p"}
        unread = await self.a.call("sessions.unread", scope)
        self.assertEqual(unread["instances"][self.instance["id"]], 1)
        position = max(entry["position"] for entry in history["items"])
        await self.a.call("instances.mark_read", {"instance_id": self.instance["id"], "project_id": "p", "position": position})
        self.assertNotIn(self.instance["id"], (await self.a.call("sessions.unread", scope))["instances"])
        self.assertEqual((await self.b.call("sessions.unread", scope))["instances"][self.instance["id"]], 1)

    async def test_application_input_and_context_are_not_platform_readable(self):
        self.model.wait = True
        registered = await self.a.call("applications.create", {"name": "Application"})
        binding = await self.a.call("applications.bind", {"binding": ApplicationBinding(app_id=registered["application"]["id"],
            project_id="p", agent_id="worker").model_dump(mode="json")})
        async with ApplicationClient("http://127.0.0.1:8899", registered["credential"], transport=self.transport) as application:
            conversation = await application.create_conversation(binding["id"], idempotency_key="conversation")
            run = await application.submit(conversation["id"], "Application question", idempotency_key="work")
            async for frame in self.host.events(run["id"]):
                pass
            state = await self.host.runs.get(run["id"])
            self.assertEqual(state["state"], "waiting", state)
            params = {"request_id": state["wait"]["request_id"], "project_id": "p"}
            self.assertEqual((await self.a.call("inputs.list", {"project_id": "p"}))["items"], [])
            for operation in ("inputs.get", "inputs.mark_read"):
                with self.assertRaises(RuntimeFault) as rejected:
                    await self.a.call(operation, params)
                self.assertEqual(rejected.exception.code, "PERMISSION_DENIED")
            for operation, arguments in (("instances.history", {"instance_id": run["instance_id"], "project_id": "p"}),
                                         ("runs.inspect", {"run_id": run["id"]})):
                with self.assertRaises(RuntimeFault):
                    await self.a.call(operation, arguments)
