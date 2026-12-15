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

import httpx

from oea.web.app import create_app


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
        self.params = dict(ip="127.0.0.1", port=self.port)

    async def start(self):
        result = await self.http.post("/api/ui/mobile", json=self.params)
        self.assertEqual(result.status_code, 200)
        self.link = result.json()["result"]
        self.token = secrets.token_hex(32)

    async def connect(self, **kwargs):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        r, w = await asyncio.open_connection("127.0.0.1", self.port, ssl=ctx)
        self.addCleanup(w.close)
        tls = w.get_extra_info("ssl_object")
        self.assertEqual(tls.version(), "TLSv1.3")
        self.assertEqual(hashlib.sha256(tls.getpeercert(True)).hexdigest()[:32], self.link["code"][:32])
        w.write(json.dumps({"version": 2, "token": self.token, **kwargs}).encode() + b"\n")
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
        self.assertEqual(self.link["address"], "10.0.2.2")
        self.assertEqual(self.link["version"], 2)
        code = self.link["code"][32:]
        r, _ = await self.connect(pair=code, version=1)
        self.assertEqual((await self.read(r))["type"], "error")
        bad, _ = await self.connect(pair="0"*24)
        self.assertEqual((await self.read(bad))["type"], "denied")
        r, w = await self.connect(pair=code)
        self.assertEqual((await self.read(r))["type"], "ready")
        rejected, _ = await self.connect(pair=code)
        self.assertEqual((await self.read(rejected))["type"], "denied")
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
        self.assertEqual((await self.read(rogue))["type"], "denied")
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
        for override in ({"ip": "0.0.0.0"}, {"ip": "::"}, {"ip": "example.org"}, self.scope):
            response = await self.http.post("/api/ui/mobile", json=self.params | override)
            self.assertGreaterEqual(response.status_code, 400)
        await self.start()
        r, w = await self.connect(pair=self.link["code"][32:])
        self.assertEqual((await self.read(r))["type"], "ready")
        await self.host.sessions.set_archived(self.session, "p", True)
        self.assertEqual((await self.rpc(r, w, "chat.send", **self.scope,
                         text="Blocked", key=secrets.token_hex(16)))["type"], "error")
        self.assertEqual((await self.rpc(r, w, "sessions", project_id="p"))["result"]["items"][0]["archived"], True)
        self.assertEqual((await self.rpc(r, w, "disconnect"))["result"], {"stopped": True})
        self.assertEqual(await asyncio.wait_for(r.read(), 3), b"")
        self.assertNotIn("id", (await self.http.get("/api/ui/mobile")).json()["result"])
