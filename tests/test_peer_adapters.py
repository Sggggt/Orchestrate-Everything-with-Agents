"""Real adapter workers and QUIC projection with deterministic native CLI peers."""

import os
from pathlib import Path
import secrets
import sys
from unittest.mock import patch

import iroh

from oea.contracts.errors import RuntimeFault
from oea.web.mobile_iroh import Listen
from scripts.build_agent_plugins import build
from test_mobile import MobileClient
from test_peer_transport import PeerCase, call, eventually


def command(spec):
    fixtures = Path(__file__).with_name("fixtures")
    prefix = (sys.executable, "-I", "-B", "-u")
    if spec.id == "claude-code":
        return (*prefix, str(fixtures / "peer_claude.py"))
    if spec.id in {"hermes", "deepseek-harness", "antigravity"}:
        return (*prefix, str(fixtures / "peer_acp.py"), spec.id)
    return None


class ProjectedAdapterTests(PeerCase, MobileClient):
    async def open_host(self, name):
        return await super().open_host(name, allow_commands=name == "b")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(patch("oea.plugins.providers.catalog.command", command))
        self.enterContext(patch.dict(os.environ, {"HERMES_HOME": str(self.root / "hermes")}))
        await self.a.projects.create("Client", project_id="p", visibility="shared")
        session = await self.a.sessions.create("p")
        self.scope = {"project_id": "p", "session_id": session["id"]}
        self.board = next(row["id"] for row in (await self.a.boards.list(**self.scope))["items"]
                          if row["scope"] == "session")
        self.aid, self.bid = await self.pair(self.a, self.b)

    async def connect_owner(self):
        self.host = self.b
        self.phone = await iroh.Endpoint.bind(Listen(relay_mode="disabled").options())
        self.addAsyncCleanup(self.phone.close)
        invite = await call(self.b, "peers.invite", kind="mobile", relay_mode="disabled")
        endpoint = self.b.peers.network.endpoint
        address = next(value for value in endpoint.bound_sockets() if not value.startswith("["))
        self.addr = iroh.EndpointAddr(endpoint.id(), None, ["127.0.0.1:" + address.rsplit(":", 1)[1]])
        self.token = secrets.token_hex(32)
        r, phone = await self.connect(pair=invite["code"])
        self.assertTrue((await self.read(r))["can_approve_provider"])
        return phone

    async def exercise(self, provider):
        if provider in {"deepseek-harness", "hermes"}:
            output = self.root / "optional"
            build(output)
            archive, = (output / "packages").glob(f"provider-{provider}-*.zip")
            self.assertTrue((await self.b.plugins.install(str(archive), "install-" + provider))["enabled"])
        devices = await call(self.b, "peers.list")
        self.assertIn(provider, {row["id"] for row in devices["supported_providers"]})
        phone = await self.connect_owner()
        await call(self.b, "peers.set_provider_sharing", provider_id=provider, visibility="shared",
                   share_scope="selected_peers", peer_ids=[self.aid])
        create = dict(provider_id=provider, peer_id=self.bid, **self.scope, idempotency_key=secrets.token_hex(16))
        with self.assertRaises(RuntimeFault):
            await call(self.a, "peers.request", peer_id=self.bid, operation="provider.project",
                       params={**self.scope, "provider_id": provider, "board_id": self.board, "launch_mode": "turbo"},
                       idempotency_key=secrets.token_hex(16))
        link = await call(self.a, "peers.project_provider", private=False, **create)
        self.assertEqual(await call(self.a, "peers.project_provider", private=False, **create), link)
        worker, = self.b.peers.projections.workers.values()
        self.assertTrue(worker.directory.is_relative_to(self.b.root))
        self.assertTrue(worker.directory.is_dir())
        self.assertNotIn(str(worker.directory), str(link))
        with self.assertRaises(RuntimeFault):
            await call(self.a, "peers.request", peer_id=self.bid, operation="provider.configure",
                       params={"dir_token": worker.worker, "option": "permission", "value": "full"},
                       idempotency_key=secrets.token_hex(16))

        async def proxy(operation, **params):
            return await self.b.registry.call("peers.projected_mcp",
                {"route": worker.projection, "operation": operation, "params": params},
                agent_name=worker.registration.spec.name, provider_thread_id=worker.thread_id)

        with self.assertRaises(RuntimeFault):
            await proxy("projects.list")
        with self.assertRaises(RuntimeFault):
            await proxy("messages.list", board_id="other")
        reply = await proxy("messages.send", spec={"board_id": self.board, "content": "Shared message",
                                                  "idempotency_key": secrets.token_hex(16)})
        message, = (await proxy("messages.list", board_id=self.board))["items"]
        self.assertEqual((message["id"], message["content"]), (reply["id"], "Shared message"))

        async def action(kind, **params):
            return await call(self.a, "peers.provider_action", link_id=link["id"], action=kind, params=params,
                              idempotency_key=secrets.token_hex(16))

        async def history():
            return await call(self.a, "peers.provider_action", link_id=link["id"], action="history")

        async def answer(text, count=1):
            await eventually(history, lambda page: sum(item.get("text") == text and item["role"] == "assistant"
                                                       for item in page["items"]) == count)

        await action("send", text="hello")
        await answer("ok")
        if provider != "claude-code":
            self.assertEqual((await action("children"))["items"], [])
            await action("send", text="children")
            await answer("child reported")
            child, = (await action("children"))["items"]
            page = await action("child_history", child_id=child["id"])
            self.assertEqual([entry["text"] for entry in page["items"]], ["review ready"])
        await action("send", text="business")
        page = await eventually(history, lambda page: page["pending"])
        form, = page["pending"]
        question, = form["questions"]
        if provider != "antigravity":
            members = (await self.a.members.list(**self.scope))["items"]
            member, = [m for m in members if m["kind"] == "remote_provider"]
            wake = dict(board_id=self.board, content="Continue after review", external_mentions=[member["id"]],
                        idempotency_key=secrets.token_hex(16))
            queued = await call(self.a, "messages.send", spec=wake)
            self.assertEqual(queued["issues"][0]["reason"], "WAKE_PENDING")
            self.assertTrue((await call(self.a, "messages.send", spec=wake))["reused"])
            later = dict(wake, idempotency_key=secrets.token_hex(16))
            second = await call(self.a, "messages.send", spec=later)
            self.assertEqual((await proxy("members.inbox"))["unread_mentions"]["count"], 2)
            read = await proxy("members.mark_read", position=queued["position"])
            self.assertEqual(read["unread_mentions"]["count"], 1)
            self.assertEqual(read["unread_mentions"]["recent"][0]["position"], second["position"])
            self.assertEqual((await call(self.a, "messages.send", spec=wake))["issues"], [])
            wake = later
        selection = "Yes" if provider == "claude-code" else "Example"
        await action("answer", request_id=form["id"], answers={question["id"]: [selection]})
        await answer("allowed")
        if provider != "antigravity":
            await answer("ok", 2)
            self.assertEqual((await call(self.a, "messages.send", spec=wake))["issues"], [])
        if provider == "claude-code":
            await action("send", text="edit")
            await answer("allowed", 2)
            await action("send", text="outside")
            await answer("denied")
        await action("send", text="security")
        page = await eventually(history, lambda page: page["waiting_for_owner"])
        self.assertEqual(page["pending"], [])

        async def prompts():
            return (await self.rpc(phone, phone, "peers.hosted_providers"))["result"]["items"]

        prompt, = await eventually(prompts, lambda items: items and items[0].get("pending"))
        request_id = prompt["pending"]["id"]
        self.assertNotIn(request_id, str(page))
        with self.assertRaises(RuntimeFault):
            await action("answer", request_id=request_id, answers={})
        result = await self.rpc(phone, phone, "peers.provider_decide", dir_token=prompt["dir_token"],
                                request_id=request_id, allow=True)
        self.assertEqual(result["type"], "result")
        await answer("allowed", 3 if provider == "claude-code" else 2)
        if provider == "claude-code":
            await action("send", text="business")
            await eventually(history, lambda page: page["pending"])
            revoke = await call(self.a, "messages.send", spec=dict(wake, idempotency_key=secrets.token_hex(16)))
            self.assertEqual(revoke["issues"][0]["reason"], "WAKE_PENDING")
        await call(self.b, "peers.set_provider_sharing", provider_id=provider, visibility="private",
                   share_scope="all_peers", peer_ids=[])
        self.assertTrue(worker.closed)
        if provider == "claude-code":
            final = await eventually(lambda: self.a.messages.get(revoke["id"], project_id="p"),
                                     lambda m: m["issues"] and m["issues"][0]["reason"] != "WAKE_PENDING")
            self.assertEqual(final["issues"][0]["reason"], "WAKE_UNCONFIRMED")
        with self.assertRaises(RuntimeFault):
            await history()
        with self.assertRaises(RuntimeFault):
            await proxy("messages.list", board_id=self.board)
        await call(self.a, "peers.update", peer_id=self.bid, action="pause")
        await self.online(self.b, self.aid, False)
        self.assertEqual((await action("delete"))["status"], "queued_offline")
        self.assertTrue(worker.directory.is_dir())
        await call(self.a, "peers.update", peer_id=self.bid, action="connect")
        await self.online(self.a, self.bid)
        await eventually(lambda: self.a.store.call(lambda db: db.execute("SELECT COUNT(*) n FROM peer_pending_cleanups")
                                                    .fetchone()["n"]), lambda count: count == 0)
        self.assertFalse(worker.directory.exists())

    async def test_antigravity(self):
        await self.exercise("antigravity")

    async def test_claude_code(self):
        await self.exercise("claude-code")

    async def test_deepseek_harness(self):
        await self.exercise("deepseek-harness")

    async def test_hermes(self):
        await self.exercise("hermes")
