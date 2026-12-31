"""Asset approvals must protect the original intent throughout its lifetime."""

import asyncio
import secrets
from unittest.mock import patch

from oea import AgentDefinition
from oea.contracts.errors import RuntimeFault

from test_peer_transport import PeerCase, call, eventually


class PeerInboxTests(PeerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.b.projects.create("Shared", project_id="p", visibility="shared")
        self.worker = AgentDefinition(id="worker", name="Worker", project_id="p")
        self.initial = await self.b.agents.save(self.worker)
        self.project = await self.enable_agent(self.b, "p", "worker")
        self.aid, self.bid = await self.pair(self.a, self.b)
        self.intent = dict(project_id="p", expected_revision=self.project["revision"], name="Renamed")

    async def request(self, key, **changes):
        return await call(self.a, "peers.request", peer_id=self.bid, operation="projects.update",
                          params=self.intent | changes, idempotency_key=key)

    async def inbox(self):
        return (await call(self.b, "inbox.list"))["items"]

    async def test_outgoing_request_survives_restart_and_reconciles_only_the_original_decision(self):
        await self.catalog(self.a, "p")
        pending = await self.request(secrets.token_hex(16))
        scope = dict(peer_id=self.bid, request_id=pending["request_id"])
        entry, = (await call(self.a, "peers.outgoing"))["items"]
        self.assertEqual((entry["request_id"], entry["operation"], entry["status"]),
                         (scope["request_id"], "projects.update", "awaiting_approval"))
        self.assertFalse((await call(self.a, "peers.acknowledge", **scope))["acknowledged"])
        await self.a.aclose()
        await self.online(self.b, self.aid, False)
        await call(self.b, "inbox.resolve", request_id=scope["request_id"], approve=False)
        self.a = await self.open_host("a")
        outgoing = await eventually(lambda: call(self.a, "peers.outgoing"),
                                    lambda page: page["items"] and page["items"][0]["status"] == "rejected")
        item, = outgoing["items"]
        self.assertEqual(item["result"]["request_id"], scope["request_id"])
        self.assertEqual(len(await self.inbox()), 1)
        self.assertTrue((await call(self.a, "peers.acknowledge", **scope))["acknowledged"])
        self.assertFalse((await call(self.a, "peers.acknowledge", **scope))["acknowledged"])
        self.assertEqual((await call(self.a, "peers.outgoing"))["items"], [])

    async def test_assistant_card_does_not_expose_instructions_or_allow_setting_changes(self):
        await self.catalog(self.a, "p")
        worker = AgentDefinition(id="worker", name="Worker", project_id="p",
                                 instructions={"system": "Original", "agent_md": "Local instructions"})
        saved = await self.b.agents.save(worker, expected_revision=self.initial["revision"])
        page = await call(self.a, "peers.request", peer_id=self.bid, operation="agents.list", params={"project_id": "p"})
        self.assertEqual(set(page["items"][0]), {"id", "name", "description", "enabled"})
        params = {"project_id": "p", "expected_revision": saved["revision"],
                  "definition": {"id": "worker", "instructions": {"system": "New"}}}
        with self.assertRaises(RuntimeFault) as denied:
            await call(self.a, "peers.request", peer_id=self.bid, operation="agents.save",
                       params=params, idempotency_key=secrets.token_hex(16))
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        self.assertEqual(await self.inbox(), [])
        self.assertEqual(await self.b.agents.get("worker"), saved)

    async def test_approval_locks_the_payload_and_a_double_click_advances_one_revision(self):
        key = secrets.token_hex(16)
        pending = await self.request(key)
        self.assertEqual(pending["status"], "awaiting_approval")
        self.assertEqual((await self.request(key))["request_id"], pending["request_id"])
        with self.assertRaises(RuntimeFault) as conflict:
            await self.request(key, name="Other")
        self.assertEqual(conflict.exception.code, "IDEMPOTENCY_CONFLICT")
        self.assertEqual(await self.b.agents.get("worker"), self.initial)
        item, = await self.inbox()
        self.assertEqual((item["id"], item["status"]), (pending["request_id"], "pending"))
        self.assertEqual(item["diff"], [{"field": "name", "before": "Shared", "after": "Renamed"}])
        replies = await asyncio.gather(*(call(self.b, "inbox.resolve", request_id=item["id"], approve=True)
                                         for _ in range(2)))
        self.assertEqual([r["status"] for r in replies], ["approved", "approved"])
        current = await self.b.projects.get("p")
        self.assertEqual(current["revision"], self.project["revision"] + 1)
        self.assertEqual(current["name"], "Renamed")
        await self.request(key)
        self.assertEqual(await self.b.projects.get("p"), current)
        self.assertEqual(len(await self.inbox()), 1)

    async def test_denial_and_revision_conflict_do_not_apply_the_change(self):
        first = await self.request(secrets.token_hex(16))
        await call(self.b, "inbox.resolve", request_id=first["request_id"], approve=False)
        self.assertEqual(await self.b.agents.get("worker"), self.initial)
        second = await self.request(secrets.token_hex(16))
        await self.b.projects.update("p", "New name")
        await call(self.b, "inbox.resolve", request_id=second["request_id"], approve=True)
        states = {item["id"]: item["status"] for item in await self.inbox()}
        self.assertEqual(states, {first["request_id"]: "rejected", second["request_id"]: "conflict"})
        self.assertEqual((await self.b.projects.get("p"))["name"], "New name")

    async def test_private_project_cancels_pending_approval(self):
        key = secrets.token_hex(16)
        pending = await self.request(key)
        await self.share(self.b, "p", visibility="private")
        await self.catalog(self.a)
        with self.assertRaises(RuntimeFault) as replay:
            await self.request(key)
        self.assertEqual(replay.exception.code, "NOT_FOUND")
        item, = await self.inbox()
        self.assertEqual((item["id"], item["status"]), (pending["request_id"], "cancelled"))
        result = await call(self.b, "inbox.resolve", request_id=item["id"], approve=True)
        self.assertEqual(result["status"], "cancelled")
        await self.share(self.b, "p")
        self.assertEqual((await self.request(key))["status"], "cancelled")
        self.assertEqual(await self.b.agents.get("worker"), self.initial)

    async def test_withdrawal_is_final_for_the_same_remote_intent(self):
        key = secrets.token_hex(16)
        pending = await self.request(key)
        result = await call(self.a, "peers.request", peer_id=self.bid, operation="inbox.cancel",
                            params={"request_id": pending["request_id"]}, idempotency_key=secrets.token_hex(16))
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual((await self.request(key))["status"], "cancelled")
        self.assertEqual(await self.b.agents.get("worker"), self.initial)

    async def test_shared_project_cannot_open_or_change_private_agent_and_session(self):
        await self.b.projects.create("Private", project_id="q", visibility="private")
        private = await self.b.agents.save(AgentDefinition(id="other", name="Private Agent", project_id="q"))
        session = await self.b.sessions.create("q")
        listing = await call(self.a, "peers.request", peer_id=self.bid, operation="agents.list",
                             params={"project_id": "p"})
        self.assertEqual([agent["id"] for agent in listing["items"]], ["worker"])
        with self.assertRaises(RuntimeFault) as denied:
            await call(self.a, "peers.request", peer_id=self.bid, operation="agents.set_archived",
                       params=dict(project_id="p", agent_id="other", archived=True, expected_revision=1),
                       idempotency_key=secrets.token_hex(16))
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        for operation in ("instances.list", "messages.list", "members.list"):
            with self.subTest(operation=operation), self.assertRaises(RuntimeFault) as error:
                await call(self.a, "peers.request", peer_id=self.bid, operation=operation,
                           params={"project_id": "p", "session_id": session["id"]})
            self.assertIn(error.exception.code, ("PERMISSION_DENIED", "NOT_FOUND"))
        self.assertEqual(await self.b.agents.get("other"), private)
        self.assertEqual(await self.inbox(), [])

    async def test_prohibited_operations_never_generate_approvals_even_when_approval_is_off(self):
        for required in (True, False):
            current = await self.share(self.b, "p", approval=required)
            for operation, params in (
                ("projects.update", {"project_id": "p", "name": "Shared", "folder": str(self.root),
                                     "expected_revision": current["revision"]}),
                ("peers.set_sharing", {"project_id": "p", "visibility": "private", "share_scope": "all_peers",
                                       "peer_ids": [], "approval_required": False,
                                       "expected_revision": current["revision"]}),
                ("projects.delete", {"project_id": "p"}),
                ("agents.create", {"project_id": "p", "definition": {"id": "new", "name": "New"}}),
                ("agents.save", {"project_id": "p", "expected_revision": 1,
                                 "definition": {"id": "worker", "name": "Changed"}}),
                ("agents.set_archived", {"project_id": "p", "agent_id": "worker",
                                         "archived": True, "expected_revision": 1}),
                ("agents.remove", {"project_id": "p", "agent_id": "worker", "expected_revision": 1}),
                ("agents.set_model", {"project_id": "p", "agent_id": "worker",
                                      "model_ref": None, "expected_revision": 1}),
                ("workflows.run", {"project_id": "p", "workflow_id": "test", "inputs": {}}),
                ("agents.save", {"project_id": "p", "expected_revision": self.initial["revision"],
                                 "definition": {"id": "worker", "workspace": {"project": str(self.root)}}}),
                ("agents.save", {"project_id": "p", "expected_revision": self.initial["revision"],
                                 "definition": {"id": "worker", "execution": {"mode": "trusted"}}}),
                ("inbox.list", {}),
                ("peers.catalog", {}),
            ):
                with self.subTest(operation=operation, approval=required):
                    with self.assertRaises(RuntimeFault) as prohibited:
                        await call(self.a, "peers.request", peer_id=self.bid, operation=operation,
                                   params=params, idempotency_key=secrets.token_hex(16))
                    self.assertEqual(prohibited.exception.code, "PERMISSION_DENIED")
                    if operation.startswith("agents.") or operation == "workflows.run":
                        # An older peer may still put these operations directly on the wire.
                        with self.assertRaises(RuntimeFault) as legacy:
                            await self.a.peers.connections[self.bid].call(operation, params, secrets.token_hex(16))
                        self.assertEqual(legacy.exception.code, "PERMISSION_DENIED")
            self.assertEqual(await self.inbox(), [])
            self.assertEqual(await self.b.agents.get("worker"), self.initial)
            listing = await self.b.agents.list(project_id="p")
            self.assertEqual([item["definition"]["id"] for item in listing["items"]], ["worker"])
            self.assertEqual(await call(self.b, "peers.sharing", project_id="p"), current)
            self.assertIsNone((await self.b.projects.get("p"))["folder"])

    async def test_inbox_cursor_and_filters_cover_equal_timestamps(self):
        with patch("oea.peer.inbox.now_ms", return_value=123456):
            approval = await self.request(secrets.token_hex(16))
            def populate(db):
                for i in range(51):
                    self.b.peers.inbox.insert(db, {"peer_id": self.aid, "kind": "desktop"}, str(i), str(i))
            await self.b.store.call(populate, transaction=True)
        first = await call(self.b, "inbox.list")
        second = await call(self.b, "inbox.list", cursor=first["cursor"])
        self.assertEqual((len(first["items"]), len(second["items"]), second["cursor"]), (50, 2, None))
        self.assertEqual(len({row["id"] for row in first["items"] + second["items"]}), 52)
        result = await call(self.b, "inbox.list", status="pending", kind="approval")
        self.assertEqual((result["items"][0]["id"], result["unread"]), (approval["request_id"], 52))
        item = (await call(self.b, "inbox.list", kind="messages"))["items"][0]
        await call(self.b, "inbox.read", request_id=item["id"])
        processed, = (await call(self.b, "inbox.list", status="processed"))["items"]
        self.assertEqual(processed["id"], item["id"])
        with self.assertRaises(RuntimeFault):
            await call(self.b, "inbox.list", cursor="bad")

    async def test_direct_message_has_one_durable_unread_entry(self):
        intent = dict(peer_id=self.bid, content="Check the plan", idempotency_key=secrets.token_hex(16))
        await call(self.a, "inbox.send", **intent)
        await call(self.a, "inbox.send", **intent)
        inbox = await call(self.b, "inbox.list")
        item, = inbox["items"]
        self.assertEqual((item["kind"], item["peer_id"], inbox["unread"]), ("message", self.aid, 1))
        await call(self.b, "inbox.read", request_id=item["id"])
        self.assertEqual((await call(self.b, "inbox.list"))["unread"], 0)
