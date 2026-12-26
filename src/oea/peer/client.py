"""One independent bidirectional stream per request, including control messages."""

import asyncio
import json
import random
import time

import iroh

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode
from oea.web.mobile_iroh import _IrohStream, REQUEST_LIMIT


def retry_delay(attempt):
    return min(2 ** attempt, 30) * random.uniform(0.5, 1.0)


def channel(operation):
    area = operation.split(".", 1)[0]
    return area if area in {"control", "workspace", "provider", "mcp"} else "agent"


async def send(stream, frame):
    data = encode(frame).encode()
    require(len(data) <= REQUEST_LIMIT, "RESULT_TOO_LARGE", "Read a smaller page")
    stream.write(data + b"\n")
    await stream.drain()


async def receive(stream):
    raw = await stream.readline()
    if not raw:
        raise ConnectionError("Device disconnected")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Invalid envelope")
    return value


class Connection:
    def __init__(self, service, connection, outgoing):
        self.service, self.raw = service, connection
        self.catalog_sequence = -1
        self.wake_gates = {}
        self.peer_id = str(connection.remote_id())
        self.preferred = outgoing == (str(service.network.endpoint.id()) > self.peer_id)
        self.last_received = time.monotonic()

    def path(self):
        try:
            return next(("relay" if path.is_relay else "direct"
                         for path in self.raw.paths() if path.is_selected), None)
        except iroh.IrohError:
            return None

    async def call(self, operation, params, key=None):
        try:
            async with asyncio.timeout(45):
                stream = _IrohStream(self.raw, await self.raw.open_bi())
                await send(stream, {"channel": channel(operation), "operation": operation, "params": params, "key": key})
                await stream.send.finish()
                frame = await receive(stream)
                self.last_received = time.monotonic()
                if "error" in frame:
                    raise RuntimeFault(frame["error"], "Request unavailable")
                return frame["result"]
        except (iroh.IrohError, OSError, KeyError, ValueError) as exc:
            raise RuntimeFault("UNCERTAIN" if key else "PEER_OFFLINE", "Connection interrupted") from exc

    async def handle(self, stream):
        try:
            async with asyncio.timeout(45):
                frame = await receive(stream)
            self.last_received = time.monotonic()
            op, params = frame["operation"], frame["params"]
            require(isinstance(op, str) and frame["channel"] == channel(op) and isinstance(params, dict),
                    "INVALID_REQUEST", "Invalid operation")
            require(self.service.connections.get(self.peer_id) is self, "PEER_OFFLINE", "Connection replaced")
            result = await self.service.dispatch(self.peer_id, op, params, frame.get("key"))
            await send(stream, {"result": result})
        except RuntimeFault as error:
            await send(stream, {"error": error.code})
        except (KeyError, TypeError, ValueError, RecursionError):
            await send(stream, {"error": "INVALID_REQUEST"})
        finally:
            await stream.send.finish()

    async def heartbeat(self):
        while True:
            await asyncio.sleep(15)
            if time.monotonic() - self.last_received >= 15:
                try:
                    async with asyncio.timeout(30):
                        await self.call("control.ping", {})
                except (RuntimeFault, TimeoutError):
                    self.raw.close(0, b"")
                    return

    async def run(self):
        group = self.service.connections
        previous = group.get(self.peer_id)
        if previous:
            if previous.preferred and not self.preferred and previous.raw.close_reason() is None:
                return
            previous.raw.close(0, b"replaced")
        group[self.peer_id] = self
        self.service.notify()
        heartbeat = asyncio.create_task(self.heartbeat())
        self.service.network.task(self.service.sync(self))
        try:
            while group.get(self.peer_id) is self:
                stream = await self.raw.accept_bi()
                self.service.network.task(self.handle(_IrohStream(self.raw, stream)))
        finally:
            for gate in self.wake_gates.values():
                gate.signal(close=True)
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
            if group.get(self.peer_id) is self:
                del group[self.peer_id]
                self.service.notify()
                await self.service.workspace.stop(self.peer_id)
                if self.service.network:
                    self.service.network.retry(self.peer_id)
