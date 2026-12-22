"""Hermes Agent ACP with exact workspace validation before session/load."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from .adapter.acp import ACP


class Provider(ACP):
    native_id_field = "session_id"
    restore_method = "session/load"

    def empty_session(self, tid):
        # ACP list deliberately excludes empty chats. Read only this row, never move a different workspace.
        default = Path(os.environ["LOCALAPPDATA"]) / "hermes" if os.name == "nt" else Path.home() / ".hermes"
        db = Path(os.environ.get("HERMES_HOME", default)) / "state.db"
        if not db.is_file():
            return None
        try:
            with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
                row = conn.execute("SELECT cwd FROM sessions WHERE id=? AND source='acp' AND message_count=0",
                                   (tid,)).fetchone()
        except sqlite3.Error:
            raise RuntimeFault("PROVIDER_UNAVAILABLE", "无法核对 Hermes 空会话的工作目录。") from None
        return row[0] if row else None

    async def check_session(self, tid):
        require(self.capabilities.get("loadSession") and "list" in self.capabilities.get("sessionCapabilities", {}),
                "PROVIDER_UNSUPPORTED", "请安装支持 ACP 历史读取的 Hermes Agent。")
        params = {"cwd": str(self.directory)}
        while True:
            result = await self.rpc.request("session/list", params)
            match = next((r for r in result["sessions"] if r["sessionId"] == tid), None)
            if match:
                cwd = match.get("cwd")
                break
            cursor = result.get("nextCursor")
            if not cursor or cursor == params.get("cursor"):
                cwd = self.empty_session(tid)
                break
            params["cursor"] = cursor
        require(cwd and Path(cwd).is_absolute() and Path(cwd).resolve() == self.directory.resolve(),
                "NOT_FOUND", "Hermes 原会话不存在或已移到其他工作目录。")
