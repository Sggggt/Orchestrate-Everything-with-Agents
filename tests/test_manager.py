"""Fixed management capabilities, instance eligibility and explicit addressing."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from model_support import register_model
from oea import AgentDefinition, Completion, Instructions, Manager, MessageSpec, Model, RunSpec, Tools, Workspace
from oea.contracts.configuration import AgentCreation, ArchitectureBinding, Execution, manager_snapshot
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host


class ModelFixture:
    def __init__(self):
        self.started, self.release = asyncio.Event(), asyncio.Event()
        self.release.set()
        self.requests = []

    async def complete(self, model, messages, **kwargs):
        self.requests.append((messages, kwargs.get("tools", [])))
        self.started.set()
        await self.release.wait()
        return Completion(text="Complete result", usage={"prompt_tokens": 50, "completion_tokens": 5})


class ManagerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-manager-")
        self.root = Path(self.temporary.name)
        self.model = ModelFixture()
        self.host = await Host(self.root / "state", model_api=self.model).__aenter__()
        await self.host.projects.create("Project", project_id="p")
        reference = await register_model(self.host, Model(base_url="https://example.invalid/v1", model="fixture"))
        await self.host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p", model_ref=reference,
            manager=Manager(instructions=Instructions(system="Review the department's results.")),
            tools=Tools(local=("exec_command",)), plugins=("agent-factory",), creation=AgentCreation(enabled=True),
            workspace=Workspace(sandbox="trusted")))
        self.session = await self.host.sessions.create("p")
        self.board = next(item["id"] for item in (await self.host.boards.list("p", session_id=self.session["id"]))["items"] if item["scope"] == "session")

    async def asyncTearDown(self):
        self.model.release.set()
        await self.host.aclose()
        self.temporary.cleanup()

    async def ordinary(self, name):
        return await self.host.instances.create(self.session["id"], "worker", name=name)

    async def collaborative(self):
        self.session = await self.host.sessions.set_mode(self.session["id"], "collaborative", self.session["epoch"])

    async def manager(self):
        await self.ordinary("first")
        await self.ordinary("second")
        await self.collaborative()
        return await self.host.instances.create(self.session["id"], "worker", name="manager", role="manager")

    async def active(self, instance, key="work"):
        self.model.started.clear()
        self.model.release.clear()
        handle = await self.host.runs.submit(RunSpec(instance_id=instance["id"], input="Review accepted work", idempotency_key=key))
        await asyncio.wait_for(self.model.started.wait(), 10)
        return handle

    async def test_first_manager_requires_two_business_instances_and_is_unique(self):
        await self.collaborative()
        await self.ordinary("first")
        probe = await self.host.agents.probe("worker", self.session["id"], "probe")
        await self.host.runs.result(probe.id, timeout=10)
        with self.assertRaises(RuntimeFault) as error:
            await self.host.instances.create(self.session["id"], "worker", name="manager", role="manager")
        self.assertEqual(error.exception.code, "MANAGER_REQUIRES_INSTANCES")
        second = await self.ordinary("second")
        manager = await self.host.instances.create(self.session["id"], "worker", name="manager", role="manager")
        self.assertEqual((await self.host.instances.create(self.session["id"], "worker", name="manager", role="manager"))["id"], manager["id"])
        with self.assertRaises(RuntimeFault) as error:
            await self.host.instances.create(self.session["id"], "worker", name="another-manager", role="manager")
        self.assertEqual(error.exception.code, "MANAGER_EXISTS")
        await self.host.instances.remove(second["id"], "p")
        run = await self.host.runs.submit(RunSpec(instance_id=manager["id"], input="Manage remaining work", idempotency_key="retained"))
        self.assertEqual((await self.host.runs.result(run.id, timeout=10)).text, "Complete result")
        self.assertEqual(len((await self.host.instances.list(self.session["id"]))["items"]), 2)

    async def test_fixed_graph_tools_and_instructions_and_busy_mode_guard(self):
        manager = await self.manager()
        run = await self.active(manager)
        context = self.host.active[run.id]
        self.assertEqual(context.definition.execution.graph, "manager")
        self.assertEqual(context.definition.plugins, ())
        self.assertFalse(context.definition.creation.enabled)
        for name in ("exec_command", "apply_patch", "create_agent", "read_skill"):
            self.assertNotIn(name, context.tool_names())
            with self.assertRaises(RuntimeFault):
                await self.host.authorize(run.id, name)
        instructions = self.model.requests[-1][0][0]["content"]
        self.assertLess(instructions.index("OEA platform rules"), instructions.index("Review the department"))
        self.assertIn("reply_to", instructions)
        self.assertIn("Text @ and reply_to alone never notify", instructions)
        with self.assertRaises(RuntimeFault) as error:
            await self.host.sessions.set_mode(self.session["id"], "direct", self.session["epoch"])
        self.assertEqual(error.exception.code, "MANAGER_BUSY")
        self.model.release.set()
        await self.host.runs.result(run.id, timeout=10)
        self.session = await self.host.sessions.set_mode(self.session["id"], "direct", self.session["epoch"])
        with self.assertRaises(RuntimeFault):
            await self.host.runs.submit(RunSpec(instance_id=manager["id"], input="Unavailable", idempotency_key="direct"))

    async def test_agent_address_only_targets_manager_and_reply_requires_recipient(self):
        first = await self.ordinary("first")
        await self.collaborative()
        def message(key, **options):
            return MessageSpec(board_id=self.board, content="@worker Review result", notify_only=True, idempotency_key=key, **options)
        missing = await self.host.messages.send(message("no-manager", agent_mentions=("worker",)))
        self.assertEqual(missing["deliveries"], [])
        self.assertTrue(missing["issues"])
        await self.ordinary("second")
        manager = await self.host.instances.create(self.session["id"], "worker", name="manager", role="manager")
        original = await self.host.messages.send(message("original"))
        linked = await self.host.messages.send(message("linked", reply_to=original["id"]))
        self.assertEqual(linked["deliveries"], [])
        directed = await self.host.messages.send(message("directed", reply_to=original["id"], agent_mentions=("worker",), mentions=(first["id"],)))
        self.assertEqual({row["instance_id"] for row in directed["deliveries"]}, {manager["id"], first["id"]})
        self.assertEqual(directed["reply_to"], original["id"])
        self.assertEqual(directed["issues"], [])

    async def test_manager_reads_other_roots_without_gaining_cancellation(self):
        manager = await self.manager()
        worker = (await self.host.instances.list(self.session["id"]))["items"][0]
        child = await self.active(worker, "ordinary-root")
        source = self.host.active[child.id]
        reference = await self.host.contexts.source(source.run, source.instance, "Complete evidence", "delivery")
        self.model.release.set()
        await self.host.runs.result(child.id, timeout=10)
        run = await self.active(manager, "manager-root")
        def inspect(db):
            actor = self.host.coordination.actor(db, run.id)
            return self.host.coordination.related(db, actor, child.id)
        self.assertEqual((await self.host.store.call(inspect))["id"], child.id)
        context = self.host.active[run.id]
        self.assertEqual((await self.host.contexts.read(context.run, context.instance, reference))["text"], "Complete evidence")
        with self.assertRaises(RuntimeFault):
            await self.host.store.call(lambda db: self.host.coordination.related(db, self.host.coordination.actor(db, run.id), child.id, cancel=True))

    async def test_management_context_refreshes_roster_without_copying_worker_history(self):
        manager = await self.manager()
        workers = (await self.host.instances.list(self.session["id"]))["items"][:2]
        child = await self.active(workers[0], "independent-work")
        worker_context = self.host.active[child.id]
        await self.host.contexts.append(worker_context.run, worker_context.instance,
            {"role": "assistant", "content": "Private worker tool trace"}, "private-trace")
        self.model.release.set()
        await self.host.runs.result(child.id, timeout=10)
        run = await self.active(manager, "management-context")
        context = self.host.active[run.id]
        messages = self.model.requests[-1][0]
        cost = next(message["content"] for message in reversed(messages) if message["role"] == "user"
                    and message.get("content", "").startswith("Current shared cost boundary: "))
        self.assertIn("remaining_output_tokens", cost)
        self.assertNotIn("Current shared cost boundary", messages[0]["content"])
        self.assertNotIn("Private worker tool trace", json.dumps(messages))
        roster = json.loads(next(message["content"] for message in reversed(messages) if message["role"] == "user"
                                and message.get("content", "").startswith("Current managed-instance state ")).split("\n", 1)[1])
        self.assertEqual({item["instance_id"] for item in roster["ordinary_instances"]}, {item["id"] for item in workers})
        self.assertEqual(roster["ordinary_instances"][0]["run_id"], child.id)
        self.assertEqual(roster["ordinary_instances"][0]["state"], "completed")
        await self.host.instances.remove(workers[1]["id"], "p")
        refreshed = json.loads((await context.management_observations())[0]["content"].split("\n", 1)[1])
        self.assertEqual(len(refreshed["ordinary_instances"]), 1)
        history = await self.host.contexts.history(manager["id"])
        self.assertNotIn("Current managed-instance state", json.dumps(history))

    async def test_manager_business_configuration_and_architecture_overrides_rejected(self):
        self.assertIsNone(AgentDefinition(id="single", name="Single").manager)
        for field in ("tools", "skills", "workspace", "execution"):
            with self.assertRaises(ValidationError):
                Manager(**{field: {}})
        definition = self.host.definitions["worker"]
        projected = manager_snapshot(definition.model_copy(update={"execution": Execution(graph="ordinary-custom")}))
        self.assertEqual(projected.execution.graph, "manager")
        with self.assertRaises(RuntimeFault) as error:
            await self.host.architectures.bind("worker", "p", ArchitectureBinding(architecture_id="unused", version=1), 1, role="manager")
        self.assertEqual(error.exception.code, "MANAGER_ARCHITECTURE_FIXED")
