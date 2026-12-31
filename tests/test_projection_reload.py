"""Changes authorized by the project owner apply to an existing projected thread."""

import asyncio
import json
import secrets
import sys
import unittest

from oea import MCPServer, SkillSource
from oea.contracts.configuration import ProjectWorkspace
from oea.contracts.errors import RuntimeFault
from oea.mcp.upstream import alias
from oea.peer.provider_session import bind_names
from oea.plugins.service import NAMESPACE, PLUGIN_SCHEMA
from projection_support import install_conversation_peer
from test_peer_transport import PeerCase, call, eventually
from test_upstream_mcp import SERVER


def key():
    return secrets.token_hex(16)


class WorkspaceEditTests(PeerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        install_conversation_peer(self, self.a)
        self.aid, self.bid = await self.pair(self.a, self.b)
        await call(self.a, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                   allow_settings=True, share_scope="selected_peers", peer_ids=[self.bid])
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])
        self.folder = self.root / "work"
        self.folder.mkdir()
        await self.b.projects.create("Demo", project_id="p", folder=self.folder,
                                     workspace=ProjectWorkspace(network="allow", write_scope="project"))
        self.session = (await self.b.sessions.create("p"))["id"]
        self.skill = self.root / "instructions"
        self.skill.mkdir()
        (self.skill / "SKILL.md").write_text("First revision", encoding="utf-8")
        await self.b.skills.register(SkillSource(id="review", project_id="p", path=self.skill))

    async def create(self, **options):
        self.link = (await call(self.b, "peers.project_provider", provider_id="codex", peer_id=self.aid,
                                project_id="p", session_id=self.session, idempotency_key=key(),
                                workspace=dict(network=True, write=True, **options)))["id"]
        self.worker, = self.a.peers.projections.workers.values()

    async def view(self):
        return await call(self.b, "peers.provider_workspace", link_id=self.link, project_id="p")

    async def action(self, action, *, intent=None, **params):
        return await call(self.b, "peers.provider_action", link_id=self.link, action=action,
                          idempotency_key=intent or key(), params=params)

    async def update(self, view, *, intent=None, **values):
        selection = dict(plugins=[], mcp_servers=[], skills=[], required=[]) | values
        return await self.action("update_workspace", intent=intent, workspace=selection,
                                 expected_revision=view["workspace_revision"])

    async def test_live_reload_preserves_history_and_rejects_stale_consent(self):
        await self.create()
        before = await self.view()
        with self.assertRaises(RuntimeFault):
            await call(self.b, "peers.provider_workspace", link_id=self.link, project_id="foreign")
        with self.assertRaises(RuntimeFault):
            await self.update(before, commands=True)
        with self.assertRaises(RuntimeFault):
            await self.a.peers.connections[self.bid].call("provider.update_workspace",
                {"dir_token": self.worker.worker, "workspace": before["workspace"]}, key())
        thread, rpc = self.worker.thread_id, self.worker.rpc
        await self.action("send", text=json.dumps({"action": "catalog"}))
        prior = (await self.action("history"))["items"]
        selected = dict(skills=["review"], required=["review"])
        first = key()
        result = await self.update(before, intent=first, **selected)
        self.assertEqual(result, await self.update(before, intent=first, **selected))
        with self.assertRaises(RuntimeFault) as conflict:
            await self.update(before, intent=first)
        self.assertEqual(conflict.exception.code, "IDEMPOTENCY_CONFLICT")
        with self.assertRaises(RuntimeFault) as conflict:
            await self.update(before)
        self.assertEqual(conflict.exception.code, "REVISION_CONFLICT")
        text = json.dumps([{"action": "environment"}, {"action": "skill", "skill_id": "review"}])
        submission = key()
        sent = await self.action("send", intent=submission, text=text)
        self.assertEqual(sent["workspace_reload"], "live")
        self.assertEqual(sent, await self.action("send", intent=submission, text=text))
        self.assertIs(self.worker.rpc, rpc)
        self.assertEqual(self.worker.thread_id, thread)
        history = (await self.action("history"))["items"]
        self.assertEqual(history[:-2], prior)
        env, body = json.loads(history[-1]["text"])
        self.assertEqual(env["required_skills"], ["review"])
        self.assertEqual(body["text"], "First revision")
        viewed = await self.view()
        (self.skill / "SKILL.md").write_text("New revision", encoding="utf-8")
        await self.b.skills.refresh("review", "p", 1)
        with self.assertRaises(RuntimeFault) as conflict:
            await self.update(viewed, **selected)
        self.assertEqual(conflict.exception.code, "REVISION_CONFLICT")
        updated = await self.view()
        self.assertEqual(updated["stale"]["skills"], ["review"])
        with self.assertRaises(RuntimeFault):
            await self.action("send", text=text)
        await self.update(updated, **selected)
        self.assertEqual((await self.action("send", text=text))["workspace_reload"], "live")
        self.assertEqual(json.loads((await self.action("history"))["items"][-1]["text"])[1]["text"], "New revision")
        self.assertNotIn("workspace_reload", await self.action("send", text=text))

    async def test_resume_rotates_transport_and_restores_the_exact_thread_and_latest_catalog(self):
        await self.create()
        old, thread, route = self.worker.rpc, self.worker.thread_id, self.worker.projection
        self.worker.workspace["reload"] = False
        await self.update(await self.view(), skills=["review"])
        result = await self.action("send", text=json.dumps({"action": "environment"}))
        self.assertEqual(result["workspace_reload"], "resumed")
        self.assertIsNot(self.worker.rpc, old)
        self.assertTrue(old.reader.done())
        self.assertNotIn(route, self.a.peers.projections.routes)
        self.assertEqual(self.worker.thread_id, thread)
        self.assertIn("load_skill", {item["name"] for item in self.worker.workspace["environment"]["tools"]})
        await self.action("logout")
        # A session created before editable catalogs has only the saved creation-time environment.
        await self.a.store.call(lambda db: db.execute("""UPDATE hosted_provider_projections SET workspace_json=
            json_remove(workspace_json,'$.catalog_revision','$.reload') WHERE dir_token=?""",
            (self.worker.worker,)), transaction=True)
        await self.update(await self.view())
        await self.action("resume")
        restored, = self.a.peers.projections.workers.values()
        self.assertEqual(restored.thread_id, thread)
        self.assertNotIn("load_skill", {item["name"] for item in restored.workspace["environment"]["tools"]})

    async def test_concurrent_editors_cannot_replace_an_intervening_grant(self):
        await self.create()
        view = await self.view()
        outcomes = await asyncio.gather(self.update(view, skills=["review"]),
                                        self.update(view, skills=["review"], required=["review"]),
                                        return_exceptions=True)
        accepted, = [outcome for outcome in outcomes if isinstance(outcome, dict)]
        rejected, = [outcome for outcome in outcomes if isinstance(outcome, RuntimeFault)]
        self.assertEqual(rejected.code, "REVISION_CONFLICT")
        self.assertEqual((await self.view())["workspace"], accepted["workspace"])

    async def test_revoke_cancels_only_affected_approvals_and_regrant_waits_for_next_turn(self):
        script = self.root / "service.py"
        script.write_text(SERVER, encoding="utf-8")
        for name in ("one", "two"):
            await self.b.mcp.save(MCPServer(id=name, command=(sys.executable, "-B", str(script)), allowed_tools=("echo",)))
            await self.b.mcp.discover(name)
        plugin = self.root / "package"
        plugin.mkdir()
        manifest = {"$schema": PLUGIN_SCHEMA, "name": "example", "extensions": {NAMESPACE: {"mcp_refs": ["one"]}}}
        (plugin / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        installed = (await self.b.plugins.install(str(plugin), "install"))["id"]
        selected = dict(plugins=[installed], mcp_servers=["two"])
        await self.create(**selected)
        controls = await self.action("controls")
        await self.action("configure", changes={"permission": "workspace-write"}, expected_revision=controls["revision"])
        await self.action("send", text="start")
        turn = self.worker.work_turn
        async def invoke(**request):
            return await self.a.peers.projections.workspace_call(self.worker, turn, request)
        async def pending(count):
            return await eventually(lambda: call(self.b, "inbox.list", kind="workspace", status="pending"),
                                    lambda page: len(page["items"]) == count)
        calls = []
        try:
            for name in ("one", "two"):
                calls.append(asyncio.create_task(invoke(action="invoke", action_id=name, tool=alias(name, "echo", 1),
                                                        arguments={"value": 1})))
                await pending(len(calls))
            await self.update(await self.view(), mcp_servers=["two"], skills=["review"])
            with self.assertRaises(RuntimeFault):
                await asyncio.wait_for(calls[0], 5)
            item, = (await pending(1))["items"]
            self.assertFalse(calls[1].done())
            await self.update(await self.view(), skills=["review"], **selected)
            with self.assertRaises(RuntimeFault):
                await invoke(action="skill", skill_id="review")
            with self.assertRaises(RuntimeFault):
                await invoke(action="invoke", action_id="again", tool=alias("one", "echo", 1), arguments={"value": 2})
            await call(self.b, "inbox.resolve", request_id=item["id"], approve=True)
            self.assertEqual((await asyncio.wait_for(calls[1], 10))["state"], "completed")
        finally:
            await self.action("stop")
            await asyncio.gather(*calls, return_exceptions=True)
        await self.action("send", text=json.dumps([{"action": "skill", "skill_id": "review"}, {"action": "catalog"}]))
        skill, catalog = json.loads((await self.action("history"))["items"][-1]["text"])
        self.assertEqual(skill["text"], "First revision")
        self.assertIn(alias("one", "echo", 1), {item["id"] for item in catalog["items"]})


class NameContinuityTests(unittest.TestCase):
    def test_replacement_cannot_claim_a_previous_web_name(self):
        binding = {}
        for service in ("first", "second"):
            item = dict(name=service + "__web_search", upstream_name="web_search", id=service, service=service)
            bind_names([item], binding)
            self.assertEqual(bool(item.get("qualified")), service == "second")
