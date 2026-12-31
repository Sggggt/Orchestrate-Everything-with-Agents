"""Private model transport for a native adapter. No vendor credentials or traffic."""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import secrets
import threading
import unittest

import httpx

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.model_channel import ModelChannel, _events


class Origin(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.calls.append((self.path, self.headers, data))
        if data == b'{"redirect":true}':
            self.send_response(307)
            self.send_header("location", "/other")
            self.end_headers()
            return
        if data == b'{"wait":true}':
            self.connection.settimeout(5)
            if not self.connection.recv(1):
                self.server.cancelled.set()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=UTF-8")
        self.send_header("X-Request-Id", "request")
        self.end_headers()
        self.wfile.write(self.server.data)


class PrivateChannelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        origin = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Origin))
        thread = threading.Thread(target=origin.serve_forever, args=(0.03,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(origin.shutdown)
        self.origin = origin
        origin.calls, origin.cancelled = [], threading.Event()
        origin.data = b": ready\r\n\r\ndata: one\r\n\r\ndata: two\ndata: three\n\n"
        self.events = []
        self.key = secrets.token_urlsafe()

        def transform(path, body):
            require(body != b"{}", "INVALID_REQUEST", "Missing environment")
            return body.replace(b'"cwd":"old"', b'"cwd":"project"')

        self.channel = ModelChannel(
            f"http://127.0.0.1:{origin.server_port}/api", auth_header="x-api-key", api_key=self.key,
            allowed=lambda verb, path, query: (verb, path, query) == ("POST", "/model", b"stream=1"),
            transform=transform, inspect_response=lambda path, mime, data: self.events.append(data))
        address = await self.channel.start()
        self.addAsyncCleanup(self.channel.close)
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=address, trust_env=False, headers={"x-api-key": self.channel.token, "content-type": "application/json"}))

    async def test_native_request_keeps_origin_and_streaming_boundaries(self):
        result = await self.client.post("/model?stream=1", content=b'{"cwd":"old","input":"old"}',
                                        headers={"x-claude-code-session-id": "session"})
        self.assertEqual(result.content, self.origin.data)
        self.assertEqual(self.events, [b"one", b"two\nthree"])
        self.assertEqual(result.headers["x-request-id"], "request")
        (path, headers, body), = self.origin.calls
        self.assertEqual(path, "/api/model?stream=1")
        self.assertEqual(headers["X-Claude-Code-Session-Id"], "session")
        self.assertEqual(headers["X-Api-Key"], self.key)
        self.assertNotIn(self.channel.token, str(headers))
        self.assertEqual(body, b'{"cwd":"project","input":"old"}')

    async def test_unauthorized_routes_and_changed_envelopes_cannot_generate(self):
        for url, headers in (("/model?stream=1", {"x-api-key": "wrong"}),
                             ("/model?stream=1", {"origin": "https://example.org"}),
                             ("/model?stream=1", {"signature": "bound"}),
                             ("/model?stream=1", {"authorization": "unexpected"}),
                             ("/model?stream=2", {}), ("/other?stream=1", {})):
            response = await self.client.post(url, headers=headers, content=b'{"input":"go"}')
            self.assertIn(response.status_code, (400, 403))
        self.assertEqual((await self.client.post("/model?stream=1", content=b"{}")).status_code, 400)
        self.assertFalse(self.origin.calls)
        response = await self.client.post("/model?stream=1", content=b'{"redirect":true}')
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("location", response.headers)
        self.assertEqual(len(self.origin.calls), 1)

    async def test_cancel_before_first_response_closes_the_generation(self):
        task = asyncio.create_task(self.client.post("/model?stream=1", content=b'{"wait":true}'))
        async with asyncio.timeout(3):
            while not self.origin.calls:
                await asyncio.sleep(0.01)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(await asyncio.to_thread(self.origin.cancelled.wait, 3))
        self.assertEqual(len(self.origin.calls), 1)

    async def test_fragmented_events_are_not_released_before_validation(self):
        async def fragments():
            for byte in self.origin.data + b"data: unfinished":
                yield bytes([byte])
        events = []
        with self.assertRaises(RuntimeFault):
            async for event in _events(fragments()):
                events.append(event)
        self.assertEqual(b"".join(events), self.origin.data)
