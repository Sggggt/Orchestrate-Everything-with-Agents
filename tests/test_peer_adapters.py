"""Adapter negotiation and restricted project conversations over real QUIC and CLI pipes."""

import os
from pathlib import Path
import platform
import secrets
import sys
from unittest.mock import patch

import iroh

from oea.contracts.errors import RuntimeFault
from oea.plugins.providers.client import Client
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
        self.folder = self.root / "project"
        self.folder.mkdir()
        await self.b.projects.create("Host", project_id="p", folder=self.folder)
        await self.share(self.b, "p", approval=False)
        session = await self.b.sessions.create("p")
        self.scope = {"project_id": "p", "session_id": session["id"]}
        self.board = next(row["id"] for row in (await self.b.boards.list(**self.scope))["items"]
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
        # Old peers do not send the workspace version. Reject them on the
        # receiving Host even when their product has a supported native build.
        connection = self.a.peers.connections[self.bid]
        request = dict(self.scope, provider_id=provider, board_id=self.board, private=False)
        for extra in ({}, {"launch_mode": "turbo"}, {"workspace_protocol": 0, "environment": {}}):
            with self.subTest(extra=extra), self.assertRaises(RuntimeFault) as old:
                await connection.call("provider.project", request | extra, secrets.token_hex(16))
            self.assertEqual(old.exception.code, "PROVIDER_UNSUPPORTED")
        page = await eventually(lambda: call(self.a, "peers.catalog"), lambda p: p["providers"])
        advertised, = page["providers"]
        profile = self.b.providers.registry[provider].spec.workspace
        if profile and platform.system() in profile.builds and platform.system() in profile.targets:
            self.assertTrue(advertised["available"])
            self.assertEqual(set(advertised["disabled"]), set(profile.disabled))
            # Exercise the version check with a mismatched worker handshake.
            # No session creation or callback may follow that handshake.
            startup = dict(request, workspace_protocol=1, binding="temporary", environment={"os": platform.system()})
            async def mismatch(method, **kwargs):
                self.assertEqual(method, "bind_workspace")
                return {"build": "unlisted-version", "account": "test"}
            with patch.object(Client, "call", side_effect=mismatch) as invoked:
                with self.assertRaises(RuntimeFault) as refused:
                    await connection.call("provider.project", startup, secrets.token_hex(16))
                self.assertEqual(refused.exception.code, "PROVIDER_UNSUPPORTED")
                invoked.assert_awaited_once_with("bind_workspace", environment=startup["environment"])
        else:
            self.assertFalse(advertised["available"])
            with self.assertRaises(RuntimeFault) as unsupported:
                await call(self.a, "peers.project_provider", provider_id=provider, peer_id=self.bid, **self.scope,
                           private=False, idempotency_key=secrets.token_hex(16))
            self.assertEqual(unsupported.exception.code, "PROVIDER_UNSUPPORTED")
        self.assertFalse(self.b.peers.projections.workers)
        new = dict(peer_id=self.bid, operation="provider.new", params=dict(self.scope, provider_id=provider,
                   private=False), idempotency_key=secrets.token_hex(16))
        link = await call(self.a, "peers.request", **new)
        self.assertEqual(await call(self.a, "peers.request", **new), link)
        worker, = self.b.peers.projections.workers.values()
        self.assertEqual(worker.directory, self.folder)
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
            return await call(self.a, "peers.request", peer_id=self.bid, operation="provider." + kind,
                              params=dict(params, dir_token=link["dir_token"]), idempotency_key=secrets.token_hex(16))

        async def history():
            return await action("history")

        async def answer(text, count=1):
            await eventually(history, lambda page: sum(item.get("text") == text and item["role"] == "assistant"
                                                       for item in page["items"]) == count)

        async def pending_wake(spec):
            sent = await call(self.b, "messages.send", spec=spec)
            await eventually(lambda: self.b.messages.get(sent["id"], project_id="p"),
                             lambda item: any(issue["reason"] == "WAKE_PENDING" for issue in item["issues"]))
            return sent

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
            wake = dict(board_id=self.board, content="Continue after review", external_mentions=[worker.member],
                        idempotency_key=secrets.token_hex(16))
            queued = await pending_wake(wake)
            self.assertTrue((await call(self.b, "messages.send", spec=wake))["reused"])
            later = dict(wake, idempotency_key=secrets.token_hex(16))
            second = await pending_wake(later)
            self.assertEqual((await proxy("members.inbox"))["unread_mentions"]["count"], 2)
            read = await proxy("members.mark_read", position=queued["position"])
            self.assertEqual(read["unread_mentions"]["count"], 1)
            self.assertEqual(read["unread_mentions"]["recent"][0]["position"], second["position"])
            self.assertEqual((await call(self.b, "messages.send", spec=wake))["issues"], [])
            wake = later
        selection = "Yes" if provider == "claude-code" else "Example"
        await action("answer", request_id=form["id"], answers={question["id"]: [selection]})
        await answer("allowed")
        if provider != "antigravity":
            await answer("ok", 2)
            self.assertEqual((await call(self.b, "messages.send", spec=wake))["issues"], [])
        async def prompts():
            return (await self.rpc(phone, phone, "peers.hosted_providers"))["result"]["items"]

        async def approve(text, count):
            await action("send", text=text)
            page = await eventually(history, lambda page: page["waiting_for_owner"])
            self.assertEqual(page["pending"], [])
            prompt, = await eventually(prompts, lambda items: items and items[0].get("pending"))
            request_id = prompt["pending"]["id"]
            self.assertNotIn(request_id, str(page))
            with self.assertRaises(RuntimeFault):
                await action("answer", request_id=request_id, answers={})
            result = await self.rpc(phone, phone, "peers.provider_decide", dir_token=prompt["dir_token"],
                                    request_id=request_id, allow=True)
            self.assertEqual(result["type"], "result")
            await answer("allowed", count)

        if provider == "claude-code":
            await approve("edit", 2)
            await action("send", text="outside")
            await answer("denied")
        await approve("security", 3 if provider == "claude-code" else 2)
        if provider == "claude-code":
            await action("send", text="business")
            await eventually(history, lambda page: page["pending"])
            revoke = await pending_wake(dict(wake, idempotency_key=secrets.token_hex(16)))
        await call(self.b, "peers.set_provider_sharing", provider_id=provider, visibility="private",
                   share_scope="all_peers", peer_ids=[])
        self.assertTrue(worker.closed)
        if provider == "claude-code":
            final = await eventually(lambda: self.b.messages.get(revoke["id"], project_id="p"),
                                     lambda m: m["issues"] and m["issues"][0]["reason"] != "WAKE_PENDING")
            self.assertEqual(final["issues"][0]["reason"], "WAKE_UNCONFIRMED")
        with self.assertRaises(RuntimeFault):
            await history()
        with self.assertRaises(RuntimeFault):
            await proxy("messages.list", board_id=self.board)
        with self.assertRaises(RuntimeFault):
            await action("delete")
        self.assertTrue(self.folder.is_dir())

    async def test_antigravity(self):
        await self.exercise("antigravity")

    async def test_claude_code(self):
        await self.exercise("claude-code")

    async def test_deepseek_harness(self):
        await self.exercise("deepseek-harness")

    async def test_hermes(self):
        await self.exercise("hermes")
