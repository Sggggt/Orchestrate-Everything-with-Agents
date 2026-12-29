"""Real iroh connections on disposable state, with the workbench's local API."""

import asyncio
import base64
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import iroh

from oea.web.app import create_app
from oea.web.mobile import PAIR_ATTEMPTS, PAIR_SECONDS
from oea.web.mobile_iroh import ALPN, Listen, _IrohStream
from test_mobile_auth import ClientAuth


class MobileClient:
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name) / "host")
        await self.enterAsyncContext(self.app.router.lifespan_context(self.app))
        self.host = self.app.state.host
        self.http = await self.enterAsyncContext(httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
            base_url="http://localhost", headers={"Authorization": "Bearer " + self.app.state.token}))
        await self.host.projects.create("Sample", project_id="p", visibility="shared")
        self.session = (await self.host.sessions.create("p"))["id"]
        self.scope = {"project_id": "p", "session_id": self.session}
        self.params = {"relay_mode": "disabled"}
        self.phone = await iroh.Endpoint.bind(Listen(**self.params).options())
        self.addAsyncCleanup(self.phone.close)

    async def start(self):
        result = await self.http.post("/api/ui/mobile", json=self.params)
        self.assertEqual(result.status_code, 200, result.text[:120])
        self.link = result.json()["result"]
        self.token = secrets.token_hex(32)
        prefix, payload, code = self.link["invitation"].split("|")
        self.assertEqual((prefix, code), ("OEA4", self.link["code"]))
        invite = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        self.assertEqual(invite["relay_mode"], "disabled")
        self.assertEqual(invite["relay_urls"], [])
        addr = iroh.EndpointTicket.from_string(invite["ticket"]).endpoint_addr()
        self.assertIsNone(addr.relay_url())
        self.assertTrue(addr.direct_addresses())
        # Exercise real QUIC without depending on the route to this machine's external interfaces.
        sockets = self.app.state.mobile.link.server.bound_sockets()
        port = next(s.rsplit(":", 1)[1] for s in sockets if not s.startswith("["))
        self.addr = iroh.EndpointAddr(addr.id(), None, ["127.0.0.1:" + port])

    async def proof_reply(self, stream, phone, approve):
        reply = asyncio.create_task(self.read(stream))
        try:
            while not reply.done():
                state = await self.host.registry.call("peers.list", user_initiated=True)
                pending = next((row for row in state["pending"] if row["peer_id"] == str(phone.id())), None)
                if pending:
                    self.assertEqual(pending["kind"], "mobile")
                    self.assertNotIn(str(phone.id()), {row["peer_id"] for row in state["items"]})
                    await self.host.registry.call("peers.confirm", {"request_id": pending["request_id"],
                                                                   "approve": approve}, user_initiated=True)
                    break
                await asyncio.wait([reply], timeout=0.025)
            return await reply
        finally:
            if not reply.done():
                reply.cancel()
                await asyncio.gather(reply, return_exceptions=True)

    async def connect(self, *, pair=None, token=None, version=4, substitute=False, phone=None, approve=True):
        phone = phone or self.phone
        connection = await asyncio.wait_for(phone.connect(self.addr, ALPN), 8)
        w = _IrohStream(connection, await connection.open_bi())
        self.addCleanup(w.close)
        rid, token = secrets.token_hex(16), token or self.token

        async def send(data):
            w.write(json.dumps(data).encode() + b"\n")
            await w.drain()
        await send({"type": "hello", "rid": rid, "version": version})
        if version != 4:
            return w, w
        hello = await self.read(w)
        if hello["type"] == "denied":
            return None, w
        sid = hello["sid"]
        auth = ClientAuth(pair, token, rid, sid, str(connection.remote_id()), str(phone.id()))
        if (pair is None) != ("B" not in hello["challenge"]):
            proof = {}
        else:
            proof = await asyncio.to_thread(auth.prove, hello["challenge"])
        await send({"type": "proof", "rid": rid, "sid": sid, "proof": proof})
        proof = await self.proof_reply(w, phone, approve) if pair is not None else await self.read(w)
        if proof["type"] == "denied":
            return None, w
        auth.verify(proof["response"])
        await send({"version": 4, "box": token if substitute else auth.seal("device", token)})
        return w, w

    async def read(self, reader):
        return json.loads(await asyncio.wait_for(reader.readline(), 5))

    async def send(self, w, op, **args):
        identity = secrets.token_hex(16)
        w.write(json.dumps({"id": identity, "op": op, "args": args}).encode() + b"\n")
        await w.drain()
        return identity

    async def rpc(self, r, w, op, **args):
        identity = await self.send(w, op, **args)
        while True:
            frame = await self.read(r)
            if frame["type"] != "event":
                self.assertEqual(frame["id"], identity)
                return frame


class MobileTest(MobileClient, unittest.IsolatedAsyncioTestCase):
    async def test_pair_host_and_switch_projects_without_repairing(self):
        await self.start()
        self.assertEqual(self.link["state"], "pairing")
        self.assertEqual(self.link["version"], 4)
        code = self.link["code"]
        r, _ = await self.connect(pair=code, version=3)
        self.assertEqual((await self.read(r))["type"], "denied")
        self.assertRegex(code, r"^[0-9]{6}$")
        bad, _ = await self.connect(pair=f"{(int(code)+1)%1000000:06}")
        self.assertIsNone(bad)
        rogue, _ = await self.connect(pair=code, substitute=True)
        self.assertEqual((await self.read(rogue))["type"], "denied")
        self.assertIsNone((await self.host.registry.call("peers.list"))["invitation"])
        await self.start()
        code = self.link["code"]
        r, w = await self.connect(pair=code)
        self.assertEqual((await self.read(r))["type"], "ready")
        rejected, _ = await self.connect(pair=code)
        self.assertIsNone(rejected)
        status = (await self.http.get("/api/ui/mobile")).json()["result"]
        self.assertTrue(status["online"])
        self.assertEqual(status["state"], "online-direct")
        self.assertNotIn("invitation", status)
        self.assertNotIn("code", status)
        self.assertNotIn("matrix", status)
        await self.host.projects.create("Other", project_id="other")
        ids = {await self.send(w, "projects"), await self.send(w, "sessions", project_id="p")}
        frames = [await self.read(r), await self.read(r)]
        self.assertEqual({frame["id"] for frame in frames}, ids)
        self.assertEqual({row["id"] for frame in frames for row in frame["result"]["items"]},
                         {"p", "other", self.session})
        created = (await self.rpc(r, w, "session.create", project_id="other", name="New", key=secrets.token_hex(16)))["result"]
        second = {"project_id": "other", "session_id": created["id"]}
        send = self.scope | {"text": "Hello", "key": secrets.token_hex(16)}
        first = (await self.rpc(r, w, "chat.send", **send))["result"]
        w.close()
        await w.connection.closed()
        rogue, _ = await self.connect(token=secrets.token_hex(32))
        self.assertIsNone(rogue)
        r, w = await self.connect()
        self.assertEqual((await self.read(r))["type"], "ready")
        self.assertEqual((await self.rpc(r, w, "chat.send", **send))["result"]["id"], first["id"])
        self.assertEqual((await self.rpc(r, w, "chat", **second))["result"]["items"], [])
        self.assertEqual((await self.rpc(r, w, "chat", project_id="other", session_id=self.session))["type"], "error")
        self.assertEqual((await self.rpc(r, w, "host.status"))["type"], "error")
        self.assertEqual((await self.rpc(r, w, "watch", **second))["type"], "result")
        board = (await self.host.boards.list(**second))["items"][0]
        await self.host.registry.call("messages.send", {"spec": {"board_id": board["id"], "content": "Update",
                                     "idempotency_key": "from-desktop"}}, user_initiated=True)
        event = await self.read(r)
        self.assertEqual((event["type"], event["area"], event["session_id"]), ("event", "chat", created["id"]))
        stopped = await self.http.delete("/api/ui/mobile/" + self.link["id"])
        self.assertEqual(stopped.status_code, 200)
        self.assertEqual((await self.read(r))["type"], "revoked")
        await asyncio.wait_for(w.connection.closed(), 3)

    async def test_scoped_pair_survives_restart_and_revocation_is_final(self):
        await self.host.projects.create("Private", project_id="other")
        self.params.update(remember=True, project_ids=["p"])
        await self.start()
        r, w = await self.connect(pair=self.link["code"])
        self.assertEqual((await self.read(r))["type"], "ready")
        path = self.host.root / "peer-keys.enc"
        self.assertFalse((self.host.root / "mobile-pair.enc").exists())
        self.assertFalse(self.token.encode() in path.read_bytes())
        w.close()
        await w.connection.closed()
        await self.host.peers.close()
        await asyncio.sleep(0)
        await self.app.state.mobile.restore()
        self.assertFalse(self.app.state.mobile.restore_error)
        r, w = await self.connect()
        self.assertEqual((await self.read(r))["type"], "ready")
        page = (await self.rpc(r, w, "projects"))["result"]
        self.assertEqual(page["items"], [{"id": "p", "name": "Sample"}])
        for method in ("sessions", "provider.list"):
            self.assertEqual((await self.rpc(r, w, method, project_id="other"))["code"], "PERMISSION_DENIED")
        self.assertEqual((await self.rpc(r, w, "disconnect"))["result"], {"stopped": True})
        state = await self.host.registry.call("peers.list", user_initiated=True)
        self.assertNotIn(str(self.phone.id()), {p["peer_id"] for p in state["items"] if p["state"] == "active"})

    async def test_archive_does_not_revoke_host_and_phone_can_disconnect(self):
        for override in ({"mode": "direct"}, {"relay_mode": "unknown"}, {"relay_mode": "custom"},
                         {"relay_urls": ["https://relay.example.com"]}, self.scope):
            response = await self.http.post("/api/ui/mobile", json=self.params | override)
            self.assertGreaterEqual(response.status_code, 400)
        await self.start()
        r, w = await self.connect(pair=self.link["code"])
        self.assertEqual((await self.read(r))["type"], "ready")
        await self.host.sessions.set_archived(self.session, "p", True)
        self.assertEqual((await self.rpc(r, w, "chat.send", **self.scope,
                         text="Blocked", key=secrets.token_hex(16)))["type"], "error")
        self.assertEqual((await self.rpc(r, w, "sessions", project_id="p"))["result"]["items"][0]["archived"], True)
        self.assertEqual((await self.rpc(r, w, "disconnect"))["result"], {"stopped": True})
        await asyncio.wait_for(w.connection.closed(), 3)
        self.assertNotIn("id", (await self.http.get("/api/ui/mobile")).json()["result"])

    async def test_simultaneous_pairing_and_wrong_endpoint_rejected_before_stream(self):
        await self.start()
        other = await iroh.Endpoint.bind(Listen(**self.params).options())
        self.addAsyncCleanup(other.close)

        async def attempt(phone):
            reader, stream = await self.connect(pair=self.link["code"], phone=phone)
            accepted = reader and (await self.read(reader))["type"] == "ready"
            return phone, stream, bool(accepted)

        results = await asyncio.gather(attempt(self.phone), attempt(other))
        self.assertEqual(sum(ok for _, _, ok in results), 1)
        phone, stream, _ = next(item for item in results if item[2])
        wrong = next(peer for peer, _, ok in results if not ok)
        self.assertEqual(self.app.state.mobile.link.paired_endpoint_id, str(phone.id()))
        rejected = await asyncio.wait_for(wrong.connect(self.addr, ALPN), 3)
        await asyncio.wait_for(rejected.closed(), 3)
        stream.write(b'{"ping":1}\n')
        await stream.drain()
        self.assertEqual(await self.read(stream), {"type": "pong"})
        resumed, _ = await self.connect(phone=phone)
        self.assertEqual((await self.read(resumed))["type"], "ready")
        await asyncio.wait_for(stream.connection.closed(), 3)

    async def test_attempt_exhaustion_expiration_and_restart(self):
        await self.start()
        link = self.app.state.mobile.link
        self.assertAlmostEqual(link.expiry - asyncio.get_running_loop().time(), PAIR_SECONDS, delta=2)
        for _ in range(PAIR_ATTEMPTS):
            # Missing SRP evidence is a failed proof even if the client closes immediately.
            reader, _ = await self.connect()
            self.assertIsNone(reader)
        if link.server:
            await asyncio.wait_for(link.changed.wait(), 3)
        self.assertIsNone(link.server)
        await asyncio.wait_for(link.closing, 5)
        self.assertFalse(link.workers)
        previous = self.addr.id()
        with patch("oea.web.mobile.PAIR_SECONDS", 0.1):
            await self.start()
        self.assertEqual(previous, self.addr.id())
        link = self.app.state.mobile.link
        if link.server:
            await asyncio.wait_for(link.changed.wait(), 3)
        await asyncio.wait_for(link.closing, 5)
        self.assertIsNone(link.code)
        self.assertIsNone(link.invitation)
        await self.start()
        r, _ = await self.connect(pair=self.link["code"])
        self.assertEqual((await self.read(r))["type"], "ready")
