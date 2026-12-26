"""Private stdio connections to the user's CLI installations."""

import asyncio
import json
import subprocess
from contextlib import suppress

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode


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
                lambda: asyncio.subprocess.SubprocessStreamProtocol(32 * 1024 * 1024, loop),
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

    async def begin(self, method, params):
        self.counter += 1
        identity = self.counter
        reply = asyncio.get_running_loop().create_future()
        self.pending[identity] = reply
        try:
            await self.write({"method": method, "params": params, "id": identity})
        except (RuntimeFault, asyncio.CancelledError):
            self.pending.pop(identity, None)
            if reply.done() and not reply.cancelled():
                reply.exception()
            raise
        return reply

    async def request(self, method, params):
        reply = await self.begin(method, params)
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
                reply = self.pending.get(packet.get("id"))
                if reply and not reply.done():
                    if "error" in packet:
                        reply.set_exception(self.error(packet["error"]))
                    else:
                        reply.set_result(packet["result"])
                self.pending.pop(packet.get("id"), None)
        except (ValueError, KeyError, TypeError, OSError, RuntimeFault):
            # Stop at a broken protocol boundary. Do not forward raw lines to the phone.
            pass
        finally:
            for reply in self.pending.values():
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
