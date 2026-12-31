"""A private, per-worker model connection for native clients with fixed environment prompts."""

import asyncio
import re
import secrets
import socket
from contextlib import suppress

import httpx

from oea.contracts.configuration import MODEL_REQUEST_MAX_BYTES, MODEL_SSE_EVENT_MAX_BYTES
from oea.contracts.errors import RuntimeFault, require


_TRANSPORT = {b"connection", b"keep-alive", b"transfer-encoding", b"upgrade", b"content-length",
              b"content-encoding", b"proxy-authenticate", b"proxy-authorization", b"te", b"trailer"}
_SIGNED = {"authorization", "signature", "signature-input", "content-digest", "digest", "x-amz-content-sha256"}
_BOUNDARY = re.compile(rb"(?:\r\n|\n)(?:\r\n|\n)")


async def _body(chunks, limit):
    data = bytearray()
    async for chunk in chunks:
        require(len(data) + len(chunk) <= limit, "RESULT_TOO_LARGE", "Model payload too large")
        data.extend(chunk)
    return bytes(data)


async def _events(chunks):
    """Inspect a complete event before releasing its original byte sequence."""
    buffer = bytearray()
    async for chunk in chunks:
        buffer.extend(chunk)
        while match := _BOUNDARY.search(buffer):
            require(match.end() <= MODEL_SSE_EVENT_MAX_BYTES, "RESULT_TOO_LARGE", "Model event too large")
            event = bytes(buffer[:match.end()])
            del buffer[:match.end()]
            yield event
        require(len(buffer) <= MODEL_SSE_EVENT_MAX_BYTES, "RESULT_TOO_LARGE", "Model event too large")
    require(not buffer.strip(), "PROVIDER_ERROR", "Incomplete model event")


class ModelChannel:
    """Only the original API origin and the adapter's model routes are reachable.

    The native process holds a temporary loopback credential. The owner's key
    never enters the adapted request body, child environment or project Host.
    """

    def __init__(self, endpoint, *, auth_header, api_key, allowed, transform, inspect_response=None):
        self.endpoint = httpx.URL(endpoint)
        url = self.endpoint
        require(url.host and not url.userinfo and not url.query and not url.fragment
                and (url.scheme == "https" or url.scheme == "http" and url.host in {"127.0.0.1", "::1"})
                and api_key and re.fullmatch(r"[a-zA-Z0-9-]+", auth_header),
                "PROVIDER_CONFIG", "Invalid model connection")
        self.header = auth_header.lower()
        self.key = api_key
        self.token = secrets.token_urlsafe(32)
        self.allowed, self.transform = allowed, transform
        self.inspect_response = inspect_response
        self.server = self.client = None

    async def start(self):
        import uvicorn

        require(self.server is None, "PROVIDER_BUSY", "Model connection already open")
        config = uvicorn.Config(self, interface="asgi3", proxy_headers=False, ws="none", lifespan="off",
                                access_log=False, log_config=None, server_header=False, date_header=False,
                                timeout_graceful_shutdown=1)
        config.load()
        server = uvicorn.Server(config)
        server.lifespan = config.lifespan_class(config)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", 0))
            self.address = "127.0.0.1:" + str(listener.getsockname()[1])
            await server.startup(sockets=[listener])
        except BaseException:
            listener.close()
            raise
        self.server = server
        self.client = httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(None, connect=10))
        return "http://" + self.address

    async def close(self):
        if self.server:
            server, self.server = self.server, None
            try:
                await server.shutdown()
            finally:
                await self.client.aclose()

    async def __call__(self, scope, receive, send):
        from starlette.requests import ClientDisconnect, Request
        from starlette.responses import Response

        request = Request(scope, receive)
        headers = request.headers
        if (not self.server or headers.getlist("host") != [self.address] or "origin" in headers
                or len(headers.getlist(self.header)) != 1 or not secrets.compare_digest(
                    headers[self.header].encode("latin-1"), self.token.encode())):
            return await Response(status_code=403)(scope, receive, send)
        path, query = scope["path"], scope["query_string"]
        if (request.method not in {"POST", "GET"} or not path.startswith("/") or "//" in path
                or "\\" in path or ".." in path.split("/") or scope["raw_path"] != path.encode()
                or any(k in headers for k in _SIGNED) or headers.get("content-encoding", "identity") != "identity"
                or not self.allowed(request.method, path, query)):
            return await Response(status_code=400)(scope, receive, send)
        try:
            body = await _body(request.stream(), MODEL_REQUEST_MAX_BYTES)
            if request.method == "POST":
                require(headers.get("content-type", "").split(";")[0].strip() == "application/json",
                        "INVALID_REQUEST", "Use JSON")
                body = self.transform(path, body)
            else:
                require(not body, "INVALID_REQUEST", "Unexpected request body")
        except ClientDisconnect:
            return
        except (RuntimeFault, ValueError, TypeError, KeyError):
            return await Response(status_code=400)(scope, receive, send)
        # A cancelled generation closes the upstream even before its first
        # response header. Never retry a generation on the client's behalf.
        pending = asyncio.create_task(self._forward(request, path, query, body, send))
        closed = asyncio.create_task(receive())
        try:
            done, _ = await asyncio.wait((pending, closed), return_when=asyncio.FIRST_COMPLETED)
            if pending in done:
                await pending
        finally:
            for task in (pending, closed):
                task.cancel()
            await asyncio.gather(pending, closed, return_exceptions=True)

    async def _forward(self, request, path, query, body, send):
        url = self.endpoint.copy_with(path=self.endpoint.path.rstrip("/") + path, query=query or None)
        headers = {name: value for name, value in request.headers.items()
                   if name.startswith(("anthropic-", "x-stainless-", "x-claude-code-", "x-goog-"))
                   or name in {"user-agent", "accept", "content-type", "x-request-id", "idempotency-key"}}
        headers[self.header] = self.key
        headers["accept-encoding"] = "identity"
        started = False
        try:
            async with self.client.stream(request.method, url, content=body, headers=headers) as response:
                require(not response.is_redirect, "PROVIDER_ERROR", "Unexpected model redirect")
                mime = response.headers.get("content-type", "").split(";")[0].strip()
                inspect = self.inspect_response if response.is_success else None
                data = None
                if inspect and mime != "text/event-stream":
                    data = await _body(response.aiter_bytes(), MODEL_REQUEST_MAX_BYTES)
                    inspect(path, mime, data)
                output_headers = [(k.lower(), v) for k, v in response.headers.raw
                                  if k.lower() not in _TRANSPORT | {b"set-cookie", b"location"}]
                await send({"type": "http.response.start", "status": response.status_code, "headers": output_headers})
                started = True
                if data is not None:
                    await send({"type": "http.response.body", "body": data})
                    return
                chunks = response.aiter_bytes()
                async for chunk in (_events(chunks) if inspect else chunks):
                    if inspect:
                        values = [line[5:].removeprefix(b" ") for line in chunk.splitlines() if line.startswith(b"data:")]
                        if values:
                            inspect(path, mime, b"\n".join(values))
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
                await send({"type": "http.response.body", "body": b""})
        except (RuntimeFault, httpx.HTTPError, ValueError, TypeError, KeyError):
            if not started:
                with suppress(OSError):
                    await send({"type": "http.response.start", "status": 502, "headers": []})
                    await send({"type": "http.response.body", "body": b""})
            # Missing final body closes a rejected partial stream without a
            # successful terminator or a synthetic model response.
