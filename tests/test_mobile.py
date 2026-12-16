"""Real TLS connections on disposable state, with the workbench's local API."""

import asyncio
import hashlib
import json
import secrets
import socket
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from oea.web.app import create_app
from test_mobile_auth import ClientAuth


class MobileTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name) / "host")
        await self.enterAsyncContext(self.app.router.lifespan_context(self.app))
        self.host = self.app.state.host
        self.http = await self.enterAsyncContext(httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
            base_url="http://localhost", headers={"Authorization": "Bearer " + self.app.state.token}))
        await self.host.projects.create("Sample", project_id="p")
        self.session = (await self.host.sessions.create("p"))["id"]
        self.scope = {"project_id": "p", "session_id": self.session}
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.params = dict(ip="192.0.2.1", port=self.port)

    async def start(self):
        # Bind a real TLS socket only on the test machine while advertising a documentation address.
        start_server = asyncio.start_server

        async def bind_local(callback, host, port, **options):
            self.assertEqual(host, self.params["ip"])
            return await start_server(callback, "127.0.0.1", port, **options)

        with patch("asyncio.start_server", bind_local):
            result = await self.http.post("/api/ui/mobile", json=self.params)
        self.assertEqual(result.status_code, 200)
        self.link = result.json()["result"]
        self.token = secrets.token_hex(32)

    async def connect(self, *, pair=None, token=None, version=3, substitute=False):
        r, w = await asyncio.open_connection("127.0.0.1", self.port)
        self.addCleanup(w.close)
        rid, token = secrets.token_hex(16), token or self.token

        def send(data):
            w.write(json.dumps(data).encode() + b"\n")
        send({"type": "hello", "rid": rid, "version": version})
        if version != 3:
            return r, w
        hello = await self.read(r)
        sid = hello["sid"]
        auth = ClientAuth(pair, token, rid, sid, "lan")
        if (pair is None) != ("B" not in hello["challenge"]):
            proof = {}
        else:
            proof = auth.prove(hello["challenge"])
        send({"type": "proof", "rid": rid, "sid": sid, "proof": proof})
        proof = await self.read(r)
        if proof["type"] == "denied":
            return None, w
        auth.verify(proof["response"])
        pin = auth.open("pin", proof["box"])
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        await w.start_tls(ctx, server_hostname="127.0.0.1")
        tls = w.get_extra_info("ssl_object")
        self.assertEqual(tls.version(), "TLSv1.3")
        self.assertEqual(hashlib.sha256(tls.getpeercert(True)).hexdigest()[:32], pin)
        send({"version": 3, "box": token if substitute else auth.seal("device", token)})
        return r, w

    async def read(self, reader):
        return json.loads(await asyncio.wait_for(reader.readline(), 3))

    def send(self, w, op, **args):
        identity = secrets.token_hex(16)
        w.write(json.dumps({"id": identity, "op": op, "args": args}).encode() + b"\n")
        return identity

    async def rpc(self, r, w, op, **args):
        identity = self.send(w, op, **args)
        while True:
            frame = await self.read(r)
            if frame["type"] != "event":
                self.assertEqual(frame["id"], identity)
                return frame

    async def test_pair_host_and_switch_projects_without_repairing(self):
        await self.start()
        self.assertEqual(self.link["address"], self.params["ip"])
        self.assertEqual(self.link["version"], 3)
        code = self.link["code"]
        r, _ = await self.connect(pair=code, version=1)
        self.assertEqual((await self.read(r))["type"], "denied")
        self.assertRegex(code, r"^[0-9]{6}$")
        bad, _ = await self.connect(pair=f"{(int(code)+1)%1000000:06}")
        self.assertIsNone(bad)
        rogue, _ = await self.connect(pair=code, substitute=True)
        self.assertEqual((await self.read(rogue))["type"], "denied")
        r, w = await self.connect(pair=code)
        self.assertEqual((await self.read(r))["type"], "ready")
        rejected, _ = await self.connect(pair=code)
        self.assertIsNone(rejected)
        status = (await self.http.get("/api/ui/mobile")).json()["result"]
        self.assertTrue(status["online"])
        self.assertNotIn("code", status)
        self.assertNotIn("matrix", status)
        await self.host.projects.create("Other", project_id="other")
        ids = {self.send(w, "projects"), self.send(w, "sessions", project_id="p")}
        frames = [await self.read(r), await self.read(r)]
        self.assertEqual({frame["id"] for frame in frames}, ids)
        self.assertEqual({row["id"] for frame in frames for row in frame["result"]["items"]},
                         {"p", "other", self.session})
        created = (await self.rpc(r, w, "session.create", project_id="other", name="New", key=secrets.token_hex(16)))["result"]
        second = {"project_id": "other", "session_id": created["id"]}
        send = self.scope | {"text": "Hello", "key": secrets.token_hex(16)}
        first = (await self.rpc(r, w, "chat.send", **send))["result"]
        w.close()
        await w.wait_closed()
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
        self.assertEqual(await asyncio.wait_for(r.read(), 3), b"")
        with self.assertRaises(OSError):
            await asyncio.open_connection("127.0.0.1", self.port)

    async def test_archive_does_not_revoke_host_and_phone_can_disconnect(self):
        for ip in ("127.0.0.1", "127.0.0.2", "::1", "::ffff:127.0.0.1"):
            response = await self.http.post("/api/ui/mobile", json=self.params | {"ip": ip})
            self.assertEqual(response.json()["error"]["code"], "INVALID_IP")
        for override in ({"ip": "0.0.0.0"}, {"ip": "::"}, {"ip": "example.org"}, self.scope):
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
        self.assertEqual(await asyncio.wait_for(r.read(), 3), b"")
        self.assertNotIn("id", (await self.http.get("/api/ui/mobile")).json()["result"])
