"""Projection lifecycle using two real Hosts and a deterministic provider CLI."""

import asyncio
import os
import secrets
import socket
import unittest
from unittest.mock import patch

from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import one
from oea.peer.providers import pending_form
from oea.plugins.providers.projection import mcp_server
from projection_support import install_conversation_peer
from test_peer_transport import PeerCase, call, eventually


class ProviderProjectionTests(PeerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        install_conversation_peer(self, self.b)
        self.folder = self.root / "work"
        self.folder.mkdir()
        self.project = await self.a.projects.create("Example", project_id="p", folder=self.folder, visibility="private")
        self.session = (await self.a.sessions.create("p"))["id"]
        self.aid, self.bid = await self.pair(self.a, self.b)
        self.key = secrets.token_hex(16)

    async def create(self):
        return await call(self.a, "peers.project_provider", private=False, provider_id="codex", peer_id=self.bid,
                          project_id="p", session_id=self.session, idempotency_key=self.key)

    async def share_tool(self, enabled=True):
        await call(self.b, "peers.set_provider_sharing", provider_id="codex",
                   visibility="shared" if enabled else "private", share_scope="selected_peers", peer_ids=[self.aid])

    async def test_private_projection_and_usage_are_separate_grants(self):
        await self.share_tool()
        link = await call(self.a, "peers.project_provider", provider_id="codex", peer_id=self.bid,
                          project_id="p", session_id=self.session, idempotency_key=self.key)
        self.assertFalse(link["joined"])
        self.assertEqual((await self.a.members.list(self.session, "p"))["items"], [])
        query = {"days": 7, "offset": 0}
        with self.assertRaises(RuntimeFault):
            await self.a.peers.request(self.bid, "usage.read", query)
        await call(self.b, "usage.configure", peer_id=self.aid, shared=True)
        await eventually(lambda: call(self.a, "usage.summary"), lambda x: len(x["devices"]) == 2)
        await call(self.b, "usage.configure", peer_id=self.aid, shared=False)
        page = await eventually(lambda: call(self.a, "usage.summary"), lambda x: len(x["devices"]) == 1)
        self.assertEqual(page["devices"][0]["id"], "local")
        for action in ("join", "leave"):
            args = dict(link_id=link["id"], action=action, idempotency_key=secrets.token_hex(16))
            result = await call(self.a, "peers.provider_action", **args)
            self.assertEqual(result["joined"], action == "join")
            self.assertEqual(result, await call(self.a, "peers.provider_action", **args))
        self.assertEqual((await self.a.members.list(self.session, "p"))["items"], [])
        page = await call(self.a, "peers.provider_action", link_id=link["id"], action="history")
        self.assertIn("items", page)

    async def test_projected_stdio_mcp_is_bound_to_its_group_and_revoked_with_the_worker(self):
        import uvicorn
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from oea.web.app import create_app
        await self.share_tool()
        await self.create()
        worker, = self.b.peers.projections.workers.values()
        listener = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        app = create_app(host=self.b, client_url="http://127.0.0.1:" + str(listener.getsockname()[1]))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, proxy_headers=False))
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await eventually(lambda: asyncio.sleep(0, result=server.started), bool)
            with patch.dict(os.environ, OEA_PROJECTED_PROVIDER=worker.projection, OEA_PROJECTED_DATA_DIR=str(self.b.root)):
                endpoint = mcp_server(worker.provider)
            params = StdioServerParameters(command=endpoint["command"], args=endpoint["args"],
                                           env={row["name"]: row["value"] for row in endpoint["env"]})
            async with stdio_client(params) as channels, ClientSession(*channels) as session:
                await session.initialize()
                async def invoke(operation):
                    return await session.call_tool("platform_call", {"consumer_id": "projected",
                                                   "operation": operation, "params": {}})
                self.assertFalse((await invoke("messages.list")).isError)
                self.assertTrue((await invoke("projects.list")).isError)
                await self.share_tool(False)
                self.assertTrue((await invoke("messages.list")).isError)
        finally:
            server.should_exit = True
            await asyncio.wait_for(serving, 10)

    async def test_projection_support_and_concurrent_owner_decisions(self):
        available = (await call(self.b, "peers.list"))["supported_providers"]
        self.assertEqual({p["id"] for p in available}, {"codex", "antigravity", "claude-code"})
        for provider_id in ("hermes", "deepseek-harness", "unknown"):
            with self.assertRaises(RuntimeFault) as unavailable:
                await call(self.b, "peers.set_provider_sharing", provider_id=provider_id,
                           visibility="shared", share_scope="all_peers", peer_ids=[])
            self.assertEqual(unavailable.exception.code, "PROVIDER_UNSUPPORTED")
        await self.share_tool()
        link = await self.create()
        await call(self.a, "peers.provider_action", link_id=link["id"], action="send",
                   params={"text": "start"}, idempotency_key=secrets.token_hex(16))
        listing = await eventually(lambda: call(self.b, "peers.hosted_providers"), lambda p: p["items"][0]["pending"])
        row = listing["items"][0]
        choice = {"dir_token": row["dir_token"], "request_id": row["pending"]["id"], "allow": True}
        worker = self.b.peers.projections.workers[row["dir_token"]]
        with patch.object(worker, "call", wraps=worker.call) as transmit:
            results = await asyncio.gather(*(call(self.b, "peers.provider_decide", **choice) for _ in range(5)))
            self.assertTrue(all(v == results[0] for v in results))
            self.assertEqual(sum(call.args[0] == "approve" for call in transmit.await_args_list), 1)
        with self.assertRaises(RuntimeFault) as conflict:
            await call(self.b, "peers.provider_decide", **dict(choice, allow=False))
        self.assertEqual(conflict.exception.code, "IDEMPOTENCY_CONFLICT")

    async def test_mcp_forms_cannot_be_answered_as_business_questions(self):
        await self.share_tool()
        link = await self.create()
        await call(self.a, "peers.provider_action", link_id=link["id"], action="send",
                   params={"text": "questions"}, idempotency_key=secrets.token_hex(16))
        listing = await eventually(lambda: call(self.b, "peers.hosted_providers"), lambda p: p["items"][0]["pending"])
        row = listing["items"][0]
        page = await call(self.a, "peers.provider_action", link_id=link["id"], action="history")
        self.assertTrue(page["waiting_for_owner"])
        self.assertEqual(page["pending"], [])
        with self.assertRaises(RuntimeFault):
            await call(self.a, "peers.provider_action", link_id=link["id"], action="answer",
                       params={"request_id": row["pending"]["id"], "answers": {}}, idempotency_key=secrets.token_hex(16))

    async def test_child_projection_exposes_final_answer_only(self):
        await self.share_tool()
        link = await self.create()
        async def action(name, **params):
            return await call(self.a, "peers.provider_action", link_id=link["id"], action=name, params=params)
        child, = (await action("children"))["items"]
        page = await action("child_history", child_id=child["id"])
        self.assertTrue(page["read_only"])
        self.assertEqual([item["text"] for item in page["items"]], ["report"])
        for hidden in ("private", "progress", "pending", "command"):
            self.assertNotIn(hidden, str(page))
        with self.assertRaises(RuntimeFault):
            await action("child_history", child_id="other")
        await self.share_tool(False)
        with self.assertRaises(RuntimeFault):
            await action("child_history", child_id=child["id"])

    async def test_new_conversation_on_project_host_needs_one_approval_and_cannot_delete_the_source(self):
        source = self.root / "project"
        source.mkdir()
        await self.b.projects.create("Work", project_id="work", folder=source, visibility="shared")
        group = (await self.b.sessions.create("work"))["id"]
        await self.share_tool()
        await self.catalog(self.a, "work")
        params = {"provider_id": "codex", "project_id": "work", "session_id": group, "private": False}
        async def request():
            return await self.a.peers.request(self.bid, "provider.new", params, self.key)
        pending = await request()
        self.assertEqual(pending["status"], "awaiting_approval")
        self.assertFalse(self.b.peers.projections.workers)
        accepted = await call(self.b, "inbox.resolve", request_id=pending["request_id"], approve=True)
        self.assertEqual(accepted, await request())
        self.assertEqual(accepted["status"], "approved")
        token = accepted["dir_token"]
        outgoing = await eventually(lambda: call(self.a, "peers.outgoing"),
                                    lambda page: page["items"] and page["items"][0]["status"] == "approved")
        self.assertEqual(outgoing["items"][0]["result"]["dir_token"], token)
        page = await call(self.a, "peers.request", peer_id=self.bid, operation="provider.conversations",
                          params={"project_id": "work", "session_id": group})
        self.assertEqual([row["dir_token"] for row in page["items"]], [token])
        worker = self.b.peers.projections.workers[token]
        self.assertEqual(worker.directory, source)
        with self.assertRaises(RuntimeFault):
            await self.a.peers.request(self.bid, "provider.delete", {"dir_token": token}, secrets.token_hex(16))
        self.assertTrue(source.exists())
        board = await self.b.store.call(lambda db: one(db, "SELECT id FROM boards WHERE session_id=? AND scope='session'",
                                                     (group,))["id"])
        await self.b.registry.call("peers.projected_mcp", {"route": worker.projection, "operation": "messages.send",
            "params": {"spec": {"board_id": board, "content": "Project reply", "idempotency_key": "project-reply"}}},
            agent_name="Codex", provider_thread_id=worker.thread_id)
        item, = (await self.b.messages.list(board, project_id="work"))["items"]
        self.assertEqual(item["source"]["kind"], "external")
        self.assertEqual(item["content"], "Project reply")
        scope = {"project_id": "work", "session_id": group}
        notice = await call(self.b, "messages.send", spec={"board_id": board, "content": "Question",
            "notify_only": True, "external_mentions": [item["source"]["member_id"]], "idempotency_key": "ask"})
        async def projected(op, **params):
            return await self.b.registry.call("peers.projected_mcp", {"route": worker.projection,
                "operation": op, "params": params}, agent_name="Codex", provider_thread_id=worker.thread_id)
        inbox = await projected("members.inbox", **scope)
        self.assertEqual(inbox["unread_mentions"]["count"], 1)
        self.assertEqual(inbox["items"][0]["id"], notice["id"])
        self.assertNotIn("unread_mentions", await projected("members.mark_read", position=notice["position"], **scope))
        target = await call(self.b, "messages.open_target", **scope, message_id=item["id"])
        self.assertEqual((target["kind"], target["id"]), ("provider", worker.thread_id))
        await self.a.peers.request(self.bid, "group.join", scope)
        shared = await self.a.peers.request(self.bid, "messages.open_target", dict(scope, message_id=item["id"]))
        self.assertEqual((shared["kind"], shared["id"]), ("shared", token))
        self.assertNotIn(worker.thread_id, str(shared))
        with self.assertRaises(RuntimeFault):
            other = (await self.b.sessions.create("work"))["id"]
            await call(self.b, "messages.open_target", project_id="work", session_id=other, message_id=item["id"])

    async def test_worker_scope_messages_form_restrictions_and_offline_delete(self):
        with self.assertRaises(RuntimeFault):
            await self.create()
        await self.share_tool()
        with patch("oea.plugins.providers.catalog.command", return_value=None), self.assertRaises(RuntimeFault):
            await self.create()
        self.assertFalse((self.b.root / "provider-workspaces").exists())
        link = await self.create()
        self.assertEqual(link, await self.create())
        worker, = self.b.peers.projections.workers.values()
        self.assertTrue(worker.directory.is_relative_to(self.b.root))
        self.assertFalse(worker.authority.commands_enabled)
        self.assertNotIn(str(worker.directory), str(link))
        with self.assertRaises(RuntimeFault):
            await self.b.registry.call("projects.list", {}, provider_thread_id=worker.thread_id, agent_name="Codex")
        with self.assertRaises(RuntimeFault):
            await self.b.registry.call("peers.projected_mcp", {"route": worker.projection,
                "operation": "messages.list", "params": {}}, provider_thread_id="unrelated", agent_name="Codex")
        board = await self.a.store.call(lambda db: one(db, "SELECT id FROM boards WHERE session_id=? AND scope='session'",
                                                     (self.session,))["id"])
        async def proxy(operation, **params):
            return await self.b.registry.call("peers.projected_mcp",
                {"route": worker.projection, "operation": operation, "params": params},
                agent_name="Codex", provider_thread_id=worker.thread_id)
        for op, params in (("projects.list", {}), ("messages.list", {"board_id": "other"}),
                           ("artifacts.read", {"artifact_id": "unrelated"})):
            with self.assertRaises(RuntimeFault):
                await proxy(op, **params)
        reply = await proxy("messages.send", spec={"board_id": board, "content": "Public reply", "idempotency_key": "reply"})
        item, = (await proxy("messages.list", board_id=board))["items"]
        self.assertEqual((item["id"], item["content"]), (reply["id"], "Public reply"))
        opened = await call(self.a, "messages.open_target", project_id="p", session_id=self.session, message_id=item["id"])
        self.assertEqual((opened["kind"], opened["id"]), ("projected", link["id"]))
        self.assertNotIn("consumer_id", str(item))
        for op in ("provider.configure", "provider.approve"):
            with self.assertRaises(RuntimeFault):
                await self.a.peers.request(self.bid, op, {"dir_token": worker.worker, "allow": True}, secrets.token_hex(16))
        member = await self.a.store.call(lambda db: one(db, "SELECT id FROM remote_session_members")["id"])
        sent = await call(self.a, "messages.send", spec={"board_id": board, "content": "Review",
                          "idempotency_key": "group", "external_mentions": [member]})
        self.assertEqual(sent["issues"], [])
        async def history():
            return await call(self.a, "peers.provider_action", link_id=link["id"], action="history")
        await eventually(history, lambda page: any("handled" in item["text"] for item in page["items"]))
        with self.assertRaises(RuntimeFault):
            await proxy("members.inbox", session_id="another")
        inbox = await proxy("members.inbox", session_id=self.session)
        self.assertEqual(inbox["unread_mentions"]["recent"][0]["board_id"], board)
        self.assertNotIn("deliveries", inbox["items"][0])
        self.assertNotIn("source", inbox["items"][0])
        self.assertEqual(inbox["items"][0]["id"], sent["id"])
        ack = await proxy("messages.send", spec={"board_id": board, "content": "Acknowledged",
                          "reply_to": sent["id"], "idempotency_key": "ack"})
        self.assertNotIn("unread_mentions", ack)
        self.assertEqual((await proxy("members.inbox"))["items"], [])
        # A writer held by another window never starts a retry on either host.
        with patch.object(worker, "call", side_effect=RuntimeFault("PROVIDER_EXTERNAL_CONTROL", "Original window")):
            held = await call(self.a, "messages.send", spec={"board_id": board, "content": "Check later",
                "external_mentions": [member], "idempotency_key": "external"})
            self.assertEqual([i["reason"] for i in held["issues"]], ["WAKE_EXTERNAL"])
            self.assertFalse(self.a.providers.pending_wakes)
        stored = await self.a.messages.get(held["id"], project_id="p")
        self.assertEqual(stored["issues"], held["issues"])
        self.assertEqual(stored["deliveries"][0]["status"], "delivered")
        await proxy("members.mark_read", position=held["position"])
        self.assertEqual((await self.a.messages.get(held["id"], project_id="p"))["issues"], [])
        await self.share_tool(False)
        offline = await history()
        self.assertTrue(offline["read_only"] and offline["offline"])
        self.assertTrue(any("handled" in item["text"] for item in offline["items"]))
        with self.assertRaises(RuntimeFault):
            await call(self.a, "peers.provider_action", link_id=link["id"], action="send",
                       params={"text": "Unavailable"}, idempotency_key=secrets.token_hex(16))
        self.assertTrue(worker.closed)
        self.assertNotIn(worker.projection, self.b.peers.projections.routes)
        stale, = (await call(self.a, "peers.projected_providers", project_id="p", session_id=self.session))["items"]
        self.assertFalse(stale["online"])
        self.assertEqual(stale["state"], "unavailable")
        await call(self.a, "peers.update", peer_id=self.bid, action="pause")
        await self.online(self.b, self.aid, False)
        delete = dict(link_id=link["id"], action="delete", idempotency_key=secrets.token_hex(16))
        result = await call(self.a, "peers.provider_action", **delete)
        self.assertEqual(result["status"], "queued_offline")
        self.assertTrue(worker.directory.is_dir())
        await call(self.a, "peers.update", peer_id=self.bid, action="connect")
        await self.online(self.a, self.bid)
        await eventually(lambda: self.a.store.call(lambda db: one(db, "SELECT 1 FROM peer_pending_cleanups")),
                         lambda row: row is None)
        self.assertFalse(worker.directory.exists())
        self.assertEqual((await call(self.a, "peers.provider_action", **delete))["status"], "deleted")
        with self.assertRaises(RuntimeFault):
            await call(self.a, "peers.provider_action", **dict(delete, idempotency_key=secrets.token_hex(16)))

    async def test_revoked_group_member_is_unpaired_and_blocked_is_never_authorized(self):
        await self.share_tool()
        await self.create()
        worker, = self.b.peers.projections.workers.values()
        other = secrets.token_hex(32)
        def allowed(db):
            row = self.b.peers.projections.hosted(db, self.aid, worker.worker)
            return self.b.peers.projections.wake_allowed(db, row, other)
        await self.b.store.call(lambda db: db.execute("""INSERT INTO peers(peer_id,kind,display_name,state,created_at)
            VALUES(?,'desktop','Other','revoked',1)""", (other,)))
        self.assertTrue(await self.b.store.call(allowed))
        for scope, expected in (("paired_peers", False), ("host_only", False), ("project_members", True)):
            await call(self.b, "peers.provider_wake_policy", dir_token=worker.worker,
                       wake_scope=scope, excluded_peer_ids=[])
            self.assertEqual(await self.b.store.call(allowed), expected)
        await self.b.store.call(lambda db: db.execute("UPDATE peers SET state='blocked' WHERE peer_id=?", (other,)))
        self.assertFalse(await self.b.store.call(allowed))

    async def test_host_commands_do_not_grant_local_writes_and_provider_receipts_are_stable(self):
        await self.share_tool()
        link = await self.create()
        worker, = self.b.peers.projections.workers.values()
        with patch.object(self.b.tools.providers["exec_command"], "commands_enabled", True):
            key = secrets.token_hex(16)
            async def send():
                return await call(self.a, "peers.provider_action", link_id=link["id"], action="send",
                                  params={"text": "check projected workspace"}, idempotency_key=key)
            self.assertEqual(await send(), await send())
            async def history():
                return await call(self.a, "peers.provider_action", link_id=link["id"], action="history")
            page = await eventually(history, lambda p: any("workspace verified" in i["text"] for i in p["items"]))
            self.assertEqual(sum("workspace verified" in i["text"] for i in page["items"]), 1)
        self.assertFalse(self.b.peers.projections.managed_write(worker))
        await self.a.projects.delete("p", "Example", "remove-projection")
        await eventually(lambda: self.a.store.call(lambda db: one(db, "SELECT 1 FROM peer_pending_cleanups")),
                         lambda row: row is None)
        self.assertFalse(worker.directory.exists())


class PromptBoundaryTests(unittest.TestCase):
    def test_only_non_secret_business_questions_cross_the_projection(self):
        page = {"pending": {"id": "q", "questions": [{"id": "field", "secret": False}]}}
        self.assertIsNone(pending_form(page))
        page["pending"]["business_input"] = True
        self.assertEqual(pending_form(page)["id"], "q")
        for questions in ([], [{"id": "field", "secret": True}], [{"id": "mcp"}]):
            page["pending"]["questions"] = questions
            self.assertIsNone(pending_form(page))
