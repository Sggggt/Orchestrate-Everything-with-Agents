"""Only the owning computer may create or manage an internal Agent."""

import asyncio
import base64
import hashlib
import os
from pathlib import Path
import secrets
from unittest import skipUnless
from unittest.mock import patch

from model_support import register_model
from test_mobile_workspace import MobileModel
from test_peer_transport import PeerCase, call

from oea import AgentDefinition, Model, RunSpec, Tools
from oea.contracts.configuration import AgentCreation
from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import rows


class PeerWorkspaceScopeTests(PeerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.b.projects.create("Project", project_id="p", visibility="shared")
        self.session = await self.b.sessions.create("p")
        self.aid, self.bid = await self.pair(self.a, self.b)
        await self.catalog(self.a, "p")
        self.model = await register_model(self.b, Model(base_url="https://example.invalid/v1", model="example"))
        self.agent = AgentDefinition(id="worker", name="Worker", project_id="p", model_ref=self.model,
                                     plugins=("agent-factory",), tools=Tools(loading="eager"),
                                     creation=AgentCreation(enabled=True, model_refs=(self.model,)))
        self.saved = await self.b.agents.save(self.agent)
        self.current = await self.enable_agent(self.b, "p", "worker")

    async def request(self, op, **params):
        return await call(self.a, "peers.request", operation=op, peer_id=self.bid, params=params,
                          idempotency_key=secrets.token_hex(16))

    async def test_legacy_management_and_workspace_operations_cannot_reactivate_bindings(self):
        old = "remote_" + secrets.token_hex(16)
        scope = dict(project_id="p", agent_id=old)
        for op in ("peers.bind", "peers.join_agent", "peers.workspace_grant", "peers.agent_wake_policy"):
            with self.subTest(operation=op), self.assertRaises(RuntimeFault):
                await call(self.a, op, peer_id=self.bid, **scope)
        await self.b.store.call(lambda db: db.execute(
            """INSERT INTO hosted_agent_bindings(peer_id,project_id,agent_id,workspace_policy_json)
               VALUES(?,'p',?,'"allow"')""", (self.aid, old)))
        attempt = dict(scope, run_id=secrets.token_hex(16), tool="apply_patch",
                       arguments={"operation": "add", "path": "blocked.txt", "content": "forbidden"})
        for op, params in (("workspace.bind", dict(scope, policy="confirm", agent_name="Copy")),
                           ("workspace.join", dict(scope, session_id=self.session["id"])),
                           ("workspace.describe", attempt), ("workspace.prepare", attempt),
                           ("workspace.invoke", attempt), ("workspace.message", attempt),
                           ("workspace.wake", attempt)):
            with self.subTest(operation=op), self.assertRaises(RuntimeFault) as denied:
                await self.a.peers.connections[self.bid].call(op, params, secrets.token_hex(16))
            self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        self.assertFalse(list(self.root.rglob("blocked.txt")))
        self.assertFalse((await call(self.b, "inbox.list"))["items"])
        self.assertEqual(await self.b.agents.get("worker"), self.saved)

    async def test_conversation_cannot_supply_configuration_or_mutate_interaction_grants(self):
        scope = dict(project_id="p", session_id=self.session["id"])
        for field, value in (("definition", {"id": "copy"}), ("model_ref", self.model),
                             ("tools", ["exec_command"]), ("workflow_id", "workflow"),
                             ("execution", {}), ("role", "manager")):
            with self.subTest(field=field), self.assertRaises(RuntimeFault):
                await self.request("instance.create", agent_id="worker", **scope, **{field: value})
        self.assertEqual((await self.b.instances.list(session_id=self.session["id"]))["items"], [])
        created = await self.request("instance.create", agent_id="worker", **scope)
        with self.assertRaises(RuntimeFault):
            await self.request("runs.submit", **scope, instance_id=created["id"], text="Run", model_ref=self.model)
        self.assertEqual(await self.b.store.call(lambda db: rows(db, "SELECT id FROM runs")), [])
        await self.b.projects.create("Other", project_id="q")
        await self.b.agents.save(AgentDefinition(id="other", name="Other", project_id="q"))
        for ids in (["worker", "worker"], ["other"]):
            with self.subTest(ids=ids), self.assertRaises(RuntimeFault):
                await self.share(self.b, "p", agent_access=[dict(agent_id=i, allow_chat=True) for i in ids])
        self.assertEqual(await call(self.b, "peers.sharing", project_id="p"), self.current)
        changed = await self.share(self.b, "p", approval=False)
        self.assertEqual(changed["agents"], self.current["agents"])
        with self.assertRaises(RuntimeFault) as stale:
            await call(self.b, "peers.set_sharing", project_id="p", visibility="shared", share_scope="all_peers",
                       peer_ids=[], approval_required=True, expected_revision=self.current["revision"], agent_access=[])
        self.assertEqual(stale.exception.code, "REVISION_CONFLICT")

    async def test_private_run_cannot_invoke_the_host_agent_factory(self):
        model = self.b.model_api = MobileModel()
        model.release.clear()
        scope = dict(project_id="p", session_id=self.session["id"])
        instance = await self.request("instance.create", agent_id="worker", **scope)
        child = AgentDefinition(id="child", name="Child", project_id="p", model_ref=self.model)
        args = {"definition": child.model_dump(mode="json")}
        remote = await self.request("runs.submit", **scope, instance_id=instance["id"], text="Review")
        try:
            await asyncio.wait_for(model.started.wait(), 10)
            self.assertNotIn("create_agent", self.b.active[remote["id"]].tool_names())
            with self.assertRaises(RuntimeFault) as denied:
                await self.b.tools.invoke(remote["id"], "create_agent", args, "blocked")
            self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
            self.assertNotIn("child", self.b.definitions)
        finally:
            model.release.set()
        await self.b.runs.result(remote["id"], timeout=15)
        model.release.clear()
        model.started.clear()
        local = await self.b.instances.create(self.session["id"], "worker", name="Host")
        run = await self.b.runs.submit(RunSpec(instance_id=local["id"], input="Start", idempotency_key="local"))
        try:
            await asyncio.wait_for(model.started.wait(), 10)
            accepted = await self.b.tools.invoke(run.id, "create_agent", args, "create")
            self.assertEqual(accepted.get("agent_id"), "child", accepted)
        finally:
            model.release.set()
        await self.b.runs.result(run.id, timeout=15)
        self.assertEqual([entry["id"] for entry in (await self.request("agents.list", project_id="p"))["items"]],
                         ["worker"])

    @skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Requires the matching native sandbox")
    async def test_only_the_requesting_peer_can_download_a_published_file(self):
        self.enterContext(patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])))
        worker = self.agent.model_copy(update={"tools": Tools(local=("publish_artifact",), loading="eager")})
        await self.b.agents.save(worker, expected_revision=self.saved["revision"])
        model = self.b.model_api = MobileModel()
        model.release.clear()
        scope = dict(project_id="p", session_id=self.session["id"])
        instance = await self.request("instance.create", agent_id="worker", **scope)
        thread = dict(scope, instance_id=instance["id"])
        run = await self.request("runs.submit", **thread, text="Export")
        payload = secrets.token_bytes(200 * 1024)
        try:
            await asyncio.wait_for(model.started.wait(), 10)
            paths, _ = await self.b.resolve_workspace(run["id"])
            file = paths.output_dir / "report.bin"
            file.write_bytes(payload)
            saved = await self.b.tools.invoke(run["id"], "publish_artifact", {"path": str(file)}, "publish")
            self.assertIn("artifact", saved)
        finally:
            model.release.set()
        await self.b.runs.result(run["id"], timeout=15)
        history = await self.request("instances.history", **thread)
        artifact, = history["artifacts"]
        self.assertEqual(artifact["id"], saved["artifact"]["id"])
        self.assertNotIn("path", artifact)
        params = dict(thread, artifact_id=artifact["id"])
        first = await self.request("artifacts.read", **params, offset=0)
        self.assertEqual(first["next_offset"], 192 * 1024)
        last = await self.request("artifacts.read", **params, offset=first["next_offset"])
        self.assertIsNone(last["next_offset"])
        self.assertEqual(base64.b64decode(first["data"]) + base64.b64decode(last["data"]), payload)
        self.assertEqual(last["sha256"], hashlib.sha256(payload).hexdigest())
        other = await self.open_host("other")
        await self.pair(other, self.b)
        with self.assertRaises(RuntimeFault):
            await call(other, "peers.request", peer_id=self.bid, operation="artifacts.read", params=params)
        await self.enable_agent(self.b, "p", "worker", chat=False, mentions=True)
        with self.assertRaises(RuntimeFault):
            await self.request("artifacts.read", **params, offset=0)
