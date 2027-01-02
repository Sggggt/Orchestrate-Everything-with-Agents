"""Workspace actions cross the real device channel with a deterministic adapter."""

import asyncio
import base64
from dataclasses import replace
import json
import os
import secrets
import socket
import unittest
from pathlib import Path
from unittest.mock import patch

from oea.contracts.configuration import ProjectWorkspace
from oea.contracts.errors import RuntimeFault
from oea.peer.client import Connection
from oea.plugins.providers.projection import mcp_server
from oea.storage.persistence import one
from projection_support import install_projection
from test_peer_transport import PeerCase, call, eventually


@unittest.skipUnless(os.getenv("OEA_TEST_NATIVE_COMPONENT"), "Requires a built native execution component")
class ProjectWorkspaceTests(PeerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])))
        self.folder = self.root / "work"
        self.folder.mkdir()
        self.fixture = install_projection(self, self.b)
        self.aid, self.bid = await self.pair(self.a, self.b)
        settings = ProjectWorkspace(write_scope="project", network="deny", environment={"BUILD_MODE": "local-only"})
        await self.a.projects.create("Example", project_id="p", folder=self.folder, workspace=settings)
        self.session = (await self.a.sessions.create("p"))["id"]
        await call(self.b, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                   allow_settings=True, share_scope="selected_peers", peer_ids=[self.aid])
        await eventually(lambda: call(self.a, "peers.catalog"), lambda data: bool(data["providers"]))
        self.link = await call(self.a, "peers.project_provider", peer_id=self.bid, provider_id="codex",
                               project_id="p", session_id=self.session, idempotency_key=secrets.token_hex(16),
                               workspace={"write": True})

    async def action(self, action, **params):
        return await call(self.a, "peers.provider_action", action=action, link_id=self.link["id"],
                          params=params, idempotency_key=secrets.token_hex(16))

    async def submit(self, request):
        await self.action("send", text=json.dumps(request))
        page = await self.action("history")
        return json.loads(page["items"][-1]["text"])

    async def test_private_project_file_and_receipt(self):
        self.assertFalse((await call(self.b, "peers.catalog"))["items"])
        environment = await self.submit({"action": "environment"})
        self.assertEqual(environment["project_dir"], str(self.folder))
        self.assertNotIn("local-only", json.dumps(environment))
        self.assertEqual(environment["network"], "deny")
        self.assertFalse(environment["commands"])
        path = self.folder / "sample.txt"
        add = {"action": "invoke", "tool": "apply_patch", "action_id": "save",
               "arguments": {"operation": "add", "path": str(path), "content": "original"}}
        self.assertEqual((await self.submit(add))["error"], "PERMISSION_DENIED")
        self.assertFalse(path.exists())
        current = await self.action("controls")
        await self.action("configure", changes={"permission": "workspace-write", "review": "never"},
                          expected_revision=current["revision"])
        with self.assertRaises(RuntimeFault) as error:
            await self.action("configure", changes={"model": "advanced"}, expected_revision=current["revision"])
        self.assertEqual(error.exception.code, "REVISION_CONFLICT")
        changed = dict(add, arguments=dict(add["arguments"], content="changed"))
        first, replay, conflict = await self.submit([add, add, changed])
        self.assertEqual(first, replay)
        self.assertEqual(conflict["error"], "IDEMPOTENCY_CONFLICT")
        self.assertEqual(path.read_text(), "original")
        self.assertFalse((next(iter(self.b.peers.projections.workers.values())).directory / path.name).exists())

    async def lose_setting_reply(self, **changes):
        current = await self.action("controls")
        writable = await self.action("configure", changes={"permission": "workspace-write", "review": "never"},
                                     expected_revision=current["revision"])
        original = Connection.call

        async def lose_reply(conn, op, params, key=None):
            result = await original(conn, op, params, key)
            if op == "provider.configure":
                raise RuntimeFault("UNCERTAIN", "Reply lost after the native setting changed")
            return result

        with patch.object(Connection, "call", lose_reply), self.assertRaises(RuntimeFault) as error:
            await self.action("configure", changes=changes, expected_revision=writable["revision"])
        self.assertEqual(error.exception.code, "UNCERTAIN")

    async def test_group_mention_after_lost_review_change_cannot_start_unreviewed_work(self):
        await self.action("join")
        await self.lose_setting_reply(review="ask")
        worker, = self.b.peers.projections.workers.values()
        scope = dict(project_id="p", session_id=self.session)
        board = next(row["id"] for row in (await self.a.boards.list(**scope))["items"] if row["scope"] == "session")
        member, = (await self.a.members.list(**scope))["items"]
        with patch.object(worker, "call", wraps=worker.call) as transmit:
            sent = await call(self.a, "messages.send", spec={"board_id": board, "content": "Review",
                "idempotency_key": "group", "external_mentions": [member["id"]]})
            self.assertEqual([item["reason"] for item in sent["issues"]], ["NOT_DELIVERED"])
            self.assertNotIn("wake", [request.args[0] for request in transmit.await_args_list])
        write = dict(action="invoke", tool="apply_patch", action_id="review",
                     arguments=dict(operation="add", path="reviewed", content="new"))
        task = asyncio.create_task(self.submit(write))
        try:
            inbox = await eventually(lambda: call(self.a, "inbox.list", kind="workspace", status="pending"),
                                     lambda page: page["items"])
            item, = inbox["items"]
            self.assertFalse((self.folder / "reviewed").exists())
            await call(self.a, "inbox.resolve", request_id=item["id"], approve=True)
            await task
            self.assertEqual((self.folder / "reviewed").read_text(), "new")
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_lost_permission_change_cannot_use_the_last_writable_policy(self):
        await self.lose_setting_reply(permission="read-only")
        request = {"action": "invoke", "tool": "apply_patch", "action_id": "save",
                   "arguments": {"operation": "add", "path": "protected", "content": "new"}}
        intent = dict(link_id=self.link["id"], action="send", params={"text": json.dumps(request)},
                      idempotency_key=secrets.token_hex(16))
        with self.assertRaises(RuntimeFault) as conflict:
            await call(self.a, "peers.provider_action", **intent)
        self.assertEqual(conflict.exception.code, "REVISION_CONFLICT")
        self.assertFalse((self.folder / "protected").exists())
        self.assertEqual((await call(self.a, "peers.provider_action", **intent))["status"], "delivered")
        result = json.loads((await self.action("history"))["items"][-1]["text"])
        self.assertEqual(result["error"], "PERMISSION_DENIED")
        self.assertFalse((self.folder / "protected").exists())

    async def test_finished_turn_allows_receipt_lookup_but_not_execution_or_late_startup(self):
        worker, = self.b.peers.projections.workers.values()
        path = self.folder / "existing.txt"
        path.write_text("before")
        request = {"action": "invoke", "tool": "edit_file", "action_id": "original",
                   "arguments": {"operation": "read", "path": str(path)}}
        turn = secrets.token_hex(16)
        await call(self.a, "peers.provider_action", link_id=self.link["id"], action="send",
                   params={"text": json.dumps(request)}, idempotency_key=turn)
        async def state():
            return await self.a.store.call(lambda db: one(db,
                "SELECT state FROM provider_work_turns WHERE turn_id=?", (turn,)))
        await eventually(state, lambda value: value["state"] == "finished")
        path.write_text("after")
        scope = dict(dir_token=worker.worker, turn_id=turn, action_id=request["action_id"])
        conn = self.b.peers.connections[self.aid]
        prior = await conn.call("provider.work_result", scope)
        self.assertEqual(prior["text"], "before")
        with self.assertRaises(RuntimeFault):
            await conn.call("provider.work_invoke", dict(scope, tool=request["tool"], arguments=request["arguments"]))
        with self.assertRaises(RuntimeFault):
            await conn.call("provider.work_inspect", dict(dir_token=worker.worker, turn_id=None,
                            operation="read", path=str(path)))

    async def test_workspace_stdio_is_independent_of_group_membership(self):
        import uvicorn
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from oea.web.app import create_app

        self.assertFalse(self.link["joined"])
        worker, = self.b.peers.projections.workers.values()
        path = self.folder / "read.txt"
        path.write_text("project result")
        listener = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        app = create_app(host=self.b, client_url="http://127.0.0.1:" + str(listener.getsockname()[1]))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, proxy_headers=False))
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await eventually(lambda: asyncio.sleep(0, result=server.started), bool)
            with patch.dict(os.environ, OEA_PROJECTED_PROVIDER=worker.projection, OEA_PROJECTED_DATA_DIR=str(self.b.root)):
                endpoint = mcp_server(worker.provider, workspace=True)
            params = StdioServerParameters(command=endpoint["command"], args=endpoint["args"],
                env={row["name"]: row["value"] for row in endpoint["env"]})
            async with stdio_client(params) as channels, ClientSession(*channels) as session:
                await session.initialize()
                names = {tool.name for tool in (await session.list_tools()).tools}
                self.assertIn("edit_file", names)
                self.assertFalse(names & {"platform_call", "platform_guide", "exec_command"})
                read = {"operation": "read", "path": str(path)}
                self.assertTrue((await session.call_tool("edit_file", read)).isError)
                await self.action("send", text="start")
                result = await session.call_tool("edit_file", read)
                self.assertFalse(result.isError, result)
                self.assertEqual(json.loads(result.content[0].text)["text"], "project result")
                from PIL import Image
                picture = self.folder / "picture.png"
                Image.new("RGB", (12, 10), "green").save(picture)
                viewed = await session.call_tool("view_image", {"path": picture.name})
                self.assertFalse(viewed.isError, viewed)
                self.assertEqual(viewed.content[0].mimeType, "image/png")
                self.assertEqual(base64.b64decode(viewed.content[0].data), picture.read_bytes())
                self.assertTrue((await session.call_tool("view_image", {"artifact_id": "unassigned"})).isError)
                await self.action("stop")
                self.assertTrue((await session.call_tool("edit_file", read)).isError)
        finally:
            server.should_exit = True
            await asyncio.wait_for(serving, 10)

    async def test_approval_at_project_computer_and_revoked_history(self):
        settings = await self.action("controls")
        await self.action("configure", changes={"permission": "workspace-write"},
                          expected_revision=settings["revision"])
        path = self.folder / "approved.txt"
        message = {"action": "invoke", "tool": "apply_patch", "action_id": "approval",
                   "arguments": {"operation": "add", "path": str(path), "content": "approved"}}
        task = asyncio.create_task(self.submit(message))
        try:
            inbox = await eventually(lambda: call(self.a, "inbox.list", kind="workspace"), lambda data: data["items"])
            self.assertFalse(path.exists())
            self.assertFalse((await call(self.b, "inbox.list", kind="workspace"))["items"])
            await call(self.a, "inbox.resolve", request_id=inbox["items"][0]["id"], approve=True)
            await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(path.read_text(), "approved")
        await call(self.b, "peers.set_provider_sharing", provider_id="codex", visibility="private",
                   share_scope="all_peers", peer_ids=[])
        page = await self.action("history")
        self.assertTrue(page["read_only"])
        self.assertTrue(page["items"])
        with self.assertRaises(RuntimeFault):
            await self.action("send", text="hello")

    async def test_lost_creation_reply_then_recover_delivery_after_program_host_restart(self):
        original = Connection.call
        intent = dict(peer_id=self.bid, provider_id="codex", project_id="p", session_id=self.session,
                      workspace={"write": True}, idempotency_key=secrets.token_hex(16))

        async def drop(conn, op, params, key=None):
            result = await original(conn, op, params, key)
            if op == "provider.project":
                raise RuntimeFault("UNCERTAIN", "Create reply lost")
            return result

        with patch.object(Connection, "call", drop), self.assertRaises(RuntimeFault):
            await call(self.a, "peers.project_provider", **intent)
        link = await call(self.a, "peers.project_provider", **intent)
        self.assertEqual(len(self.b.peers.projections.workers), 2)
        submit = dict(link_id=link["id"], action="send", params={"text": "private"},
                      idempotency_key=secrets.token_hex(16))
        sent = await call(self.a, "peers.provider_action", **submit)
        await self.b.aclose()
        await self.online(self.a, self.bid, False)
        self.b = await self.open_host("b")
        self.enterContext(patch.dict(self.b.providers.registry, codex=self.fixture))
        await self.online(self.a, self.bid)
        await eventually(lambda: call(self.a, "peers.catalog"), lambda data: bool(data["providers"]))
        self.assertEqual(await call(self.a, "peers.provider_action", **submit), sent)
        self.assertFalse(self.b.peers.projections.workers)
        with self.assertRaises(RuntimeFault) as changed:
            await call(self.a, "peers.provider_action", **dict(submit, params={"text": "changed"}))
        self.assertEqual(changed.exception.code, "IDEMPOTENCY_CONFLICT")

    async def test_disconnect_during_confirmation_cancels_only_the_pending_write(self):
        settings = await self.action("controls")
        await self.action("configure", changes={"permission": "workspace-write"}, expected_revision=settings["revision"])
        message = {"action": "invoke", "tool": "apply_patch", "action_id": "save",
                   "arguments": {"operation": "add", "path": "unapproved", "content": "new"}}
        work = asyncio.create_task(self.submit(message))
        try:
            inbox = await eventually(lambda: call(self.a, "inbox.list", kind="workspace", status="pending"),
                                     lambda page: page["items"])
            await call(self.a, "peers.update", peer_id=self.bid, action="pause")
            await self.online(self.b, self.aid, False)
            with self.assertRaises(RuntimeFault):
                await work
            row = await call(self.a, "inbox.resolve", request_id=inbox["items"][0]["id"], approve=True)
            self.assertEqual(row["status"], "cancelled")
            self.assertFalse((self.folder / "unapproved").exists())
            self.assertFalse((await call(self.a, "inbox.list", kind="workspace", status="pending"))["items"])
        finally:
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)

    async def test_original_build_unavailable_preserves_saved_history_and_logout_never_reopens_it(self):
        await self.submit({"action": "catalog"})
        original = await self.action("history")
        self.assertTrue(original["items"])
        projections = self.b.peers.projections
        worker, = projections.workers.values()
        await projections.retire(worker.worker)
        with patch("oea.peer.provider_session.attach",
                   side_effect=RuntimeFault("PROVIDER_UNSUPPORTED", "Build changed")) as attach:
            cached = await self.action("history")
            self.assertEqual(cached["items"], original["items"])
            self.assertTrue(cached["read_only"])
            self.assertEqual(cached["pending"], [])
            self.assertFalse(cached["projection"]["available"])
            self.assertEqual(cached["projection"]["reason"], "incompatible")
            with self.assertRaises(RuntimeFault) as inactive:
                await self.action("stop")
            self.assertEqual(inactive.exception.code, "PROVIDER_INACTIVE")
            self.assertFalse(projections.workers)
            await self.action("logout")
            attach.assert_awaited_once()
        self.assertFalse(projections.workers)
        await self.action("resume")
        self.assertTrue((await self.action("history"))["projection"]["available"])

    async def test_upgrade_preview_and_packaging_only_update_keep_the_original_thread(self):
        from oea.plugins.providers.catalog import BUNDLED

        await self.submit({"action": "catalog"})
        worker, = self.b.peers.projections.workers.values()
        thread = worker.thread_id
        operation = "peers.provider_compatibility"
        preview = await call(self.b, operation, provider_id="codex", target_build="fixture-v2")
        self.assertEqual(preview["affected"], 1)
        self.assertEqual(preview["items"], [dict(provider_id="codex", name=self.fixture.spec.name,
            count=1, build="fixture-v1", reason="client_changed")])
        self.assertEqual((await call(self.b, operation, provider_id="codex", replace_adapter=True))["affected"], 1)
        self.assertEqual((await call(self.b, operation, provider_id="codex", target_build="fixture-v1"))["affected"], 0)
        self.assertEqual((await call(self.a, operation))["items"], [])
        self.assertIs(self.b.peers.projections.workers[worker.worker], worker)

        previous = json.dumps(dict(BUNDLED["provider-codex"], version="5.2.3"))
        def set_previous(db):
            db.execute("UPDATE plugins SET version='5.2.3',manifest_json=? WHERE id='provider-codex'", (previous,))
            db.execute("UPDATE plugin_versions SET manifest_json=? WHERE plugin_id='provider-codex'", (previous,))
        await self.b.store.call(set_previous, transaction=True)
        await self.b.aclose()
        await self.online(self.a, self.bid, False)
        self.b = await self.open_host("b")
        updated = self.b.providers.registry["codex"]
        self.assertGreater(updated.revision, self.fixture.revision)
        self.assertEqual(updated.adapter_revision, self.fixture.revision)
        self.enterContext(patch.dict(self.b.providers.registry,
                                     codex=replace(updated, root=self.fixture.root, spec=self.fixture.spec)))
        await self.online(self.a, self.bid)
        await eventually(lambda: call(self.a, "peers.catalog"), lambda data: bool(data["providers"]))
        await self.submit({"action": "catalog"})
        resumed, = self.b.peers.projections.workers.values()
        self.assertEqual(resumed.thread_id, thread)
        await self.b.plugins.set_enabled("provider-codex", False, updated.revision)
        await self.b.plugins.set_enabled("provider-codex", True, updated.revision + 1)
        self.assertNotEqual(self.b.providers.registry["codex"].adapter_revision, updated.adapter_revision)
        self.assertEqual((await call(self.b, operation))["items"][0]["reason"], "adapter_changed")
        await eventually(lambda: call(self.a, "peers.projected_providers", project_id="p",
                                     session_id=self.session), lambda p: p["items"][0]["reason"] == "incompatible")
        page = await self.action("history")
        self.assertTrue(page["read_only"])
        self.assertEqual(page["projection"]["reason"], "incompatible")

    async def test_display_history_is_scoped_paged_and_removed_with_its_binding(self):
        from oea.plugins.providers.api import HISTORY_ROWS

        worker, = self.b.peers.projections.workers.values()
        entries = [dict(id=str(i), role="assistant", text=str(i)) for i in range(HISTORY_ROWS + 3)]
        event = dict(kind="provider.transcript", thread_id=worker.thread_id, items=entries)
        await worker.receive(dict(method="event", params=dict(event, thread_id="unrelated")))
        await worker.receive(dict(method="event", params=dict(event, items=[
            *entries, dict(id="hidden", role="system", text="internal")])))
        await self.action("logout")
        await self.action("resume")
        latest = await self.action("history")
        # The current worker supplies a native two-page tail. Cross its
        # boundary once, then follow the saved history cursor.
        previous = await self.action("history", cursor=latest["cursor"])
        self.assertTrue(previous["cursor"].startswith("saved:"))
        earlier = await self.action("history", cursor=previous["cursor"])
        self.assertIsNone(earlier["cursor"])
        combined = earlier["items"] + previous["items"] + latest["items"]
        self.assertEqual(combined[:-2], entries)
        self.assertEqual([row["text"] for row in combined[-2:]], ["older", "newer"])
        with self.assertRaises(RuntimeFault):
            await self.action("history", cursor="saved:99999999")
        await self.action("delete")
        self.assertIsNone(await self.b.store.call(lambda db: one(db,
            "SELECT 1 FROM projection_messages WHERE dir_token=?", (worker.worker,))))

    async def test_worker_eof_invalidates_the_original_turn_and_allows_reattachment(self):
        worker, = self.b.peers.projections.workers.values()
        await self.action("send", text="start")
        key = worker.work_turn
        self.assertTrue(key)
        worker.rpc.process.stdin.close()

        async def state():
            return await self.a.store.call(lambda db: one(db,
                "SELECT state FROM provider_work_turns WHERE turn_id=?", (key,)))

        await eventually(state, lambda r: r["state"] == "uncertain", 15)
        self.assertNotIn(worker.worker, self.b.peers.projections.workers)
        self.assertNotIn(worker.projection, self.b.peers.projections.routes)
        previous = {"dir_token": worker.worker, "turn_id": key, "operation": "read",
                    "path": str(self.folder / "test.txt")}
        with self.assertRaises(RuntimeFault) as denied:
            await self.b.peers.connections[self.aid].call("provider.work_inspect", previous)
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        await self.action("history")
        self.assertIsNot(self.b.peers.projections.workers[worker.worker], worker)
