"""Private stdio connections to the user's CLI installations."""

import asyncio
import json
import subprocess
from contextlib import suppress

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode


PROVIDER_FRAME_LIMIT = 32 * 1024 * 1024


def writer_conflict(error, identity):
    """Only native control errors from an exact attachment can establish writer exclusion."""
    if not identity:
        return False
    if isinstance(error, dict):
        details = error.get("data")
        if isinstance(details, dict):
            if details.get("sessionId", identity) != identity or details.get("threadId", identity) != identity:
                return False
            if details.get("code") in ("SESSION_IN_USE", "ACTIVE_WRITER"):
                return True
        error = error.get("message")
    if not isinstance(error, str):
        return False
    message = error.strip().removesuffix(".").removeprefix("Error: ")
    return message in {
        f"thread {identity} already has an active writer",
        f"Session ID {identity} is already in use",
        f"session is already active: {identity}",
        "Session is locked by another process",
        "Session is already in use by another client",
        "Session is controlled by another window",
    }


class Connection:
    """Bidirectional JSON lines over private pipes, with one reader per process."""

    def __init__(self, receive, disconnected, error, *, jsonrpc=False):
        self.receive, self.disconnected = receive, disconnected
        self.error, self.jsonrpc = error, jsonrpc
        self.process = self.reader = None
        self.counter = 0
        self.pending = {}

    async def open(self, directory, argv, *, env=None):
        loop = asyncio.get_running_loop()
        try:
            # On Windows a CLI helper can inherit stdout past the server's exit.
            # Keep the transport so we can close our end without waiting on that helper.
            self.transport, protocol = await loop.subprocess_exec(
                lambda: asyncio.subprocess.SubprocessStreamProtocol(PROVIDER_FRAME_LIMIT, loop),
                *argv, cwd=directory, env=env, stderr=asyncio.subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.process = asyncio.subprocess.Process(self.transport, protocol, loop)
        except (OSError, NotImplementedError):
            raise RuntimeFault("PROVIDER_UNAVAILABLE", "无法启动电脑端命令行程序，请检查安装和项目目录。") from None
        self.reader = asyncio.create_task(self.read())

    async def write(self, packet):
        if self.jsonrpc:
            packet["jsonrpc"] = "2.0"
        try:
            self.process.stdin.write((encode(packet) + "\n").encode())
            await asyncio.wait_for(self.process.stdin.drain(), 10)
        except (OSError, TimeoutError, RuntimeError):
            raise RuntimeFault("PROVIDER_DISCONNECTED", "命令行连接中断，操作结果未知，请核对对话。") from None

    async def begin(self, method, params, *, writer_id=None):
        self.counter += 1
        identity = self.counter
        reply = asyncio.get_running_loop().create_future()
        self.pending[identity] = reply, writer_id
        try:
            await self.write({"method": method, "params": params, "id": identity})
        except (RuntimeFault, asyncio.CancelledError):
            self.pending.pop(identity, None)
            if reply.done() and not reply.cancelled():
                reply.exception()
            raise
        return reply

    async def request(self, method, params, *, writer_id=None):
        reply = await self.begin(method, params, writer_id=writer_id)
        try:
            return await asyncio.wait_for(reply, 45)
        except TimeoutError:
            raise RuntimeFault("PROVIDER_TIMEOUT", "命令行响应超时，操作结果未知，请先核对对话。") from None

    async def read(self):
        try:
            while line := await self.process.stdout.readline():
                packet = json.loads(line)
                if "method" in packet:
                    await self.receive(packet)
                    continue
                reply, writer_id = self.pending.get(packet.get("id"), (None, None))
                if reply and not reply.done():
                    if "error" in packet:
                        if writer_conflict(packet["error"], writer_id):
                            reply.set_exception(RuntimeFault("PROVIDER_EXTERNAL_CONTROL", "此对话由原窗口控制。"))
                        else:
                            reply.set_exception(self.error(packet["error"]))
                    else:
                        reply.set_result(packet["result"])
                self.pending.pop(packet.get("id"), None)
        except (ValueError, KeyError, TypeError, OSError, RuntimeFault):
            # Stop at a broken protocol boundary. Do not forward raw lines to the phone.
            pass
        finally:
            for reply, _ in self.pending.values():
                if not reply.done():
                    reply.set_exception(RuntimeFault("PROVIDER_DISCONNECTED", "命令行连接中断，请先核对对话。"))
            self.pending.clear()
            await self.disconnected()

    async def close(self, timeout=2):
        if self.process:
            self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), timeout)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    self.transport.close()
                await self.process.wait()
            # A Windows helper can keep an inherited pipe open after the process exits.
            self.transport.close()
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
