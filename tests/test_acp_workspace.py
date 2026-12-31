"""ACP v1 client callbacks. No CLI installation or model account is required."""

import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
from zipfile import ZipFile

from oea.contracts.errors import RuntimeFault
from oea.plugins.providers.acp_workspace import ACPWorkspace, ACPWorkspaceProvider
from oea.plugins.providers.catalog import BUNDLED_ROOTS
from scripts.build_agent_plugins import build_provider
from test_optional_agent_plugins import load_entry


def environment():
    return dict(commands=True, write=True, path_separator="/", project_dir="/project")


def config(value):
    return {"configOptions": [
        {"id": "model", "name": "Model", "type": "select", "currentValue": value,
         "options": [{"group": "models", "options": [{"value": key, "name": key} for key in ("standard", "fast")]}]},
        {"id": "mode", "name": "Mode", "type": "select", "currentValue": "admin", "options": []}]}


class CallbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.thread = SimpleNamespace(id="session", running=True, stopping=False, loaded=True, read_only=False)
        self.invoke = AsyncMock()
        self.acp = ACPWorkspace(self.invoke, environment(), write=True, confirm=True)

    async def call(self, request, method, **params):
        return await self.acp.request(self.thread, request, method, dict(sessionId=self.thread.id, **params))

    async def test_text_read_preserves_line_endings_and_uses_byte_cursor(self):
        self.invoke.side_effect = [{"text": "one\r", "baseline": 1, "next_offset": 4},
                                   {"text": "\n二\r\nthree", "baseline": 1, "next_offset": None}]
        result = await self.call(1, "fs/read_text_file", path="/project/example", line=2, limit=1)
        self.assertEqual(result, {"content": "二\r\n"})
        self.assertEqual(self.invoke.await_args.kwargs["arguments"]["offset"], 4)
        self.invoke.side_effect = [{"text": "one", "baseline": 1, "next_offset": 3},
                                   {"text": "two", "baseline": 2, "next_offset": None}]
        with self.assertRaises(RuntimeFault) as changed:
            await self.call(2, "fs/read_text_file", path="/project/example")
        self.assertEqual(changed.exception.code, "ARTIFACT_CHANGED")

    async def test_windows_write_uses_managed_draft_and_stable_action_keys(self):
        self.acp = ACPWorkspace(self.invoke, dict(environment(), path_separator="\\"), write=True, confirm=False)
        path = r"Z:\project files\说明.txt"
        self.invoke.side_effect = [{"draft_id": "initial"}, {}, {}] * 2
        for _ in range(2):
            self.assertEqual(await self.call(9, "fs/write_text_file", path=path, content="Text"), {})
        calls = [call.kwargs for call in self.invoke.await_args_list]
        self.assertEqual(calls[:3], calls[3:])
        self.assertEqual(len({call["action_id"] for call in calls}), 3)
        self.assertEqual([call["arguments"] for call in calls[:3]], [
            {"operation": "open", "path": path},
            {"operation": "write", "draft_id": "initial", "content": "Text"},
            {"operation": "commit", "draft_id": "initial"}])

    async def test_inactive_sessions_ungranted_methods_and_relative_paths_are_refused(self):
        self.acp = ACPWorkspace(self.invoke, dict(environment(), commands=False), write=False, confirm=True)
        self.assertEqual(self.acp.capabilities(), {"fs": {"readTextFile": True, "writeTextFile": False},
                                                   "terminal": False})
        for method, params in (("fs/write_text_file", {"path": "/project/file", "content": "x"}),
                               ("terminal/create", {"command": "example"}),
                               ("fs/read_text_file", {"path": "local"})):
            with self.assertRaises(RuntimeFault):
                await self.call(1, method, **params)
        with self.assertRaises(RuntimeFault):
            await self.acp.request(self.thread, 1, "fs/read_text_file", {"sessionId": "another", "path": "/project/file"})
        self.thread.stopping = True
        with self.assertRaises(RuntimeFault):
            await self.call(2, "fs/read_text_file", path="/project/file")
        self.invoke.assert_not_awaited()

    async def test_terminal_preserves_argument_boundaries_and_nonzero_exit_and_releases(self):
        self.invoke.return_value = {"command_session_id": "owned", "state": "running"}
        handle = await self.call(1, "terminal/create", command="example", args=["one two", ";&"],
                                 env=[{"name": "MODE", "value": "test"}], outputByteLimit=5)
        self.assertEqual(self.invoke.await_args.kwargs["arguments"],
                         {"argv": ["example", "one two", ";&"], "cwd": "/project",
                          "env": {"MODE": "test"}, "yield_time_ms": 0})
        self.assertEqual(handle, {"terminalId": "owned"})
        complete = {"state": "exited", "exit_code": 19, "isError": True, "process_stopped": True}
        self.invoke.side_effect = [dict(complete, stdout="hello界", stderr="", stdout_next_offset=8,
                                        stderr_next_offset=0, output_refs=[{"stream": "stdout", "saved_bytes": 11},
                                                                          {"stream": "stderr", "saved_bytes": 0}]),
                                   dict(complete, stdout="好", stderr="", stdout_next_offset=11, stderr_next_offset=0),
                                   complete, complete]
        output = await self.call(2, "terminal/output", **handle)
        self.assertEqual(output, {"output": "好", "truncated": True, "exitStatus": {"exitCode": 19, "signal": None}})
        self.assertEqual(await self.call(3, "terminal/wait_for_exit", **handle), output["exitStatus"])
        self.assertEqual(await self.call(4, "terminal/release", **handle), {})
        with self.assertRaises(RuntimeFault):
            await self.call(5, "terminal/output", **handle)

    async def test_wait_does_not_block_kill_or_claim_an_unverified_stop(self):
        waiting, stopped = asyncio.Event(), asyncio.Event()
        async def handle(method, *, tool, arguments, action_id):
            if arguments.get("yield_time_ms"):
                waiting.set()
                await stopped.wait()
                return {"state": "exited", "exit_code": -1, "isError": True}
            if arguments.get("terminate"):
                stopped.set()
                return {"state": "exited", "process_stopped": True, "isError": True}
            return {"state": "running"}
        self.invoke.side_effect = handle
        client = ACPWorkspaceProvider()
        client.workspace_client, client.workspace_tasks = self.acp, set()
        client.rpc, client.closed = SimpleNamespace(write=AsyncMock()), False
        self.acp.terminals["session", "owned"] = None
        params = dict(sessionId="session", terminalId="owned")
        async with asyncio.timeout(2):
            await client.requested(self.thread, 1, "terminal/wait_for_exit", params)
            await waiting.wait()
            await client.requested(self.thread, 2, "terminal/kill", params)
            await asyncio.gather(*client.workspace_tasks)
        self.assertEqual({call.args[0]["id"] for call in client.rpc.write.await_args_list}, {1, 2})
        self.invoke.side_effect = [{"state": "running"}, {"state": "unknown", "process_stopped": False}]
        with self.assertRaises(RuntimeFault):
            await self.call(3, "terminal/release", terminalId="owned")
        self.assertIn(("session", "owned"), self.acp.terminals)

    async def test_native_selection_requires_readback_and_retains_initial_value(self):
        self.thread.running = False
        self.acp.update(self.thread, config("standard"))
        rpc = SimpleNamespace(request=AsyncMock(side_effect=[config("fast"), config("standard"), config("standard")]))
        selected = await self.acp.configure(rpc, self.thread, {"model": "fast"})
        self.assertEqual([option["id"] for option in selected["options"]], ["model"])
        self.assertFalse(selected["options"][0]["inherited"])
        restored = await self.acp.configure(rpc, self.thread, {"model": None})
        self.assertTrue(restored["options"][0]["inherited"])
        with self.assertRaises(RuntimeFault):
            await self.acp.configure(rpc, self.thread, {"model": "fast"})
        with self.assertRaises(RuntimeFault):
            await self.acp.configure(rpc, self.thread, {"mode": "admin"})
        self.assertEqual(rpc.request.await_count, 3)

    async def test_packaged_plugins_require_a_verified_execution_boundary_before_launch(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for product in ("antigravity", "deepseek-harness", "hermes"):
            with self.subTest(product=product):
                folder = BUNDLED_ROOTS.get(product)
                if not folder:
                    build_provider(product, root)
                    folder = root / product
                    with ZipFile(next(root.glob(f"provider-{product}-*.zip"))) as archive:
                        archive.extractall(folder)
                entry = load_entry(folder / "provider.py", "acp_package")
                provider = entry.Provider(provider=product, project="project", directory=root,
                                          emit=AsyncMock(), executable=["synthetic"])
                self.addAsyncCleanup(provider.close)
                provider.projected = True
                with self.assertRaises(RuntimeFault) as error:
                    await provider.bind_workspace(environment())
                self.assertEqual(error.exception.code, "PROVIDER_UNSUPPORTED")
                self.assertIsNone(provider.rpc)
                self.assertIsNone(provider.workspace_client)
