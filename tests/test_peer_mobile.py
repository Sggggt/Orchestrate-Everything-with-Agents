"""Protocol 4 credential migration and host-side mobile authorization."""

import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import iroh

from oea import AgentDefinition
from oea.migration.upgrade import upgrade_state
from oea.runtime.host import Host
from oea.security.secrets import SecretVault, dpapi
from oea.web.mobile_iroh import Listen

from test_mobile import MobileClient
from projection_support import install_conversation_peer
from test_peer_transport import PeerCase, call, eventually


class PhoneRoleTests(MobileClient, PeerCase):
    async def add_computer(self):
        caller = await self.enterAsyncContext(Host(self.host.root.parent / "computer"))
        aid, bid = await self.pair(caller, self.host)
        return caller, aid, bid

    async def pair_phone(self, role, projects=None):
        self.params.update(role=role, project_ids=projects, remember=True)
        await self.start()
        phone = await iroh.Endpoint.bind(Listen(relay_mode="disabled").options())
        self.addAsyncCleanup(phone.close)
        reader, stream = await self.connect(pair=self.link["code"], phone=phone)
        ready = await self.read(reader)
        self.assertEqual(ready["type"], "ready")
        self.assertIs(ready["can_manage_inbox"], role == "owner")
        self.assertIs(ready["can_proxy_peers"], role == "owner" and projects is None)
        self.assertFalse(ready.get("can_grant_workspace", False))
        self.assertIs(ready["can_approve_provider"], role == "owner" and projects is None)
        self.assertIs(ready["can_manage_sessions"], role == "owner")
        return stream

    async def test_peer_phone_can_start_a_conversation_leave_and_rejoin_without_archiving(self):
        await self.host.agents.save(AgentDefinition(id="worker", name="Example", project_id="p"))
        await self.enable_agent(self.host, "p", "worker")
        peer = await self.pair_phone("peer")
        create = dict(project_id="p", name="Team", key=secrets.token_hex(16))
        session = (await self.rpc(peer, peer, "session.create", **create))["result"]
        self.assertEqual((await self.rpc(peer, peer, "session.create", **create))["result"], session)
        scope = {"session_id": session["id"], "project_id": "p"}
        instance = dict(**scope, agent_id="worker", key=secrets.token_hex(16))
        first = (await self.rpc(peer, peer, "instance.create", **instance))["result"]
        again = (await self.rpc(peer, peer, "instance.create", **instance))["result"]
        self.assertEqual(first, again)
        self.assertEqual((await call(self.host, "inbox.list"))["items"], [])
        blocked = await self.rpc(peer, peer, "session.archive", **scope, archived=True)
        self.assertEqual(blocked["code"], "PERMISSION_DENIED")
        self.assertEqual((await self.rpc(peer, peer, "chat", **scope))["type"], "result")
        self.assertEqual((await self.rpc(peer, peer, "group.leave", **scope))["type"], "result")
        self.assertEqual((await self.rpc(peer, peer, "chat", **scope))["type"], "error")
        self.assertEqual((await self.rpc(peer, peer, "group.join", **scope))["type"], "result")
        self.assertEqual((await self.rpc(peer, peer, "chat", **scope))["type"], "result")
        self.assertFalse((await self.host.sessions.get(session["id"]))["archived"])

    async def test_neither_phone_role_can_manage_host_agents_or_grant_legacy_workspaces(self):
        saved = await self.host.agents.save(AgentDefinition(id="worker", name="Example", project_id="p"))
        await self.enable_agent(self.host, "p", "worker")
        session = await self.host.sessions.create("p")
        instance = await self.host.instances.create(session["id"], "worker")
        original = await self.host.instances.get(instance["id"])
        agent = dict(project_id="p", agent_id="worker", revision=saved["revision"])
        thread = dict(project_id="p", session_id=session["id"], instance_id=instance["id"])
        for role in ("owner", "peer"):
            phone = await self.pair_phone(role)
            for op, params in (
                ("agent.archive", dict(agent, archived=True)),
                ("agent.update", dict(agent, name="Changed")),
                ("instance.model", dict(thread, model_ref=None, revision=1)),
                ("peers.workspace_grant", dict(agent, policy="allow", duration="hour")),
            ):
                with self.subTest(role=role, operation=op):
                    denied = await self.rpc(phone, phone, op, **params)
                    self.assertIn(denied["code"], {"PERMISSION_DENIED", "METHOD_NOT_FOUND"})
        self.assertEqual(await self.host.agents.get("worker"), saved)
        self.assertEqual(await self.host.instances.get(instance["id"]), original)
        self.assertFalse((await call(self.host, "inbox.list"))["items"])

    async def test_phone_filters_before_paginating_across_a_tied_boundary(self):
        _, peer_id, _ = await self.add_computer()
        phone = await self.pair_phone("owner")
        def insert(db):
            peer = {"peer_id": peer_id, "kind": "desktop"}
            self.host.peers.inbox.insert(db, peer, "approval", "Review", payload={"op": "projects.update", "project_id": "p"})
            for index in range(51):
                self.host.peers.inbox.insert(db, peer, str(index), str(index))
            db.execute("UPDATE inbox_items SET created_at=CASE WHEN kind='message' THEN 2 ELSE 1 END")
        await self.host.store.call(insert, transaction=True)
        page = (await self.rpc(phone, phone, "inbox.list"))["result"]
        self.assertEqual((page["unread"], len(page["items"])), (52, 50))
        tail = (await self.rpc(phone, phone, "inbox.list", cursor=page["cursor"]))["result"]
        self.assertEqual(len({item["id"] for item in page["items"] + tail["items"]}), 52)
        pending = (await self.rpc(phone, phone, "inbox.list", status="pending"))["result"]
        self.assertEqual([item["kind"] for item in pending["items"]], ["approval"])

    async def test_only_unrestricted_owner_can_change_projection_assets_reclaim_and_review(self):
        from oea import SkillSource

        caller, aid, bid = await self.add_computer()
        install_conversation_peer(self, caller)
        await call(caller, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid])
        await eventually(lambda: call(self.host, "peers.catalog"), lambda data: data["providers"])
        folder = self.host.root.parent / "project"
        folder.mkdir()
        await self.host.projects.create("Example", project_id="example", folder=folder, visibility="shared")
        scope = dict(project_id="example", session_id=(await self.host.sessions.create("example"))["id"])
        link = await call(self.host, "peers.project_provider", **scope, peer_id=aid, provider_id="codex",
                          idempotency_key=secrets.token_hex(16))
        skill = folder / "instructions"
        skill.mkdir()
        (skill / "SKILL.md").write_text("Check arithmetic", encoding="utf-8")
        await self.host.skills.register(SkillSource(id="check", project_id="example", path=skill))
        view = await call(self.host, "peers.provider_workspace", project_id="example", link_id=link["id"])
        args = dict(link_id=link["id"], action="update_workspace", idempotency_key=secrets.token_hex(16),
                    params=dict(expected_revision=view["workspace_revision"],
                                workspace=dict(skills=["check"], required=["check"], plugins=[], mcp_servers=[])))
        for phone in (await self.pair_phone("owner", ["example"]), await self.pair_phone("peer")):
            for op, params in (("peers.provider_action", args), ("peers.reclaim_provider", {"link_id": link["id"]}),
                               ("projects.git_review", {"project_id": "example"})):
                self.assertEqual((await self.rpc(phone, phone, op, **params))["code"], "PERMISSION_DENIED")
        owner = await self.pair_phone("owner")
        result = await self.rpc(owner, owner, "peers.provider_action", **args)
        self.assertEqual(result["result"]["workspace"]["skills"], ["check"])
        params = dict(scope, link_id=link["id"])
        history = await caller.peers.request(bid, "handoff.history", params)
        await caller.peers.request(bid, "handoff.take", dict(params, revision=history["revision"]), secrets.token_hex(16))
        self.assertTrue(self.host.peers.handoffs.controller(link["id"]))
        response = await self.rpc(owner, owner, "peers.reclaim_provider", link_id=link["id"])
        self.assertEqual(response["result"]["status"], "released")
        self.assertIsNone(self.host.peers.handoffs.controller(link["id"]))
        response = await self.rpc(owner, owner, "projects.git_review", project_id="p")
        self.assertEqual(response["result"]["state"], "no_folder")

    async def test_only_unrestricted_owner_receives_hosted_provider_security_prompts(self):
        install_conversation_peer(self, self.host)
        caller, aid, bid = await self.add_computer()
        folder = self.host.root.parent / "client-work"
        folder.mkdir()
        await caller.projects.create("Client", project_id="local", folder=folder, visibility="private")
        session = await caller.sessions.create("local")
        await call(self.host, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                   share_scope="selected_peers", peer_ids=[aid])
        link = await call(caller, "peers.project_provider", private=False, provider_id="codex", project_id="local",
                          peer_id=bid, session_id=session["id"], idempotency_key=secrets.token_hex(16))
        limited = await self.pair_phone("owner", ["p"])
        peer = await self.pair_phone("peer")
        owner = await self.pair_phone("owner")
        initial = (await self.rpc(owner, owner, "peers.hosted_providers"))["result"]["items"]
        self.assertIsNone(initial[0]["pending"])
        await call(caller, "peers.provider_action", link_id=link["id"], action="send",
                   params={"text": "start"}, idempotency_key=secrets.token_hex(16))
        await eventually(lambda: self.read(owner), lambda event: event.get("kind") == "peer_changed")

        async def prompts():
            result = await self.rpc(owner, owner, "peers.hosted_providers")
            return result["result"]["items"]

        item, = await eventually(prompts, lambda items: items and items[0].get("pending"))
        # The provider runs on the phone's paired computer. The caller owns only the projection.
        device, = (await self.rpc(owner, owner, "usage.summary"))["result"]["devices"]
        usage, = device["items"]
        self.assertEqual((device["id"], usage["provider"], usage["input_tokens"], usage["output_tokens"]),
                         ("local", "codex", 80, 20))
        self.assertEqual((await self.rpc(limited, limited, "usage.summary", project_id="p"))["result"]["devices"][0]["items"], [])
        self.assertEqual((await self.rpc(peer, peer, "usage.summary"))["code"], "PERMISSION_DENIED")
        await call(self.host, "usage.configure", peer_id=aid, shared=True)
        page = await eventually(lambda: call(caller, "usage.summary"), lambda data: len(data["devices"]) == 2)
        self.assertEqual({d["id"]: d["items"] for d in page["devices"]}, {"local": [], bid: [usage]})
        decision = dict(dir_token=item["dir_token"], request_id=item["pending"]["id"], allow=False)
        for phone in (limited, peer):
            for op, params in (("peers.hosted_providers", {}), ("peers.provider_decide", decision)):
                self.assertEqual((await self.rpc(phone, phone, op, **params))["code"], "PERMISSION_DENIED")
        self.assertEqual((await self.rpc(owner, owner, "peers.provider_decide", **decision))["type"], "result")
        await eventually(lambda: call(caller, "peers.provider_action", link_id=link["id"], action="history"),
                         lambda page: any("decline" in item["text"] for item in page["items"]))

    async def test_unrestricted_phone_can_read_cached_group_history_but_cannot_send_offline(self):
        remote, remote_id, _ = await self.add_computer()
        await remote.projects.create("Team", project_id="team", visibility="shared")
        session = await remote.sessions.create("team")
        scope = dict(project_id="team", session_id=session["id"])
        await remote.peers.publish()
        await self.catalog(self.host, "team")
        owner = await self.pair_phone("owner")
        read = dict(peer_id=remote_id, operation="messages.list", params=scope)
        self.assertEqual((await self.rpc(owner, owner, "peers.request", **read))["result"]["items"], [])
        board = next(row for row in (await remote.boards.list(**scope))["items"] if row["scope"] == "session")
        await call(remote, "messages.send", spec={"board_id": board["id"], "content": "Update",
                                                  "idempotency_key": secrets.token_hex(16)})
        await eventually(lambda: self.read(owner), lambda event: event.get("kind") == "peer_changed")
        online = (await self.rpc(owner, owner, "peers.request", **read))["result"]
        self.assertEqual([item["text"] for item in online["items"]], ["Update"])
        await call(self.host, "peers.update", peer_id=remote_id, action="pause")
        cached = (await self.rpc(owner, owner, "peers.request", **read))["result"]
        self.assertEqual(cached, dict(online, offline=True))
        blocked = await self.rpc(owner, owner, "peers.request", peer_id=remote_id, operation="messages.send",
                                 params={**scope, "text": "Later"}, idempotency_key=secrets.token_hex(16))
        self.assertEqual(blocked["code"], "PEER_OFFLINE")
        self.assertEqual(len((await remote.messages.list(board["id"], project_id="team"))["items"]), 1)

    async def test_rejected_confirmation_does_not_create_a_mobile_record(self):
        await self.start()
        reader, _ = await self.connect(pair=self.link["code"], approve=False)
        self.assertIsNone(reader)
        state = await self.host.registry.call("peers.list")
        self.assertEqual(state["items"], [])
        self.assertIsNone(state["invitation"])

    async def test_dual_roles_partial_owner_scope_and_concurrent_approval(self):
        await self.host.projects.create("Other", project_id="q", visibility="shared")
        await self.host.projects.create("Private", project_id="r", visibility="private")
        for project in ("p", "q"):
            await self.host.agents.save(AgentDefinition(id=project, name="Example", project_id=project))
        owner = await self.pair_phone("owner", ["p", "r"])
        peer = await self.pair_phone("peer")
        for phone, visible in ((owner, {"p", "r"}), (peer, {"p", "q"})):
            result = await self.rpc(phone, phone, "projects")
            self.assertEqual({row["id"] for row in result["result"]["items"]}, visible)
            self.assertEqual((await self.rpc(phone, phone, "peers.catalog"))["code"], "PERMISSION_DENIED")
        self.assertEqual((await self.rpc(peer, peer, "inbox.list"))["code"], "PERMISSION_DENIED")
        self.assertEqual((await self.rpc(owner, owner, "agents", project_id="q"))["code"], "PERMISSION_DENIED")
        self.assertEqual((await self.rpc(peer, peer, "agents", project_id="r"))["code"], "PERMISSION_DENIED")
        caller, _, bid = await self.add_computer()
        requests = {}
        for project in ("p", "q"):
            current = await self.host.projects.get(project)
            pending = await call(caller, "peers.request", peer_id=bid, operation="projects.update",
                                 params=dict(project_id=project, name="Renamed", expected_revision=current["revision"]),
                                 idempotency_key=secrets.token_hex(16))
            self.assertEqual(pending["status"], "awaiting_approval")
            requests[project] = pending["request_id"]
        inbox = (await self.rpc(owner, owner, "inbox.list"))["result"]
        self.assertEqual(inbox["unread"], 1)
        self.assertEqual([item["id"] for item in inbox["items"]], [requests["p"]])
        for phone, project in ((owner, "q"), (peer, "p")):
            denied = await self.rpc(phone, phone, "inbox.resolve", request_id=requests[project], approve=True)
            self.assertIn(denied["code"], ("NOT_FOUND", "PERMISSION_DENIED"))
        decision = {"request_id": requests["p"], "approve": True}
        desktop, mobile = await asyncio.gather(self.host.registry.call("inbox.resolve", decision, user_initiated=True),
                                               self.rpc(owner, owner, "inbox.resolve", **decision))
        self.assertEqual(desktop["status"], "approved")
        self.assertEqual(mobile["result"]["status"], "approved")
        self.assertEqual((await self.host.projects.get("p"))["name"], "Renamed")
        self.assertEqual((await self.host.projects.get("q"))["name"], "Other")


class RememberedPhoneTests(MobileClient, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="oea-phone-upgrade-")))
        self.phone = await iroh.Endpoint.bind(Listen(relay_mode="disabled").options())
        self.addAsyncCleanup(self.phone.close)
        self.token = secrets.token_hex(32)

    async def test_migrated_phone_reconnects_without_expanding_project_scope(self):
        source, target = self.root / "old", self.root / "new"
        source.mkdir()
        text = Path(__file__).parents[1].joinpath("src/oea/storage/schema-v8.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
            db.executescript(text)
            db.executemany("INSERT INTO metadata VALUES(?,?)", [
                ("protocol_version", "8.0"), ("schema_revision", "17"),
                ("schema_sha256", hashlib.sha256(text.encode()).hexdigest())])
            db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Example',1),('q','Other',2)")

        endpoint = await iroh.Endpoint.bind(Listen(relay_mode="disabled").options())
        try:
            address = next(value for value in endpoint.bound_sockets() if not value.startswith("["))
            self.addr = iroh.EndpointAddr(endpoint.id(), None, ["127.0.0.1:" + address.rsplit(":", 1)[1]])
            key = endpoint.secret_key().to_bytes()
        finally:
            await endpoint.close()
        del endpoint
        digest = hashlib.sha256(self.token.encode()).digest()
        pair = {"spec": {"relay_mode": "disabled", "relay_urls": [], "remember": True, "project_ids": ["p"]},
                "id": secrets.token_hex(12), "projects": {"p": 1}, "endpoint": key.hex(), "address": address,
                "token": digest.hex(), "phone": str(self.phone.id())}
        data = json.dumps(pair).encode()
        vault = SecretVault(source)
        encrypted = vault.fernet.encrypt(data) if vault.fernet else dpapi(data)
        legacy = source / "mobile-pair.enc"
        legacy.write_bytes(encrypted)

        upgrade_state(source, target=target, apply=True)
        self.assertEqual(legacy.read_bytes(), encrypted)
        self.assertFalse((target / "mobile-pair.enc").exists())
        self.assertTrue((target / "peer-keys.enc").is_file())
        if os.name != "nt":
            self.assertEqual((target / "peer.key").stat().st_mode & 0o777, 0o600)
        for filename in ("oea.sqlite", "peer-keys.enc"):
            contents = (target / filename).read_bytes()
            self.assertFalse(any(value in contents for value in (key, key.hex().encode(), self.token.encode())))
        with closing(sqlite3.connect(target / "oea.sqlite")) as db:
            row, = db.execute("SELECT peer_id,role,inbound_token_digest FROM peers").fetchall()
            self.assertEqual(row[:2], (str(self.phone.id()), "owner"))
            self.assertTrue(row[2] == digest)
            self.assertEqual(db.execute("SELECT DISTINCT visibility FROM projects").fetchall(), [("private",)])
        self.host = await self.enterAsyncContext(Host(target))
        r, w = await self.connect()
        self.assertEqual((await self.read(r))["type"], "ready")
        page = (await self.rpc(r, w, "projects"))["result"]
        self.assertEqual([row["id"] for row in page["items"]], ["p"])
        self.assertEqual((await self.rpc(r, w, "sessions", project_id="q"))["code"], "PERMISSION_DENIED")
