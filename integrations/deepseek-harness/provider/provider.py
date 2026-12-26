"""DeepSeek Harness desktop runtime and CLI, using ACP session/resume."""
import json
import os
from pathlib import Path
import shutil

from oea.contracts.errors import require
from oea.plugins.providers.options import selection
from .adapter.acp import ACP


class Provider(ACP):
    native_id_field = "session_id"
    archive = True
    restore_method = "session/resume"
    permission = "workspace-write"

    def __init__(self, **context):
        super().__init__(**context)
        self.desktop = not self.executable and os.name == "nt"
        if self.desktop:
            app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "DeepSeek Harness"
            exe = app / "DeepSeek Harness.exe"
            require(exe.is_file() and (app / "resources/app.asar").is_file(),
                    "PROVIDER_MISSING", "请安装 DeepSeek Harness 桌面版。")
            cli = app / "resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
            self.executable = [str(exe), "--expose-internals", str(cli)]
        elif not self.executable:
            binary = shutil.which("dsh")
            require(binary and Path(binary).is_absolute(), "PROVIDER_MISSING", "未找到 dsh。")
            self.executable = [binary]
        # The bundled ACP preset can still reference a retired alias. Only override this worker.
        overlay = Path(self.runtime.name) / "profile.yml"
        overlay.write_text(json.dumps([{"id": "acp", "config": {
            "provider": "deepseek-official", "model": "deepseek-flash"}}]), encoding="utf-8")
        self.startup_arguments = ("--patch", str(overlay))

    async def connect(self):
        # Environment is local to the isolated worker, never the OEA host.
        if self.desktop:
            os.environ["ELECTRON_RUN_AS_NODE"] = "1"
        if self.projected:
            self.permission = "workspace-write" if self.managed_write else "read-only"
        elif not self.commands:
            self.permission = "read-only"
        os.environ["DSH_PERMISSION_MODE"] = self.permission
        await super().connect()

    async def options(self, thread):
        view = await super().options(thread)
        modes = {"read-only": "只读"}
        if self.commands:
            modes["workspace-write"] = "工作区写入"
        view["permission"] = selection(self.permission, modes,
            {"workspace-write": "允许修改工作区。切换权限会在新的原生进程中恢复同一会话。"}, ("workspace-write",))
        return view

    async def select(self, thread, option, value):
        if option != "permission":
            return await super().select(thread, option, value)
        require(self.commands and value in ("read-only", "workspace-write"),
                "PERMISSION_DENIED", "当前会话不可切换到此权限。")
        require(thread.loaded, "PROVIDER_DISCONNECTED", "对话已断开，请核对原会话。")
        require(not thread.running, "PROVIDER_BUSY", "请等待当前回合结束。")
        if value != self.permission:
            # The sandbox preset is evaluated at process startup. Never fall back to session/new.
            await self.rpc.close()
            self.rpc = None
            thread.loaded = thread.inspected = False
            self.permission = value
            await self.connect()
            await self.load(thread, False)
        return await self.options(thread)

    async def check_session(self, tid):
        # Harness verifies the persisted header and sameDirectory before adopting the exact ID.
        require("resume" in self.capabilities.get("sessionCapabilities", {}),
                "PROVIDER_UNSUPPORTED", "请更新支持 ACP 会话恢复的 DeepSeek Harness。")
