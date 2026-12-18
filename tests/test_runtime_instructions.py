"""Host rules follow effective tool, role, workspace and node configuration."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from model_support import register_model
from test_manager import ModelFixture
from oea import AgentDefinition, Instructions, Model, RunSpec, Tools, Workspace
from oea.contracts.configuration import CapabilityUse, UsePolicy
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.runtime.instructions import TOOL_RULES
from oea.runtime.scopes import node_scope


class ConfiguredInstructionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-configured-instructions-")
        self.model = ModelFixture()
        self.model.release.clear()
        self.host = await Host(Path(self.temporary.name), model_api=self.model, allow_commands=True).__aenter__()
        await self.host.projects.create("Project", project_id="p")
        reference = await register_model(self.host, Model(base_url="https://example.invalid/v1", model="fixture"))
        await self.host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p", model_ref=reference,
            instructions=Instructions(system="Edit the requested document."), tools=Tools(local=("exec_command", "apply_patch")),
            workspace=Workspace(sandbox="trusted")))
        session = await self.host.sessions.create("p")
        self.instance = await self.host.instances.create(session["id"], "worker")

    async def asyncTearDown(self):
        self.model.release.set()
        await self.host.aclose()
        self.temporary.cleanup()

    async def context(self, policy=None):
        run = await self.host.runs.submit(RunSpec(instance_id=self.instance["id"], input="Inspect current permissions",
            idempotency_key="work", **({"policy": policy} if policy is not None else {})))
        await asyncio.wait_for(self.model.started.wait(), 10)
        return self.host.active[run.id]

    async def test_effective_tool_revocation_removes_host_rules_without_editing_duties(self):
        context = await self.context()
        first = await context.instructions()
        self.assertIn("exec_command runs commands", first)
        self.assertIn(TOOL_RULES["apply_patch"], first)
        boundary = next(message["content"] for message in context.instruction_facts if message["role"] == "user"
                        and message["content"].startswith("Configured execution boundary: "))
        self.assertIn('"sandbox":"trusted"', boundary)
        self.assertNotIn("Configured execution boundary", first)
        saved = await self.host.agents.get("worker")
        await self.host.agents.save(AgentDefinition.model_validate(saved["definition"]).model_copy(update={"tools": Tools()}),
            expected_revision=saved["revision"])
        second = await context.instructions()
        self.assertNotIn("exec_command runs commands", second)
        self.assertNotIn(TOOL_RULES["apply_patch"], second)
        self.assertNotIn("Configured execution boundary", second)
        self.assertFalse(any(message["content"].startswith("Configured execution boundary: ") for message in context.instruction_facts))
        self.assertIn("Edit the requested document.", second)
        self.assertIn("OEA platform rules are fixed by the host", second)

    async def test_run_policy_loads_only_granted_rules(self):
        context = await self.context(UsePolicy(tools=CapabilityUse(allowed=("read_context",))))
        text = await context.instructions()
        self.assertIn("read_context reads", text)
        self.assertNotIn("reply_to", text)
        self.assertNotIn("exec_command runs commands", text)
        self.assertNotIn("Configured Skills", text)
        self.assertNotIn("tool_guide discovers", text)

    async def test_reports_use_messaging_by_default(self):
        context = await self.context()
        self.assertIn("send_message", context.tool_names())
        self.assertNotIn("report_issue", context.tool_names())

    async def test_report_only_policy_never_grants_directed_messaging(self):
        context = await self.context(UsePolicy(tools=CapabilityUse(allowed=("report_issue",))))
        self.assertNotIn("send_message", context.tool_names())
        self.assertIn("report_issue", context.tool_names())
        run_id = context.run["id"]
        with self.assertRaises(RuntimeFault):
            await self.host.authorize(run_id, "send_message")
        receipt = await self.host.tools.invoke(run_id, "report_issue",
            {"content": "Configuration unavailable", "idempotency_key": "issue"}, "issue")
        self.assertEqual(receipt["deliveries"], [])
        boards = await self.host.boards.list("p", session_id=self.instance["session_id"])
        self.assertIn(receipt["board_id"], [row["id"] for row in boards["items"] if row["scope"] == "session"])

    async def test_tool_free_node_keeps_general_rules_and_duties(self):
        context = await self.context()
        token = node_scope.set({"run_id": context.run["id"], "tools": False, "policy": context.policy})
        try:
            text = await context.instructions()
        finally:
            node_scope.reset(token)
        self.assertIn("OEA platform rules are fixed by the host", text)
        self.assertIn("Edit the requested document.", text)
        self.assertNotIn("exec_command runs commands", text)
        self.assertNotIn("reply_to", text)
        self.assertNotIn("Coordination identity", text)
