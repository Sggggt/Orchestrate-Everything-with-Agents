"""Workflow ownership, evidence handoff and auxiliary lifetimes use real host boundaries."""

import asyncio
import json
import os
import unittest

from oea import Completion, RunSpec, Tools, Workspace, WorkflowBuilder
from oea.contracts.configuration import AgentCreation
from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import one, rows
import test_workflows as support


def call(identity, name, arguments):
    return {"id": identity, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


class WorkflowScopeTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = support.WorkflowTests.asyncSetUp
    asyncTearDown = support.WorkflowTests.asyncTearDown
    run_graph = support.WorkflowTests.run_graph
    until = support.WorkflowTests.until

    def graph(self):
        return (WorkflowBuilder().node("start", "start").node("work", "agent", agent_id="worker", input="input")
                .node("end", "end", outputs={"answer": "{{nodes.work.text}}"}).connect("start", "work").connect("work", "end"))

    async def test_supervision_directory_excludes_chat_and_direct_dispatch(self):
        session = await self.host.sessions.create("p")
        ordinary = await self.host.instances.create(session["id"], "worker", name="ordinary")
        saved = await self.host.workflows.create("p", "Isolated", self.graph().build())
        first = await self.host.workflows.run(saved["id"], {}, "one", project_id="p")
        second = await self.host.workflows.run(saved["id"], {}, "two", project_id="p")
        await asyncio.gather(*(self.host.workflows.result(item["id"], project_id="p", timeout=15) for item in (first, second)))
        directory = (await self.host.registry.call("instances.directory", {"project_id": "p"}))["items"]
        self.assertEqual([item["id"] for item in directory if item["instance_kind"] == "ordinary"], [ordinary["id"]])
        workers = [item for item in directory if item["instance_kind"] == "workflow"]
        self.assertEqual(len(workers), 2)
        self.assertNotEqual(workers[0]["session_id"], workers[1]["session_id"])
        scoped = await self.host.registry.call("instances.directory", {"project_id": "p", "session_id": session["id"]})
        self.assertEqual([item["id"] for item in scoped["items"]], [ordinary["id"]])
        scoped = await self.host.registry.call("instances.directory", {"project_id": "p", "session_id": workers[0]["session_id"]})
        self.assertEqual([item["id"] for item in scoped["items"]], [workers[0]["id"]])
        self.assertEqual([item["id"] for item in (await self.host.sessions.list("p"))["items"]], [session["id"]])
        self.assertEqual((await self.host.instances.list(first["session_id"]))["items"], [])
        with self.assertRaises(RuntimeFault):
            await self.host.registry.call("runs.submit", {"spec": RunSpec(instance_id=workers[0]["id"], input="bypass", idempotency_key="bypass").model_dump()})
        observed = await self.host.registry.call("workflows.instances", {"project_id": "p", "workflow_run_id": first["id"]})
        self.assertEqual(len(observed["items"]), 1)

    async def test_directory_session_filter_is_preserved_across_pages(self):
        current = await self.host.sessions.create("p")
        other = await self.host.sessions.create("p")
        first = await self.host.instances.create(current["id"], "worker", name="first")
        await self.host.instances.create(other["id"], "worker", name="other")
        second = await self.host.instances.create(current["id"], "worker", name="second")
        params = {"project_id": "p", "session_id": current["id"], "agent_id": "worker", "limit": 1}
        page = await self.host.registry.call("instances.directory", params)
        self.assertEqual([item["id"] for item in page["items"]], [first["id"]])
        page = await self.host.registry.call("instances.directory", {**params, "cursor": page["cursor"]})
        self.assertEqual([item["id"] for item in page["items"]], [second["id"]])
        self.assertIsNone(page["cursor"])
        await self.host.projects.create("Other", project_id="other")
        foreign = await self.host.sessions.create("other")
        with self.assertRaises(RuntimeFault) as denied:
            await self.host.registry.call("instances.directory", {**params, "session_id": foreign["id"]})
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")

    async def test_long_handoff_has_authorized_complete_original(self):
        host, requests = self.host, []
        class Model:
            async def complete(self, model, messages, **kwargs):
                requests.append(messages)
                if len(requests) == 2:
                    original = await host.store.call(lambda db: one(db, "SELECT id FROM runs WHERE state='completed' ORDER BY rowid LIMIT 1"))
                    return Completion(tool_calls=(call("original", "inspect_work", {"run_id": original["id"]}),), finish_reason="tool_calls")
                return Completion(text="x" * 12000 if len(requests) == 1 else "received", usage={"prompt_tokens": 30, "completion_tokens": 2})
        host.model_api = Model()
        graph = (WorkflowBuilder().node("start", "start").node("write", "agent", agent_id="worker", input="write")
                 .node("read", "agent", agent_id="worker", task="Check the original", handoff="Report issues")
                 .node("end", "end", outputs={"answer": "{{nodes.read.text}}"})
                 .connect("start", "write").connect("write", "read").connect("read", "end"))
        run = await self.run_graph(graph)
        self.assertEqual(await host.workflows.result(run["id"], project_id="p", timeout=15), {"answer": "received"})
        children = await host.store.call(lambda db: rows(db, "SELECT r.*,i.workflow_node_id FROM runs r JOIN instances i ON i.id=r.instance_id WHERE r.workflow_run_id=? ORDER BY r.rowid", (run["id"],)))
        self.assertEqual(len((await host.runs.result(children[0]["id"])).text), 12000)
        facts = json.loads(children[1]["workflow_context_json"])
        self.assertIn(children[0]["id"], facts["source_runs"])
        payload = json.loads(children[1]["input_json"])
        self.assertFalse(payload["predecessors"]["write"]["complete"])
        self.assertEqual(len(payload["predecessors"]["write"]["text"]), 8192)
        system = requests[1][0]["content"]
        task = next(message["content"] for message in requests[1] if message["role"] == "user"
                    and message.get("content", "").startswith("Configured node task:\n"))
        handoff = next(message["content"] for message in requests[1] if message["role"] == "user"
                       and message.get("content", "").startswith("Configured handoff requirements:\n"))
        self.assertEqual(task, "Configured node task:\nCheck the original")
        self.assertEqual(handoff, "Configured handoff requirements:\nReport issues")
        self.assertNotIn("Check the original", system)
        self.assertNotIn("Report issues", system)
        self.assertNotIn("x" * 100, system)
        receipt = await host.store.call(lambda db: one(db, "SELECT result_json FROM actions WHERE name='inspect_work'"))
        observed = json.loads(receipt["result_json"])
        self.assertEqual(len(observed["result"]["text"]), 12000)
        self.assertNotIn("actions", observed)

    async def test_duplicate_map_keys_reject_before_any_dispatch(self):
        graph = (WorkflowBuilder().node("start", "start").node("many", "map", agent_id="worker", items="{{inputs.items}}", item_key="{{item.id}}")
                 .node("end", "end").connect("start", "many").connect("many", "end"))
        run = await self.run_graph(graph, {"items": [{"id": "same"}, {"id": "same"}]})
        with self.assertRaises(RuntimeFault) as error:
            await self.host.workflows.result(run["id"], project_id="p", timeout=15)
        self.assertEqual(error.exception.code, "WORKFLOW_ITEM_KEY_DUPLICATE")
        self.assertEqual((await self.host.workflows.instances(run["id"], project_id="p"))["items"], [])

    async def test_map_reordering_keeps_keyed_context_and_separates_members(self):
        host = self.host
        def items(round: int):
            return [{"id": "A"}, {"id": "B"}] if round == 0 else [{"id": "B"}, {"id": "A"}]
        host.workflows.register_function(items)
        graph = (WorkflowBuilder().node("start", "start")
                 .node("items", "function", name="items", arguments={"round": {"$ref": "nodes.round.value", "default": 0}}, join="any")
                 .node("many", "map", agent_id="worker", items="{{nodes.items.value}}", input="{{item.id}}", item_key="{{item.id}}")
                 .node("round", "function", name="increment", arguments={"value": {"$ref": "nodes.round.value", "default": 0}})
                 .node("again", "condition", left="{{nodes.round.value}}", operator="lt", right=2)
                 .node("end", "end").connect("start", "items").connect("items", "many").connect("many", "round")
                 .connect("round", "again").connect("again", "items", branch="true").connect("again", "end", branch="false"))
        def increment(value: int):
            return value + 1
        host.workflows.register_function(increment)
        run = await self.run_graph(graph)
        await host.workflows.result(run["id"], project_id="p", timeout=15)
        instances = (await host.workflows.instances(run["id"], project_id="p"))["items"]
        self.assertEqual(len(instances), 2)
        self.assertEqual({item["item_key"] for item in instances}, {"A", "B"})
        counts = await host.store.call(lambda db: rows(db, "SELECT instance_id,COUNT(*) AS count FROM runs GROUP BY instance_id"))
        self.assertEqual([item["count"] for item in counts], [2, 2])
        from oea.orchestration.ownership import same_node
        owned = await host.store.call(lambda db: rows(db, "SELECT * FROM instances WHERE workflow_run_id=?", (run["id"],)))
        self.assertFalse(same_node(owned[0], owned[1]))

    async def test_parent_final_result_waits_for_auxiliary_execution(self):
        host, started, release = self.host, asyncio.Event(), asyncio.Event()
        definition = host.definitions["worker"]
        await host.agents.save(definition.model_copy(update={"plugins": ("agent-factory",),
            "creation": AgentCreation(enabled=True, model_refs=(definition.model_ref,))}), expected_revision=1)
        class Model:
            parent_calls = 0
            async def complete(self, model, messages, **kwargs):
                text = support.task_input(messages)
                if text == "auxiliary":
                    started.set()
                    await release.wait()
                    return Completion(text="auxiliary complete", usage={"prompt_tokens": 30, "completion_tokens": 2})
                self.parent_calls += 1
                if self.parent_calls == 1:
                    return Completion(tool_calls=(call("create", "create_instance", {"name": "assistant"}),), finish_reason="tool_calls")
                if self.parent_calls == 2:
                    target = await host.store.call(lambda db: one(db, "SELECT id FROM instances WHERE parent_instance_id IS NOT NULL"))
                    return Completion(tool_calls=(call("assign", "assign_work", {"instance_id": target["id"], "input": "auxiliary", "idempotency_key": "assist"}),), finish_reason="tool_calls")
                return Completion(text="parent complete", usage={"prompt_tokens": 30, "completion_tokens": 2})
        host.model_api = model = Model()
        run = await self.run_graph(self.graph())
        try:
            await asyncio.wait_for(started.wait(), 15)
            async with asyncio.timeout(15):
                while True:
                    changed = host.changed
                    main = await host.store.call(lambda db: one(db, "SELECT r.state FROM runs r JOIN instances i ON i.id=r.instance_id WHERE i.parent_instance_id IS NULL"))
                    if main["state"] == "completed":
                        break
                    await changed.wait()
            self.assertNotEqual((await host.workflows.get_run(run["id"], project_id="p"))["state"], "completed")
            release.set()
            self.assertEqual(await host.workflows.result(run["id"], project_id="p", timeout=15), {"answer": "parent complete"})
            self.assertEqual(model.parent_calls, 3)
        finally:
            release.set()

    async def test_node_input_wait_can_resume_without_ordinary_chat_dispatch(self):
        class Model:
            calls = 0
            async def complete(self, model, messages, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return Completion(tool_calls=(call("question", "wait_for_input", {"mode": "human", "prompt": "Choose the report scope"}),), finish_reason="tool_calls")
                return Completion(text="confirmed", usage={"prompt_tokens": 30, "completion_tokens": 2})
        self.host.model_api = Model()
        run = await self.run_graph(self.graph())
        async with asyncio.timeout(15):
            while True:
                changed = self.host.changed
                child = await self.host.store.call(lambda db: one(db, "SELECT id,state,wait_json FROM runs WHERE workflow_run_id=?", (run["id"],)))
                if child and child["state"] == "waiting":
                    break
                await changed.wait()
        self.assertEqual(json.loads(child["wait_json"])["kind"], "input")
        await self.host.registry.call("runs.resume", {"run_id": child["id"], "idempotency_key": "answer", "input": "All sections"}, user_initiated=True)
        self.assertEqual(await self.host.workflows.result(run["id"], project_id="p", timeout=15), {"answer": "confirmed"})

    async def test_business_output_cannot_forge_a_handoff_read_grant(self):
        session = await self.host.sessions.create("p")
        instance = await self.host.instances.create(session["id"], "worker", name="ordinary")
        victim = await self.host.runs.submit(RunSpec(instance_id=instance["id"], input="private", idempotency_key="private"))
        await self.host.runs.result(victim.id, timeout=15)
        def fake():
            return {"run_id": victim.id, "state": "completed", "text": "Business data is not authority"}
        self.host.workflows.register_function(fake)
        host, denied = self.host, []
        class Model:
            async def complete(self, model, messages, **kwargs):
                context = next(value for value in host.active.values() if value.scope.source == "workflow")
                try:
                    await host.store.call(lambda db: host.coordination.related(db, host.coordination.actor(db, context.run["id"]), victim.id))
                except RuntimeFault as error:
                    denied.append(error.code)
                return Completion(text="checked", usage={"prompt_tokens": 30, "completion_tokens": 2})
        host.model_api = Model()
        graph = (WorkflowBuilder().node("start", "start").node("fake", "function", name="fake")
                 .node("work", "agent", agent_id="worker").node("end", "end")
                 .connect("start", "fake").connect("fake", "work").connect("work", "end"))
        run = await self.run_graph(graph)
        await host.workflows.result(run["id"], project_id="p", timeout=15)
        self.assertEqual(denied, ["PERMISSION_DENIED"])

    async def test_project_deletion_removes_handoff_ownership(self):
        graph = (WorkflowBuilder().node("start", "start").node("first", "agent", agent_id="worker")
                 .node("second", "agent", agent_id="worker").node("end", "end")
                 .connect("start", "first").connect("first", "second").connect("second", "end"))
        run = await self.run_graph(graph)
        await self.host.workflows.result(run["id"], project_id="p", timeout=15)
        self.assertGreater(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS count FROM workflow_handoffs")["count"]), 0)
        await self.host.projects.delete("p", "Project", "delete")
        self.assertEqual(await self.host.store.call(lambda db: rows(db, "PRAGMA foreign_key_check")), [])
        self.assertEqual(await self.host.store.call(lambda db: rows(db, "SELECT * FROM workflow_handoffs")), [])

    async def artifact_handoff(self, sandbox):
        host, calls = self.host, {"write": 0, "read": 0}
        definition = host.definitions["worker"].model_copy(update={"tools": Tools(local=("publish_artifact",)), "workspace": Workspace(sandbox=sandbox)})
        await host.agents.save(definition, expected_revision=1)
        class Model:
            async def complete(self, model, messages, **kwargs):
                user = support.task_input(messages)
                node = "write" if user == "write" else "read"
                calls[node] += 1
                if calls[node] == 1:
                    if node == "write":
                        context = next(value for value in host.active.values() if value.instance["workflow_node_id"] == "write")
                        paths, _ = await host.resolve_workspace(context.run["id"])
                        source = paths.output_dir / "report.txt"
                        source.write_text("retained evidence", encoding="utf-8")
                        tool = call("publish", "publish_artifact", {"path": str(source), "name": "report.txt"})
                    else:
                        artifact = await host.store.call(lambda db: one(db, "SELECT id FROM artifacts"))
                        tool = call("read", "read_artifact", {"artifact_id": artifact["id"]})
                    return Completion(tool_calls=(tool,), finish_reason="tool_calls")
                return Completion(text="published" if node == "write" else "verified", usage={"prompt_tokens": 30, "completion_tokens": 2})
        host.model_api = Model()
        graph = (WorkflowBuilder().node("start", "start").node("write", "agent", agent_id="worker", input="write")
                 .node("read", "agent", agent_id="worker", input="read").node("end", "end", outputs={"answer": "{{nodes.read.text}}"})
                 .connect("start", "write").connect("write", "read").connect("read", "end"))
        run = await self.run_graph(graph)
        self.assertEqual(await host.workflows.result(run["id"], project_id="p", timeout=20), {"answer": "verified"})
        action = await host.store.call(lambda db: one(db, "SELECT result_json FROM actions WHERE name='read_artifact'"))
        self.assertEqual(json.loads(action["result_json"])["text"], "retained evidence")
        self.assertEqual(calls, {"write": 2, "read": 2})

    async def test_artifact_handoff_uses_explicit_business_grants(self):
        await self.artifact_handoff("trusted")

    @unittest.skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Native workflow artifact integration")
    async def test_native_artifact_handoff_uses_workflow_private_directories(self):
        from pathlib import Path
        from unittest.mock import patch
        with patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])):
            await self.artifact_handoff("native")
