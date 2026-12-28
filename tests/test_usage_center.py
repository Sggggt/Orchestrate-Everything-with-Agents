"""Local synthetic histories and native meter reconciliation."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oea.budgets import metering
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.storage.persistence import now_ms


class UsageCenterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(self.root / "cli"),
                                                 "CLAUDE_CONFIG_DIR": str(self.root / "client")}))
        self.host = await self.enterAsyncContext(Host(self.root / "host"))
        self.call = self.host.registry.call

    async def summary(self):
        page = await self.call("usage.summary", {"refresh": True})
        local, = page["devices"]
        return local

    async def test_incremental_snapshot_partial_line_archive_and_revoke(self):
        file = self.root / "cli" / "sessions" / "test.jsonl"
        file.parent.mkdir(parents=True)
        def write(total):
            return json.dumps({"type": "event_msg", "timestamp": now_ms(), "payload": {
                "type": "token_count", "info": {"total_token_usage": {"total_tokens": total},
                "last_token_usage": {"input_tokens": 80, "cached_input_tokens": 40, "output_tokens": 20}},
                "rate_limits": {"plan_type": "plus", "primary": {"used_percent": 68, "window_minutes": 300}}}})
        file.write_text(json.dumps({"type": "session_meta", "payload": {"id": "thread"}}) + "\n" +
                        json.dumps({"type": "turn_context", "payload": {"model": "gpt-5.4"}}) + "\n" +
                        write(100) + "\n" + write(100) + "\n" + write(200), encoding="utf-8")
        self.assertEqual((await self.summary())["items"], [])
        await self.call("usage.configure", {"provider": "codex", "enabled": True})
        first = await self.summary()
        self.assertEqual(first["items"][0]["amount_micros"], 410)
        self.assertEqual(first["limits"][0]["windows"][0]["remaining"], 32)
        with file.open("a", encoding="utf-8") as stream:
            stream.write("\n")
        self.assertEqual((await self.summary())["items"][0]["count"], 2)
        archive = file.parent.parent / "archived_sessions"
        archive.mkdir()
        file.rename(archive/file.name)
        await self.call("usage.configure", {"model": "gpt-5.4", "rates": {"input": 2, "read": .5, "output": 5}})
        await self.call("usage.configure", {"provider": "codex", "billing": "api"})
        row, = (await self.summary())["items"]
        self.assertEqual((row["amount_micros"], row["billing"], row["count"]), (400, "subscription", 2))
        await self.call("usage.configure", {"provider": "codex", "enabled": False})
        cleared = await self.summary()
        self.assertFalse(cleared["limits"] or cleared["items"])

    async def test_usage_omits_body_and_duplicate_fragments(self):
        file = self.root / "client" / "projects" / "conversation.jsonl"
        file.parent.mkdir(parents=True)
        record = {"timestamp": now_ms(), "sessionId": "chat", "type": "assistant",
                  "message": {"id": "m", "model": "custom", "content": "synthetic-body",
                              "usage": {"input_tokens": 5, "output_tokens": 2, "cache_read_input_tokens": 2,
                                        "cache_creation_input_tokens": 1}}}
        file.write_text((json.dumps(record) + "\n") * 3, encoding="utf-8")
        await self.call("usage.configure", {"provider": "claude-code", "enabled": True})
        result = await self.summary()
        self.assertNotIn("synthetic-body", str(result))
        row, = result["items"]
        self.assertEqual((row["input_tokens"], row["output_tokens"], row["count"]), (8, 2, 1))
        self.assertIsNone(row["amount_micros"])
        self.assertFalse((await self.call("usage.summary", {"project_id": "other"}))["devices"][0]["items"])

    async def test_unsupported_prices_and_foreign_devices(self):
        with self.assertRaises(RuntimeFault):
            await self.call("usage.configure", {"model": "model", "rates": {"input": -1, "output": 0}})
        with self.assertRaises(RuntimeFault):
            await self.host.usage.shared("other", {"days": 7, "offset": 0})
        with self.assertRaises(RuntimeFault):
            await self.call("usage.summary", {"days": 1000})
        self.assertIsNone(metering.price("unrecognized-gpt-5.4", {}))
