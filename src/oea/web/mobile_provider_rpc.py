"""Private stdio connections to the user's CLI installations."""

import asyncio
import json
import os
import subprocess
from contextlib import suppress
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode
from oea.workspace.paths import user_home


def command(provider):
    """Resolve only native executables. Never run a shell shim or search a project's cwd."""
    windows = os.name == "nt"
    paths = [Path(p) for p in os.get_exec_path() if Path(p).is_absolute()]
    if provider == "antigravity":
        paths.insert(0, user_home() / "tools" / "antigravity")
        name, action = "agy", "acp"
    else:
        name, action = "codex", "app-server"
    binary = name + (".exe" if windows else "")
    for base in paths:
        path = base / binary
        if path.is_file() and os.access(path, os.X_OK):
            return (str(path), action)
    if windows and name == "codex":
        # npm installs the native executable next to its JavaScript launcher.
        for base in paths:
            if (base / "codex.cmd").is_file():
                package = base / "node_modules" / "@openai" / "codex"
                for path in package.glob("node_modules/@openai/codex-win32-*/vendor/*/codex/codex.exe"):
                    if path.is_file():
                        return (str(path), action)
    return None


def rpc_error(error, acp):
    # The raw upstream error may include paths, environment, or authentication details.
    code = error.get("code")
    if code == -32000 and acp:
        return RuntimeFault("PROVIDER_LOGIN", "请先在电脑上运行 agy 登录 Antigravity，然后重试。")
    if code == -32002 and acp:
        return RuntimeFault("NOT_FOUND", "找不到这条 Antigravity CLI 对话，请刷新列表。")
    if not acp and code == -32600 and "active writer" in error.get("message", ""):
        return RuntimeFault("PROVIDER_BUSY", "其他窗口仍在使用这条 Codex 对话，请先在原窗口关闭对话。")
    if not acp and isinstance(error.get("data"), dict) and error["data"].get("type") == "modelProviderMismatch":
        return RuntimeFault("PROVIDER_CHANGED", "请在电脑上切回这条对话原用的 Codex 模型供应商。")
    if code == -32601:
        return RuntimeFault("PROVIDER_UNSUPPORTED", "当前命令行版本不支持此操作，请在电脑上更新。")
    name = "Antigravity" if acp else "Codex"
    return RuntimeFault("PROVIDER_ERROR", f"{name} 未能完成操作，请检查电脑端登录状态和对话。")


class Connection:
    """One provider process per project, with bidirectional requests on one pipe."""

    def __init__(self, acp, receive, disconnected):
        self.acp, self.receive, self.disconnected = acp, receive, disconnected
        self.process = self.reader = None
        self.counter = 0
        self.pending = {}

    async def open(self, directory):
        argv = command("antigravity" if self.acp else "codex")
        require(argv, "PROVIDER_MISSING", "电脑上没有找到对应的命令行程序。")
        loop = asyncio.get_running_loop()
        try:
            # On Windows a CLI helper can inherit stdout past the server's exit.
            # Keep the transport so we can close our end without waiting on that helper.
            self.transport, protocol = await loop.subprocess_exec(
                lambda: asyncio.subprocess.SubprocessStreamProtocol(32 * 1024 * 1024, loop),
                *argv, cwd=directory, stderr=asyncio.subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.process = asyncio.subprocess.Process(self.transport, protocol, loop)
        except (OSError, NotImplementedError):
            raise RuntimeFault("PROVIDER_UNAVAILABLE", "无法启动电脑端命令行程序，请检查安装和项目目录。") from None
        self.reader = asyncio.create_task(self.read())

    async def write(self, packet):
        if self.acp:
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
                        reply.set_exception(rpc_error(packet["error"], self.acp))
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

    async def close(self):
        if self.process:
            self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), 2)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    self.transport.close()
                await self.process.wait()
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
