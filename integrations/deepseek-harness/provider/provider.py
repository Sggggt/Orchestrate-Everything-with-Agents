"""DeepSeek Harness desktop runtime and CLI, using ACP session/resume."""
import json
import os
from pathlib import Path
import shutil

from oea.contracts.errors import require
from .adapter.acp import ACP


class Provider(ACP):
    archive = True
    restore_method = "session/resume"

    def __init__(self, **context):
        super().__init__(**context)
        if os.name == "nt":
            app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "DeepSeek Harness"
            exe = app / "DeepSeek Harness.exe"
            require(exe.is_file() and (app / "resources/app.asar").is_file(),
                    "PROVIDER_MISSING", "请安装 DeepSeek Harness 桌面版。")
            cli = app / "resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
            self.executable = [str(exe), "--expose-internals", str(cli)]
        else:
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
        if os.name == "nt":
            os.environ["ELECTRON_RUN_AS_NODE"] = "1"
        os.environ["DSH_PERMISSION_MODE"] = "workspace-write" if self.commands else "read-only"
        await super().connect()

    async def check_session(self, tid):
        # Harness verifies the persisted header and sameDirectory before adopting the exact ID.
        require("resume" in self.capabilities.get("sessionCapabilities", {}),
                "PROVIDER_UNSUPPORTED", "请更新支持 ACP 会话恢复的 DeepSeek Harness。")
