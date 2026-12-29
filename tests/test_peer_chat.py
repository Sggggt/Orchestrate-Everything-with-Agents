"""Public remote membership on two spokes of the same project host."""

import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock

from oea import AgentDefinition, Completion, Instructions, Model
from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import rows

from model_support import register_model
from test_peer_transport import PeerCase, call, eventually


class PeerGroupTests(PeerCase):
    async def test_unicode_pages_fit_the_stream_and_continue_without_gaps(self):
        await self.b.projects.create("Shared", project_id="p", visibility="shared")
        session = await self.b.sessions.create("p")
        scope = {"project_id": "p", "session_id": session["id"]}
        for i in range(12):
            await self.b.agents.save(AgentDefinition(id=f"agent{i}", name=f"Agent {i}", project_id="p",
                instructions=Instructions(system="文" * 16384)))
        _, bid = await self.pair(self.a, self.b)

        async def read(op, params):
            return await call(self.a, "peers.request", peer_id=bid, operation=op, params=params)

        agents = await read("agents.list", {"project_id": "p"})
        self.assertIsNotNone(agents["cursor"])
        rest = await read("agents.list", {"project_id": "p", "cursor": agents["cursor"]})
        self.assertEqual([row["id"] for row in agents["items"] + rest["items"]], [f"agent{i}" for i in range(12)])
        for i in range(3):
            await call(self.a, "peers.request", peer_id=bid, operation="messages.send",
                       params=dict(scope, text=str(i) + "文" * 65000), idempotency_key=secrets.token_hex(16))
        latest = await read("messages.list", scope)
        self.assertIsNotNone(latest["cursor"])
        earlier = await read("messages.list", dict(scope, cursor=latest["cursor"]))
        self.assertEqual([row["text"][0] for row in earlier["items"] + latest["items"]], list("012"))
        self.assertIsNone(earlier["cursor"])

    async def test_a_desktop_peer_can_start_a_session_and_conversation_without_asset_approval(self):
        await self.b.projects.create("Shared", project_id="p", visibility="shared")
        await self.b.projects.create("Private", project_id="q", visibility="private")
        await self.b.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p"))
        _, bid = await self.pair(self.a, self.b)
        create = dict(peer_id=bid, operation="session.create", params={"project_id": "p", "name": "Team"},
                      idempotency_key=secrets.token_hex(16))
        session = await call(self.a, "peers.request", **create)
        self.assertEqual(session, await call(self.a, "peers.request", **create))
        scope = {"project_id": "p", "session_id": session["id"]}
        start = dict(peer_id=bid, operation="instance.create", params={**scope, "agent_id": "worker"},
                     idempotency_key=secrets.token_hex(16))
        instance = await call(self.a, "peers.request", **start)
        self.assertEqual(instance, await call(self.a, "peers.request", **start))
        self.assertEqual((await self.b.instances.get(instance["id"]))["session_id"], session["id"])
        self.assertEqual((await call(self.b, "inbox.list"))["items"], [])
        with self.assertRaises(RuntimeFault) as hidden:
            await call(self.a, "peers.request", operation="session.create", peer_id=bid,
                       params={"project_id": "q", "name": "Hidden"}, idempotency_key=secrets.token_hex(16))
        self.assertEqual(hidden.exception.code, "NOT_FOUND")
        self.assertEqual((await self.b.sessions.list("q"))["items"], [])

    async def test_first_group_access_joins_once_but_departure_requires_explicit_reentry(self):
        await self.b.projects.create("Project", project_id="p", visibility="shared")
        aid, bid = await self.pair(self.a, self.b)
        for operation in ("messages.list", "members.list", "messages.send"):
            with self.subTest(operation=operation):
                session = await self.b.sessions.create("p")
                scope = {"project_id": "p", "session_id": session["id"]}
                intent = dict(peer_id=bid, operation=operation, params=scope)
                if operation == "messages.send":
                    intent.update(params={**scope, "text": "Hello"}, idempotency_key=secrets.token_hex(16))
                await call(self.a, "peers.request", **intent)
                await call(self.a, "peers.request", **intent)
                member, = (await self.b.members.list(**scope))["items"]
                self.assertEqual((member["peer_id"], member["status"]), (aid, "online"))
                await call(self.a, "peers.request", peer_id=bid, operation="group.leave",
                           params={**scope, "member_id": member["id"]}, idempotency_key=secrets.token_hex(16))
                with self.assertRaises(RuntimeFault):
                    await call(self.a, "peers.request", **intent)
                self.assertEqual((await self.b.members.list(**scope))["items"], [])
                await call(self.a, "peers.request", peer_id=bid, operation="group.join", params=scope,
                           idempotency_key=secrets.token_hex(16))
                rejoined, = (await self.b.members.list(**scope))["items"]
                self.assertEqual(rejoined["id"], member["id"])

    async def test_unpaired_block_prevents_agent_wakes_in_every_shared_group(self):
        c = await self.open_host("c")
        answer = Completion(text="Handled", usage={"prompt_tokens": 20, "completion_tokens": 3})
        c.model_api = SimpleNamespace(complete=AsyncMock(return_value=answer))
        await self.b.projects.create("Project", project_id="p", visibility="shared")
        await c.projects.create("Private", project_id="local", visibility="private")
        model = await register_model(c, Model(base_url="https://example.invalid/v1", model="example"))
        await c.agents.save(AgentDefinition(id="worker", name="Original", project_id="local", model_ref=model))
        aid, bid = await self.pair(self.a, self.b)
        cid, _ = await self.pair(c, self.b)
        await self.catalog(c, "p")
        bound = await call(c, "peers.bind", peer_id=bid, project_id="p", agent_id="worker", name="Reviewer")
        groups = []
        for _ in range(2):
            session = await self.b.sessions.create("p")
            scope = {"session_id": session["id"], "project_id": "p"}
            for peer_id in (aid, cid):
                await call(self.b, "peers.group_member", peer_id=peer_id, **scope)
            room = await call(c, "peers.join_agent", agent_id=bound["agent_id"], session_id=session["id"])
            groups.append({**scope, "external_mentions": [room["member_id"]], "text": "Review"})

        async def mention(params):
            return await call(self.a, "peers.request", peer_id=bid, operation="messages.send",
                              params=params, idempotency_key=secrets.token_hex(16))

        async def runs():
            return await c.store.call(lambda db: rows(db, "SELECT state,origin_peer_id FROM runs"))

        self.assertEqual((await mention(groups[0]))["issues"], [])
        result = await eventually(runs, lambda page: page and page[0]["state"] not in {"accepted", "running"})
        self.assertEqual(result, [{"state": "completed", "origin_peer_id": aid}])
        scope = {key: groups[0][key] for key in ("project_id", "session_id")}

        async def history():
            page = await call(self.a, "peers.request", peer_id=bid, operation="messages.list", params=scope)
            return page["items"][0]

        saved = await eventually(history, lambda row: row["deliveries"][0].get("run_state") == "completed")
        delivery, = saved["deliveries"]
        self.assertTrue(delivery["work_accepted"])
        self.assertNotIn("remote_run_id", delivery)
        self.assertNotIn("Handled", str(saved))
        # Simulate a terminal notification lost during a disconnect.
        await self.b.store.call(lambda db: db.execute("UPDATE participant_deliveries SET run_state='accepted' WHERE message_id=?",
                                                     (saved["id"],)))
        await self.b.peers.chat.reconcile(self.b.peers.connections[cid])
        self.assertEqual((await history())["deliveries"][0]["run_state"], "completed")
        with self.assertRaises(RuntimeFault):
            await self.b.peers.chat.record_result(aid, dict(scope, message_id=saved["id"], member_id=delivery["member_id"],
                                                           run_id="run_" + secrets.token_hex(16), state="failed"))
        self.assertEqual({row["peer_id"] for row in (await call(c, "peers.list"))["items"]}, {bid})
        policy = dict(agent_id=bound["agent_id"], wake_scope="paired_peers", excluded_peer_ids=[], expected_revision=1)
        saved = await call(c, "peers.agent_wake_policy", **policy)
        self.assertTrue((await mention(groups[1]))["issues"])
        with self.assertRaises(RuntimeFault) as stale:
            await call(c, "peers.agent_wake_policy", **policy)
        self.assertEqual(stale.exception.code, "REVISION_CONFLICT")
        policy.update(expected_revision=saved["revision"], wake_scope="project_members", excluded_peer_ids=[aid])
        saved = await call(c, "peers.agent_wake_policy", **policy)
        self.assertTrue((await mention(groups[1]))["issues"])
        policy.update(expected_revision=saved["revision"], excluded_peer_ids=[])
        await call(c, "peers.agent_wake_policy", **policy)
        await call(c, "peers.update", peer_id=aid, action="block")
        for params in groups:
            result = await mention(params)
            self.assertTrue(result["issues"])
            self.assertNotIn("blocked", str(result).lower())
            self.assertNotIn("拉黑", str(result))
        self.assertEqual(len(await runs()), 1)
        c.model_api.complete.assert_awaited_once()

    async def test_public_attribution_and_delivery_after_disconnect_and_departure(self):
        c = await self.open_host("c")
        await self.b.projects.create("Shared", project_id="p", visibility="shared")
        session = await self.b.sessions.create("p")
        scope = {"project_id": "p", "session_id": session["id"]}
        board = next(row["id"] for row in (await self.b.boards.list(**scope))["items"] if row["scope"] == "session")
        aid, bid = await self.pair(self.a, self.b)
        cid, _ = await self.pair(c, self.b)
        await call(self.b, "peers.update", peer_id=aid, action="rename", display_name="North")
        sender = await call(self.b, "peers.group_member", peer_id=aid, **scope)
        target = await call(self.b, "peers.group_member", peer_id=cid, **scope)

        async def send(text, expected):
            intent = dict(peer_id=bid, operation="messages.send",
                          params={**scope, "text": text, "external_mentions": [target["id"]]},
                          idempotency_key=secrets.token_hex(16))
            result = await call(self.a, "peers.request", **intent)
            self.assertEqual(result["delivered"], int(expected == "delivered"))
            if expected == "NOT_DELIVERED":
                self.assertEqual(result["diagnostics"], [expected])
                self.assertFalse(result["deliveries"])
            else:
                self.assertEqual(result["deliveries"][0]["status"], expected)
            self.assertEqual((await call(self.a, "peers.request", **intent))["id"], result["id"])
            history = await self.b.messages.list(board_id=board, project_id="p")
            saved, = [row for row in history["items"] if row["id"] == result["id"]]
            self.assertEqual(saved["source"]["peer_id"], aid)
            self.assertEqual(saved["source"]["member_id"], sender["id"])
            self.assertEqual(saved["content"], text)
            return saved

        async def statuses():
            page = await call(self.a, "peers.request", peer_id=bid, operation="members.list", params=scope)
            return {item["peer_id"]: item["status"] for item in page["items"]}

        self.assertEqual(await statuses(), {aid: "online", cid: "online"})
        saved = await send("First", "delivered")
        self.assertEqual(saved["deliveries"][0]["status"], "delivered")
        page = await call(c, "peers.request", peer_id=bid, operation="messages.list", params=scope)
        entry, = page["items"]
        self.assertEqual((entry["name"], entry["peer_id"], entry["text"]), ("North", aid, "First"))
        await call(c, "peers.update", peer_id=bid, action="pause")
        await self.online(self.b, cid, False)
        self.assertEqual(await statuses(), {aid: "online", cid: "offline"})
        queued = await send("Second", "queued_offline")
        self.assertEqual(queued["deliveries"][0]["status"], "queued_offline")
        await call(self.b, "peers.group_member", peer_id=cid, join=False, **scope)
        self.assertEqual(await statuses(), {aid: "online"})
        departed = await send("Third", "NOT_DELIVERED")
        self.assertFalse(departed["deliveries"])
        self.assertEqual(departed["issues"][0]["reason"], "NOT_DELIVERED")
        page = await call(self.a, "peers.request", peer_id=bid, operation="messages.list", params=scope)
        self.assertEqual(page["items"][-1]["issues"], departed["issues"])
        self.assertEqual(page["items"][-2]["deliveries"][0]["status"], "queued_offline")
        await call(self.b, "peers.group_member", peer_id=aid, join=False, **scope)
        with self.assertRaises(RuntimeFault) as denied:
            await call(self.a, "peers.request", peer_id=bid, operation="messages.list", params=scope)
        self.assertEqual(denied.exception.code, "NOT_FOUND")
