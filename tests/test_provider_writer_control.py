"""Native attachment failures are distinct from errors after sending a prompt."""

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile


def native(product, state):
    sid = "native-session"
    folder = str(Path.cwd())
    def send(**packet):
        print(json.dumps(packet), flush=True)
    for raw in sys.stdin.buffer:
        frame = json.loads(raw)
        method, rid = frame.get("method"), frame.get("id")
        if product == "claude-code":
            assert frame["type"] == "control_request" and frame["request"]["subtype"] == "initialize"
            assert sys.argv[sys.argv.index("--resume") + 1] == sid
            response = {"subtype": "error", "request_id": frame["request_id"],
                        "error": f"Error: Session ID {sid} is already in use."}
            send(type="control_response", response=response)
        elif method == "initialize":
            send(id=rid, result={"protocolVersion": 1, "agentCapabilities": {
                "loadSession": True, "sessionCapabilities": {"resume": {}, "list": {}}}})
        elif method == "initialized":
            continue
        elif method == "session/list":
            send(id=rid, result={"sessions": [{"sessionId": sid, "cwd": folder}]})
        elif method in ("session/resume", "session/load"):
            assert frame["params"]["sessionId"] == sid
            if product == "deepseek-harness":
                assert method == "session/resume"
                send(id=rid, error={"code": -32602, "message": f"session is already active: {sid}"})
            elif product == "antigravity":
                send(id=rid, error={"code": -32603, "message": "Session is locked by another process"})
            else:
                send(id=rid, error={"code": -32603, "message": "Session is already in use by another client"})
        elif method in ("thread/read", "thread/start"):
            send(id=rid, result={"thread": {"id": sid, "cwd": folder, "status": {"type": "notLoaded"},
                                          "canAcceptDirectInput": state != "no-input"}})
        elif method == "thread/turns/list":
            send(id=rid, result={"data": []})
        elif method in ("thread/resume", "turn/start"):
            if method == "turn/start":
                Path("sent").touch()
            send(id=rid, error={"code": -32600, "message": f"thread {sid} already has an active writer"})
        else:
            Path("sent").touch()
            raise AssertionError(method)


if __name__ == "__main__" and sys.argv[1:2] == ["native"]:
    native(sys.argv[2], sys.argv[3])
    raise SystemExit


from oea import RuntimeFault
from oea.plugins.providers import catalog
from oea.plugins.providers.client import Client, Registration
from oea.plugins.providers.transport import writer_conflict
from scripts.build_agent_plugins import build_provider


class NativeWriterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="oea-attachment-")))

    async def client(self, product, state="locked"):
        folder = catalog.BUNDLED_ROOTS.get(product)
        if not folder:
            build_provider(product, self.root)
            folder = self.root / product
            with ZipFile(next(self.root.glob(f"provider-{product}-*.zip"))) as archive:
                archive.extractall(folder)
        spec = catalog.parse(json.loads((folder / "plugin.json").read_text(encoding="utf-8")), folder)
        argv = (sys.executable, "-I", "-B", "-u", str(Path(__file__).resolve()), "native", product, state)
        self.enterContext(patch.object(catalog, "command", return_value=argv))
        async def emit(event):
            pass
        client = Client(Registration(spec, folder, 1), ("p", 1, self.root), emit,
                        SimpleNamespace(commands_enabled=True))
        self.addAsyncCleanup(client.close)
        return client

    async def test_five_adapters_stop_at_explicit_writer_refusal(self):
        for product in ("codex", "antigravity", "claude-code", "deepseek-harness", "hermes"):
            with self.subTest(product=product):
                client = await self.client(product)
                with self.assertRaises(RuntimeFault) as caught:
                    if product in ("deepseek-harness", "hermes", "claude-code"):
                        await client.call("resume", "native-session")
                    await client.call("prepare", "native-session")
                self.assertEqual(caught.exception.code, "PROVIDER_EXTERNAL_CONTROL")
                self.assertFalse((self.root / "sent").exists())

    async def test_codex_rejects_direct_input_before_attachment(self):
        client = await self.client("codex", "no-input")
        with self.assertRaises(RuntimeFault) as refused:
            await client.call("prepare", "native-session")
        self.assertEqual(refused.exception.code, "PROVIDER_EXTERNAL_CONTROL")
        self.assertFalse((self.root / "sent").exists())

    async def test_same_writer_error_after_submission_is_not_a_preparation_conflict(self):
        client = await self.client("codex")
        created = await client.call("new")
        await client.call("prepare", created["id"])
        with self.assertRaises(RuntimeFault) as sent:
            await client.call("send", created["id"], text="test")
        self.assertEqual(sent.exception.code, "PROVIDER_ERROR")
        self.assertTrue((self.root / "sent").is_file())

    def test_ambiguous_diagnostics_do_not_prove_exclusive_control(self):
        for reason in ("timeout", "connection lost", "session busy", "database is locked",
                       "thread another-session already has an active writer"):
            self.assertFalse(writer_conflict({"message": reason}, "native-session"))
        self.assertFalse(writer_conflict({"data": {"code": "SESSION_IN_USE", "sessionId": "other"}}, "native-session"))
