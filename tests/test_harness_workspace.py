"""Exercise the packaged Harness adapter with a disposable ACP preset and model registry."""

import asyncio
import base64
import hashlib
import http.client
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch
from zipfile import ZipFile

from oea import MCPServer, SkillSource
from oea.contracts.configuration import ProjectWorkspace
from oea.contracts.errors import RuntimeFault
from oea.plugins.providers.acp_workspace import ACPWorkspace
from oea.plugins.service import NAMESPACE, PLUGIN_SCHEMA
from oea.storage.persistence import rows
from oea.workspace.service import SCHEMAS
from scripts.build_agent_plugins import build_provider
from projection_support import WebOrigin
from test_claude_workspace import LocalMessages
from test_optional_agent_plugins import load_entry
from test_peer_transport import PeerCase, call, eventually


class HarnessWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        build_provider("deepseek-harness", root)
        with ZipFile(next(root.glob("*.zip"))) as bundle:
            bundle.extractall(root)
        self.module = load_entry(root / "provider.py", "harness_adapter")
        self.client = self.module.Provider(provider="deepseek-harness", project="project", directory=root,
                                           emit=AsyncMock(), executable=["synthetic"])
        self.addAsyncCleanup(self.client.close)
        self.client.desktop = self.client.projected = True
        self.client.workspace_call = AsyncMock()
        self.env = dict(os="Windows", network="deny", project_dir=r"C:\project", shell=["pwsh"],
                        path_separator="\\", commands=True, write=True)
        self.key = secrets.token_hex(16)
        self.home = root / "personal-profile"
        self.enterContext(patch.dict(os.environ, DEEPSEEK_API_KEY=self.key, DEEPSEEK_BASE_URL="https://model.invalid",
                                     OEA_PROJECTED_PROVIDER="route", OEA_PROJECTED_DATA_DIR=str(root),
                                     DSH_HOME=str(self.home), NODE_OPTIONS="unrelated"))
        self.tree = (b"- id: agent\n- id: tool-fs\n- id: tool-pwsh\n- id: tool-web\n- id: new-plugin\n"
                     b"- id: agent-default-model\n  config: {provider: deepseek-official, model: native-default}\n"
                     b"- id: acp\n  config: {provider: deepseek-official, model: retired-alias}\n")
        self.enterContext(patch.object(self.module, "ACP_TREE", hashlib.sha256(self.tree).hexdigest()))
        self.probe = self.enterContext(patch.object(self.module, "inspect_client",
                                                    side_effect=[self.module.BUILD.encode(), self.tree]))

    async def test_only_bound_mcp_tools_and_project_instructions_enter_the_isolated_session(self):
        data = secrets.token_hex(12).encode()
        self.client.workspace_call.side_effect = [{"isFile": True, "size": len(data)},
                                                  {"data": base64.b64encode(data).decode(), "next_offset": None}]
        response = await self.client.bind_workspace(self.env)
        self.assertEqual(response["routes"], dict(files="project", instructions="project", tools="project",
                         commands="project", network="disabled", children="project", background="disabled"))
        self.assertTrue(response["write"] and response["confirm"])
        overlay = json.loads(Path(self.client.startup_arguments[1]).read_text(encoding="utf-8"))
        self.assertEqual({entry["id"] for entry in overlay if entry.get("disabled")},
                         {"tool-pwsh", "tool-web", "new-plugin"})
        workspace, = next(entry["insert"] for entry in overlay if "insert" in entry)
        self.assertTrue(workspace["name"].endswith("/workspace.mjs"))
        self.assertEqual(workspace["config"]["project"], self.env["project_dir"])
        self.assertIsNone(workspace["config"]["rg"])
        suffix = next(entry["config"]["personaSuffix"] for entry in overlay if entry.get("id") == "system-prompt")
        self.assertIn(data.decode(), suffix)
        self.assertIn(self.env["project_dir"], suffix)
        self.assertNotIn(str(self.client.directory), suffix)
        self.assertNotIn("NODE_OPTIONS", self.client.launch_environment)
        self.assertNotEqual(self.client.launch_environment["DSH_HOME"], str(self.home))
        self.assertNotIn("account", response)
        self.assertNotIn("DEEPSEEK_API_KEY", self.client.launch_environment)
        configs = {layer["id"]: layer["config"] for layer in overlay if "config" in layer}
        self.assertEqual(configs["acp"]["model"], "native-default")
        self.assertEqual(configs["credentials"], {"dshHome": str(self.home)})
        self.assertNotIn(self.key, json.dumps(overlay))
        options = self.client.session_options()
        self.assertEqual(options["cwd"], str(self.client.directory))
        self.assertEqual([server["name"] for server in options["mcpServers"]], ["project"])
        self.assertNotIn(self.key, json.dumps(options))

    async def test_changed_preset_and_missing_network_route_cannot_open_a_session(self):
        with self.assertRaises(RuntimeFault):
            await self.client.bind_workspace(dict(self.env, network="allow", commands=False, tools=[]))
        self.probe.assert_not_called()
        self.probe.side_effect = [self.module.BUILD.encode(), self.tree + b"- id: new-host\n"]
        with self.assertRaises(RuntimeFault):
            await self.client.bind_workspace(self.env)
        self.client.workspace_call.assert_not_awaited()
        self.assertIsNone(self.client.workspace_client)

    def test_web_mapping_requires_one_compatible_project_service(self):
        def tool(server, name, field):
            parameter = {"type": "string"}
            if field == "queries":
                parameter = {"type": "array", "items": parameter}
            return {"id": server + name, "name": server + "__" + name, "upstream_name": name,
                    "input_schema": {"properties": {field: parameter}, "required": [field]}}
        env = {"network": "allow", "tools": [
            tool("index", "web_search", "queries"), tool("pages", "web_fetch", "url")]}
        self.assertEqual(self.module.web_bindings(env), {
            "search": {"name": "index__web_search", "key": "queries"},
            "fetch": {"name": "pages__web_fetch", "key": "url"}})
        self.assertFalse(self.module.web_bindings(dict(env, network="deny")))
        env["tools"].append(tool("other", "web_search", "query"))
        env["tools"][1]["input_schema"]["required"].append("prompt")
        self.assertFalse(self.module.web_bindings(env))
        env["tools"].pop()
        env["tools"][0]["input_schema"]["properties"]["queries"]["items"]["type"] = "integer"
        self.assertFalse(self.module.web_bindings(env))

    async def test_linux_cli_uses_isolated_configuration_and_checks_the_preset_before_login(self):
        self.client.desktop = False
        self.client.executable = [str(self.client.directory / "dsh")]
        self.client.workspace_call.side_effect = RuntimeFault("NOT_FOUND", "Missing")
        with patch.object(self.module.sys, "platform", "linux"):
            await self.client.bind_workspace(self.env)
        isolated = self.client.launch_environment
        self.assertNotIn("ELECTRON_RUN_AS_NODE", isolated)
        self.assertNotIn("NODE_OPTIONS", isolated)
        self.assertEqual(isolated["HOME"], isolated["TMPDIR"])
        self.assertTrue(Path(isolated["XDG_CONFIG_HOME"]).is_relative_to(isolated["HOME"]))
        self.assertEqual(self.probe.call_count, 2)
        for probe in self.probe.call_args_list:
            self.assertNotIn("DEEPSEEK_API_KEY", probe.args[2])

    async def test_group_tools_are_reloaded_only_when_the_scope_changes(self):
        client = self.client
        client.workspace_client = ACPWorkspace(client.workspace_call, self.env, write=True, confirm=True)
        client.workspace_tasks = set()
        client.group_tools = False
        client.capabilities = {"sessionCapabilities": {"resume": {}}}
        client.rpc = AsyncMock()
        client.rpc.request.return_value = {"sessionId": "existing"}
        client.submit = AsyncMock()
        previous = client.rpc
        connections = []
        async def connect():
            client.rpc = AsyncMock()
            client.rpc.reader.done = Mock(return_value=False)
            client.rpc.request.return_value = {"sessionId": "existing"}
            connections.append(client.rpc)

        await client.create()
        message = {"sender": "Team", "content": "Review", "board_id": "private-board",
                   "consumer_id": "internal", "id": "private-message"}
        with patch.object(client, "connect", connect):
            await client.wake("existing", message)
            previous.close.assert_awaited_once()
            prompt = client.submit.await_args.args[1]
            self.assertIn("reply_to_group", prompt)
            self.assertNotIn("private-board", prompt)
            self.assertNotIn("private-message", prompt)
            await client.wake("existing", message)
            self.assertEqual(len(connections), 1)
            await client.send("existing", "Continue privately.")
        self.assertEqual(len(connections), 2)
        for rpc in connections:
            method, options = rpc.request.await_args.args
            self.assertEqual((method, options["sessionId"]), ("session/resume", "existing"))
            self.assertEqual([server["name"] for server in options["mcpServers"]], ["project"])

    async def test_incomplete_child_output_never_becomes_a_final_answer(self):
        client = self.client
        client.workspace_client = ACPWorkspace(client.workspace_call, self.env, write=True, confirm=True)
        client.workspace_tasks = set()
        client.rpc = AsyncMock()
        client.rpc.request.return_value = {"sessionId": "parent"}
        await client.create()
        client.threads["parent"].running = True
        for reason, expected in (("aborted", "interrupted"), ("failed", "failed")):
            event = {"parent": "parent", "id": reason, "title": "Review"}
            await client.receive({"method": "_oea/harness", "params": dict(event, type="started")})
            await client.receive({"method": "_oea/harness", "params": dict(event, type="ended",
                                  reason=reason, text="Unconfirmed partial text")})
            page = await client.child_history("parent", reason)
            self.assertEqual((page["state"], page["items"]), (expected, []))
        client.threads["parent"].running = False

    async def test_cancelled_parent_does_not_become_idle_before_native_children_drain(self):
        client = self.client
        client.workspace_client = ACPWorkspace(client.workspace_call, self.env, write=True, confirm=True)
        client.workspace_tasks = set()
        client.rpc = AsyncMock()
        client.rpc.request.return_value = {"sessionId": "parent"}
        await client.create()
        thread = client.threads["parent"]
        thread.running = thread.stopping = True
        thread.state = "running"
        closing, drained = asyncio.Event(), asyncio.Event()

        async def close(method, params):
            self.assertEqual((method, params), ("session/close", {"sessionId": "parent"}))
            closing.set()
            await drained.wait()

        client.rpc.request.side_effect = close
        reply = asyncio.sleep(0, result={"stopReason": "cancelled"})
        async with asyncio.timeout(3):
            result = asyncio.create_task(client.acp_result(thread, reply, 0))
            await closing.wait()
            self.assertTrue(thread.running)
            self.assertNotEqual(thread.state, "interrupted")
            drained.set()
            await result
        self.assertFalse(thread.running or thread.loaded)
        self.assertEqual(thread.state, "interrupted")

    def profile(self, text, profile="desktop"):
        path = self.home / "profiles" / profile / "cordis.patch.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    async def test_private_acp_respects_its_explicit_model_and_keeps_its_own_profile(self):
        self.client.projected = False
        self.probe.side_effect = [self.tree]
        self.profile("- id: agent-default-model\n  config: {model: desktop-choice}")
        self.profile("- id: acp\n  config: {model: private-choice}\n- id: credentials\n  config: {path: custom}", "acp")
        with patch.object(self.module.ACP, "connect", AsyncMock()):
            await self.client.connect()
        overlay = json.loads(Path(self.client.startup_arguments[1]).read_text("utf-8"))
        self.assertEqual(overlay, [{"id": "acp", "config": {"provider": "deepseek-official", "model": "private-choice"}}])
        self.assertEqual(self.probe.call_args.args[-1], "--dump-default-config")
        self.assertNotIn("DEEPSEEK_API_KEY", self.probe.call_args.args[2])

    async def test_native_model_selection_is_inherited_without_installing_the_users_plugins(self):
        self.profile("""
- id: agent-default-model
  config: {provider: deepseek-official, model: selected}
- id: llm-deepseek
  config:
    baseURL: 'https://example.invalid/anthropic'
    models: [{id: selected, inputModalities: [text, image]}]
- insert:
    - id: user-plugin
      name: !!js "throw new Error('never evaluated')"
- id: tool-pwsh
  disabled: false
""")
        self.client.workspace_call.side_effect = RuntimeFault("NOT_FOUND", "Missing")
        os.environ.pop("DEEPSEEK_API_KEY", None)
        await self.client.bind_workspace(self.env)
        overlay = json.loads(Path(self.client.startup_arguments[1]).read_text("utf-8"))
        settings = {layer["id"]: layer for layer in overlay if "id" in layer}
        self.assertEqual(settings["acp"]["config"], {"provider": "deepseek-official", "model": "selected"})
        self.assertEqual(settings["llm-deepseek"]["config"]["baseURL"], "https://example.invalid/anthropic")
        self.assertEqual(settings["llm-deepseek"]["config"]["models"][0]["id"], "selected")
        self.assertTrue(settings["tool-pwsh"]["disabled"])
        self.assertNotIn("user-plugin", str(overlay))
        self.profile("- id: acp\n  config: {provider: deepseek-account, model: account-choice}", "acp")
        layers = self.module.workspace_overlay(self.tree, self.client.directory, self.home, True)
        self.assertEqual(next(row["config"]["model"] for row in layers if row.get("id") == "acp"), "account-choice")
        self.assertNotIn("example.invalid", str(layers))

    async def test_untrusted_model_routes_are_not_replaced_with_a_different_connection(self):
        for invalid in ("- id: acp\n  config: {provider: unsupported, model: selected}",
                        "- id: agent-default-model\n  config: {model: !!js 'dynamic()'}",
                        "- id: llm-deepseek\n  config: {baseURL: 'http://example.invalid'}",
                        "- id: llm-deepseek\n  config: {models: [{id: custom, headers: {}}]}",
                        "- id: llm-deepseek\n  name: custom-plugin\n  config: {}",
                        "- id: credentials\n  config: {path: unrelated}",
                        "- id: llm-deepseek\n  config: {apiKeyEnv: OEA_PROJECTED_PROVIDER}"):
            self.profile(invalid, "acp")
            self.probe.side_effect = [self.module.BUILD.encode(), self.tree]
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeFault):
                await self.client.bind_workspace(self.env)
        self.client.workspace_call.assert_not_awaited()
        self.assertIsNone(self.client.rpc)

    async def test_missing_instruction_file_does_not_hide_permission_failures(self):
        self.client.workspace_call.side_effect = RuntimeFault("NOT_FOUND", "Missing")
        self.assertIn(self.env["project_dir"], await self.client.project_context(self.env))
        self.client.workspace_call.side_effect = RuntimeFault("PERMISSION_DENIED", "Unavailable")
        with self.assertRaises(RuntimeFault) as denied:
            await self.client.project_context(self.env)
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")

    async def test_native_override_survives_resume_and_can_revert_to_the_initial_default(self):
        def response(value):
            return {"sessionId": "conversation", "configOptions": [{
                "id": "reasoning_effort", "type": "select", "name": "Effort", "currentValue": value,
                "options": [{"name": v, "value": v} for v in ("low", "high")]}]}

        client = self.client
        client.workspace_client = ACPWorkspace(client.workspace_call, self.env, write=True, confirm=True)
        client.workspace_tasks = set()
        client.capabilities = {"sessionCapabilities": {"resume": {}}}
        client.rpc = AsyncMock()
        client.rpc.request.side_effect = [response("high"), response("low"), response("high")]
        self.enterContext(patch.dict(os.environ, OEA_PROJECTED_PROVIDER="route", OEA_PROJECTED_DATA_DIR="runtime"))
        with patch.object(client, "connect", AsyncMock()):
            await client.create()
            client.threads.clear()
            client.workspace_client = ACPWorkspace(client.workspace_call, self.env, write=True, confirm=True)
            with self.assertRaises(RuntimeFault):
                await client.resume("another-conversation")
            await client.resume("conversation")
        await client.receive({"method": "_oea/harness", "params": {
            "type": "policy", "id": "conversation", "project": self.env["project_dir"],
            "permission": "read-only", "review": "ask",
            "defaults": {"permission": "workspace-write", "review": "ask"}}})
        view = await client.workspace_controls("conversation")
        self.assertFalse(view["write"])
        current = next(field for field in view["options"] if field["id"] == "reasoning_effort")
        self.assertEqual((current["value"], current["inherited"]), ("low", False))
        reply = await client.workspace_configure("conversation", {"reasoning_effort": None})
        selected = next(field for field in reply["options"] if field["id"] == "reasoning_effort")
        self.assertEqual((selected["value"], selected["inherited"]), ("high", True))


class HarnessMessages(LocalMessages):
    def do_GET(self):
        if self.path == "/models" and self.headers.get("Authorization") == "Bearer " + self.server.auth:
            self.server.logins += 1
            return self.reply(b'{"data":[{"id":"deepseek-flash"}]}')
        self.reply(b'{"data":[]}')

    def do_POST(self):
        self.path = self.path.removeprefix("/anthropic")
        server = self.server
        if not hasattr(server, "child_plan"):
            return super().do_POST()
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        self.rfile = io.BytesIO(raw)
        body = json.loads(raw)
        history = json.dumps(body["messages"])
        child = server.child_prompt in history and server.parent_prompt not in history
        with server.lock:
            # The parent may continue while its child is executing.
            index = len(server.observed)
            if child:
                server.child_requests.add(index)
                server.calls.append(next(server.child_plan, None))
                server.results.append(json.dumps(body["messages"][-1]))
            elif index == server.first:
                server.calls.append(("subagent", {"name": "reader", "description": "Inspect project files",
                                                   "prompt": server.child_prompt}))
            else:
                server.calls.append(None)
            super().do_POST()


class CheckpointMessages(HarnessMessages):
    """Supply a distinct model response only to a native summary request."""

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        self.rfile = io.BytesIO(raw)
        server = self.server
        if b"CONTEXT CHECKPOINT COMPACTION" in raw:
            server.answers[len(server.observed)] = server.markers["summary"]
        super().do_POST()


@unittest.skipUnless(sys.platform == "linux" and os.getenv("OEA_TEST_HARNESS_NATIVE") == "1",
                     "Requires a matching Linux Harness CLI")
class LinuxHarnessPolicy(unittest.IsolatedAsyncioTestCase):
    async def test_native_session_keeps_windows_project_root_on_permission_change(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        build_provider("deepseek-harness", root)
        with ZipFile(next(root.glob("*.zip"))) as bundle:
            bundle.extractall(root)
        module = load_entry(root / "provider.py", "windows_project_harness")
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), HarnessMessages))
        server.auth, server.logins = secrets.token_hex(16), 0
        listener = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        listener.start()
        self.addCleanup(listener.join)
        self.addCleanup(server.shutdown)
        self.enterContext(patch.dict(os.environ, DEEPSEEK_API_KEY=server.auth, DSH_HOME=str(root / "native"),
                                     DEEPSEEK_BASE_URL=f"http://127.0.0.1:{server.server_port}/anthropic"))
        client = module.Provider(provider="deepseek-harness", project="project", directory=root,
                                 emit=AsyncMock(), executable=[])
        self.addAsyncCleanup(client.close)
        client.projected = True
        client.workspace_call = AsyncMock(side_effect=RuntimeFault("NOT_FOUND", "No project rules"))
        folder = r"C:\workspace\example"
        await client.bind_workspace(dict(os="Windows", network="deny", project_dir=folder, shell=["pwsh"],
                                         path_separator="\\", commands=False, write=True))
        # This handshake needs no tools or model turn. Only the ACP session
        # store uses a Linux directory. The policy must name the other OS.
        with patch.object(client, "session_options", return_value={"cwd": str(root), "mcpServers": []}):
            await client.connect()
            session = (await client.create())["session_id"]
            self.assertTrue((await client.workspace_controls(session))["write"])
            self.assertEqual(client.native_policy["project"], folder)
            updated = await client.workspace_configure(session, {"permission": "read-only"})
            self.assertFalse(updated["write"])
            self.assertTrue(updated["confirm"])
            self.assertEqual(client.native_policy["project"], folder)


WEB_INDEX = """
import http.client
import sys
from urllib.parse import quote
from mcp.server.fastmcp import FastMCP

service = FastMCP("index", log_level="WARNING")

@service.tool()
def web_search(query: str) -> str:
    if query == "missing":
        raise ValueError("Unknown collection")
    connection = http.client.HTTPConnection("127.0.0.1", int(sys.argv[1]), timeout=5)
    try:
        connection.request("GET", "/search?q=" + quote(query), headers={"X-Reader": sys.argv[2]})
        response = connection.getresponse()
        assert response.status == 200
        return response.read().decode()
    finally:
        connection.close()

service.run(transport="stdio")
"""


class ProjectWebOrigin(WebOrigin):
    def do_GET(self):
        if self.path != "/redirect":
            return super().do_GET()
        self.server.hits.append((self.path, self.headers.get("X-Reader")))
        self.send_response(302)
        self.send_header("Location", "/other")
        self.end_headers()


class WebMessages(HarnessMessages):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        self.rfile = io.BytesIO(raw)
        body = json.loads(raw)
        self.server.declarations.append({item["name"]: set(item["input_schema"]["properties"])
                                         for item in body.get("tools", []) if item["name"].startswith("web_")})
        last = body["messages"][-1]["content"]
        if isinstance(last, list) and last[0]["type"] == "tool_result":
            self.server.tool_text.append(last[0]["content"][0]["text"])
        super().do_POST()


class CommandMessages(HarnessMessages):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        self.rfile = io.BytesIO(raw)
        body = json.loads(raw)
        blocks = body["messages"][-1]["content"]
        if isinstance(blocks, list) and blocks[0]["type"] == "tool_result":
            text = blocks[0]["content"][0]["text"]
            self.server.results.append(text)
            if len(self.server.results) == 4:
                running = json.loads(text)
                self.server.calls.append(("write_stdin", {"command_session_id": running["command_session_id"],
                    "chars": "continued\n", "stdout_offset": running["stdout_next_offset"],
                    "stderr_offset": running["stderr_next_offset"], "yield_time_ms": 8000}))
        super().do_POST()


@unittest.skipUnless(os.getenv("OEA_TEST_HARNESS_NATIVE") == "1" and os.getenv("OEA_TEST_NATIVE_COMPONENT"),
                     "Requires a matching Harness installation and native sandbox")
class NativeHarnessWorkspace(PeerCase):
    """Use a real client and a loopback-only model with disposable credentials."""

    async def open_host(self, name):
        return await super().open_host(name, allow_commands=name == "b")

    async def open_project(self, handler, *, network="deny", native_profile=False):
        import uvicorn
        from oea.web.app import create_app

        component = Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]).resolve(strict=True)
        self.enterContext(patch("oea.workspace.native.executable", return_value=component))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        server.auth, server.instruction, other = [secrets.token_hex(12) for _ in range(3)]
        server.observed, server.logins = [], 0
        server.answers, server.calls = {}, []
        server.forbidden = ["provider-workspaces", "mcp__project__", server.auth, other]
        server.markers = {"file": secrets.token_hex(12), "answer": secrets.token_hex(12)}
        server.project = folder = self.root / "project"
        folder.mkdir()
        (folder / "AGENTS.md").write_text(server.instruction, encoding="utf-8")
        (folder / "input.txt").write_text(server.markers["file"], encoding="utf-8")
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        service = self.enterContext(socket.socket())
        service.bind(("127.0.0.1", 0))
        app = create_app(host=self.a, client_url=f"http://127.0.0.1:{service.getsockname()[1]}")
        http = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, proxy_headers=False))
        runner = asyncio.create_task(http.serve(sockets=[service]))
        async def stop():
            http.should_exit = True
            await asyncio.wait_for(runner, 10)
        self.addAsyncCleanup(stop)
        self.addAsyncCleanup(self.a.peers.projections.close)
        await eventually(lambda: asyncio.sleep(0, result=http.started), bool)
        native = self.root / "native"
        endpoint = f"http://127.0.0.1:{server.server_port}/anthropic"
        self.enterContext(patch.dict(os.environ, DEEPSEEK_API_KEY=server.auth, DSH_HOME=str(native),
                                     DEEPSEEK_BASE_URL=endpoint))
        if native_profile:
            os.environ.pop("DEEPSEEK_API_KEY")
            profile = native / "profiles" / ("desktop" if os.name == "nt" else "tui")
            profile.mkdir(parents=True)
            (profile / "cordis.patch.yml").write_text(json.dumps([
                {"id": "agent-default-model", "config": {"provider": "deepseek-official", "model": "deepseek-v4-pro"}},
                {"id": "llm-deepseek", "config": {"baseURL": endpoint}},
                {"insert": [{"id": "personal-extension", "name": "not-installed-in-project"}]},
            ]), encoding="utf-8")
            store = native / ".credentials.yaml"
            # The pinned 0.3.0-rc.4 store uses a flat environment-name mapping.
            store.write_text(json.dumps({"DEEPSEEK_API_KEY": server.auth}), encoding="utf-8")
            store.chmod(0o600)
        package = self.root / "package"
        package.mkdir()
        build_provider("deepseek-harness", package)
        await self.a.plugins.install(str(next(package.glob("*.zip"))), "install")
        tools = self.root / "tools"
        tools.mkdir()
        binary = os.getenv("OEA_TEST_RG") or shutil.which("rg")
        self.assertTrue(binary, "Provide ripgrep on PATH or via OEA_TEST_RG")
        self.rg = tools / ("rg.exe" if os.name == "nt" else "rg")
        shutil.copy(binary, self.rg)
        workspace = ProjectWorkspace(write_scope="project", network=network, references=(tools,),
                                     environment={"PATH": str(tools) + os.pathsep + os.environ["PATH"]})
        await self.b.projects.create("Example", project_id="p", folder=folder, workspace=workspace)
        self.group = dict(project_id="p", session_id=(await self.b.sessions.create("p"))["id"])
        self.aid, bid = await self.pair(self.a, self.b)
        await call(self.a, "peers.set_provider_sharing", provider_id="deepseek-harness", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])
        action = await self.conversation()
        worker, = self.a.peers.projections.workers.values()
        (worker.directory / "input.txt").write_text(other, encoding="utf-8")
        return server, worker, action

    async def test_native_profile_selects_the_model_and_resolves_its_own_stored_credential(self):
        server, _, action = await self.open_project(HarnessMessages, native_profile=True)
        server.calls = [None]
        await action("send", text="Check the selected model.")
        page = await eventually(lambda: action("history"), lambda h: h["state"] in ("idle", "failed", "unknown"), 45)
        self.assertEqual(page["state"], "idle")
        request, = server.observed
        self.assertEqual(request["model"], "deepseek-v4-pro")
        self.assertTrue(request["auth"] and request["project"] and not request["foreign"])
        self.assertEqual(server.logins, 0)

    async def conversation(self, *, commands=True, write=True, **assets):
        link = await call(self.b, "peers.project_provider", provider_id="deepseek-harness", peer_id=self.aid,
                          **self.group, idempotency_key=secrets.token_hex(16),
                          workspace={"commands": commands, "write": write, **assets})

        async def action(name, **params):
            return await call(self.b, "peers.provider_action", action=name, link_id=link["id"],
                              params=params, idempotency_key=secrets.token_hex(16))
        return action

    async def web_services(self, model):
        import uvicorn
        from mcp.server.fastmcp import FastMCP

        origin = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), ProjectWebOrigin))
        base = f"http://127.0.0.1:{origin.server_port}"
        model.markers.update({key: secrets.token_hex(16) for key in ("index", "page", "body", "reference", "script")})
        origin.hits = []
        origin.pages = {"/search?q=sample": model.markers["index"], "/page": "<p>" + model.markers["page"] + "</p>"}
        thread = threading.Thread(target=origin.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(origin.shutdown)

        service = FastMCP("pages", json_response=True)

        @service.tool()
        def web_fetch(url: str) -> dict:
            assert url in (base + "/page", base + "/redirect")
            connection = http.client.HTTPConnection("127.0.0.1", origin.server_port, timeout=5)
            try:
                connection.request("GET", url.removeprefix(base), headers={"X-Reader": "project"})
                response = connection.getresponse()
                return {"url": url, "statusCode": response.status, "truncated": False,
                        "body": {"kind": "html", "content": response.read().decode()}}
            finally:
                connection.close()

        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        app = uvicorn.Server(uvicorn.Config(service.streamable_http_app(), log_level="warning", access_log=False))
        runner = asyncio.create_task(app.serve(sockets=[listener]))

        async def stop():
            await self.b.mcp.aclose()
            app.should_exit = True
            await asyncio.wait_for(runner, 10)
        self.addAsyncCleanup(stop)
        await eventually(lambda: asyncio.sleep(0, result=app.started), bool)
        script = self.root / "index.py"
        script.write_text(WEB_INDEX, encoding="utf-8")
        launch = (sys.executable, "-I", "-B", str(script), str(origin.server_port))
        index = MCPServer(id="index", command=(*launch, "project"))
        pages = MCPServer(id="pages", transport="streamable_http",
                          url=f"http://127.0.0.1:{listener.getsockname()[1]}/mcp")
        await self.a.mcp.save(MCPServer(id="index", command=(*launch, "runtime")))
        await self.a.mcp.save(pages)
        for connection in (index, pages):
            await self.b.mcp.save(connection)
            await self.b.mcp.discover(connection.id)
        plugin = self.root / "plugin"
        plugin.mkdir()
        manifest = {"$schema": PLUGIN_SCHEMA, "name": "pages", "extensions": {NAMESPACE: {"mcp_refs": ["pages"]}}}
        (plugin / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        installed = await self.b.plugins.install(str(plugin), "install")
        await self.a.plugins.install(str(plugin), "install-pages")
        for host, folder in ((self.a, self.root), (self.b, model.project)):
            skill = folder / "guide"
            skill.mkdir()
            private = secrets.token_hex(16)
            model.forbidden.append(private)
            for name, key in (("SKILL.md", "body"), ("note.md", "reference"), ("check.py", "script")):
                value = model.markers[key] if host is self.b else private
                (skill / name).write_text(f"print('{value}')" if key == "script" else value, encoding="utf-8")
            await host.skills.register(SkillSource(id="guide", path=skill))
        return origin, base, index, installed["id"]

    async def test_workspace_edits_reopen_only_the_same_thread_with_new_mcp_and_skill_grants(self):
        model, _, initial = await self.open_project(WebMessages, network="allow")
        model.declarations, model.tool_text = [], []
        origin, base, _, plugin = await self.web_services(model)
        await initial("logout")
        action = await self.conversation(network=True)
        worker, = self.a.peers.projections.workers.values()
        thread = worker.thread_id
        link, = [link for link in (await call(self.b, "peers.projected_providers", **self.group))["items"]
                 if link["state"] == "active"]

        async def change(plugins, servers, skills):
            view = await call(self.b, "peers.provider_workspace", project_id="p", link_id=link["id"])
            await action("update_workspace", expected_revision=view["workspace_revision"],
                         workspace=dict(plugins=plugins, mcp_servers=servers, skills=skills, required=skills))

        async def send(text, *steps):
            model.calls.extend([*steps, None])
            result = await action("send", text=text)
            page = await eventually(lambda: action("history"), lambda h: h["state"] in ("idle", "failed"), 45)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(worker.thread_id, thread)
            return result, page

        await action("configure", expected_revision=(await action("controls"))["revision"], changes={"review": "never"})
        model.markers["first"] = key = secrets.token_hex(12)
        await send(key)
        await change([plugin], ["index"], ["guide"])
        result, page = await send("Read project resources.", ("web_search", {"queries": ["sample"]}),
                                  ("web_fetch", {"url": base + "/page"}),
                                  ("load_skill", {"skill_id": "guide", "path": "note.md"}))
        self.assertEqual(result["workspace_reload"], "resumed")
        self.assertTrue({"index", "page", "body", "reference", "first"} <= model.observed[-1]["markers"])
        self.assertTrue(any(item["text"] == key for item in page["items"]))
        self.assertEqual(origin.hits, [("/search?q=sample", "project"), ("/page", "project")])
        await change([], [], [])
        result, _ = await send("Check the available tools.")
        self.assertEqual(result["workspace_reload"], "resumed")
        self.assertFalse({"web_search", "web_fetch", "load_skill"} & model.observed[-1]["tools"])
        self.assertIn("first", model.observed[-1]["markers"])
        self.assertTrue(all(row["auth"] and not row["foreign"] for row in model.observed))

    async def test_web_tools_use_only_the_selected_services_across_revocation(self):
        model, _, action = await self.open_project(WebMessages, network="allow")
        model.declarations, model.tool_text = [], []
        origin, base, index, plugin = await self.web_services(model)
        search = ("web_search", {"queries": ["sample"]})
        fetch = ("web_fetch", {"url": base + "/page"})

        async def exercise(*steps):
            start = len(model.observed)
            model.calls.extend([*steps, None])
            await action("send", text="Check the selected project resources.")
            page = await eventually(lambda: action("history"), lambda h: h["state"] in ("idle", "failed"), 45)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(len(model.observed), start + len(steps) + 1)
            return model.observed[start:]

        with self.assertRaises(RuntimeFault) as denied:
            await self.conversation(mcp_servers=["index"])
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        _, blocked, unavailable = await exercise(search, fetch)
        self.assertFalse(any(model.declarations) or origin.hits)
        self.assertTrue(blocked["last_error"] and unavailable["last_error"])
        await action("logout")
        action = await self.conversation(network=True)
        _, blocked, unavailable = await exercise(search, fetch)
        self.assertTrue(blocked["last_error"] and unavailable["last_error"])
        self.assertFalse(any(model.declarations) or origin.hits)
        await action("logout")
        # Identical upstream names stay qualified. No implicit provider
        # choice, hosted search, or local HTTP route may fill the gap.
        await self.b.mcp.save(index.model_copy(update={"id": "other"}))
        await self.b.mcp.discover("other")
        action = await self.conversation(network=True, commands=False, mcp_servers=["index", "other"])
        await action("configure", expected_revision=(await action("controls"))["revision"], changes={"review": "never"})
        named = "mcp__other__web_search"
        declared, denied_search, qualified, failure = await exercise(
            search, (named, {"query": "sample"}), (named, {"query": "missing"}))
        self.assertTrue({named, "mcp__index__web_search"} <= declared["tools"])
        self.assertFalse(model.declarations[-1])
        self.assertTrue(denied_search["last_error"])
        self.assertIn("index", qualified["markers"])
        self.assertEqual(model.tool_text[-2], model.markers["index"])
        self.assertTrue(failure["last_error"])
        self.assertIn("Unknown collection", model.tool_text[-1])
        self.assertNotIn("structured_content", model.tool_text[-1])
        self.assertEqual(origin.hits, [("/search?q=sample", "project")])
        await action("logout")
        action = await self.conversation(network=True, mcp_servers=["index"], plugins=[plugin], skills=["guide"])
        await action("configure", expected_revision=(await action("controls"))["revision"], changes={"review": "never"})
        _, searched, fetched, redirect, body, note, script = await exercise(
            search, fetch, ("web_fetch", {"url": base + "/redirect"}),
            ("load_skill", {"skill_id": "guide"}),
            ("load_skill", {"skill_id": "guide", "path": "note.md"}),
            ("exec_command", {"argv": [sys.executable, "-B", "guide/check.py"], "yield_time_ms": 8000}))
        self.assertEqual(model.declarations[-1], {"web_search": {"queries"}, "web_fetch": {"url"}})
        self.assertIn("index", searched["markers"])
        self.assertIn("page", fetched["markers"])
        self.assertTrue(redirect["last_error"])
        for request, key in ((body, "body"), (note, "reference"), (script, "script")):
            self.assertIn(key, request["markers"])
        expected = [("/search?q=sample", "project")] * 2 + [("/page", "project"), ("/redirect", "project")]
        self.assertEqual(origin.hits, expected)
        model.first = len(model.observed)
        model.lock = threading.Lock()
        model.child_requests, model.results = set(), []
        model.child_prompt, model.parent_prompt = secrets.token_hex(12), secrets.token_hex(12)
        model.child_plan = iter([search, fetch])
        await action("send", text=model.parent_prompt)
        page = await eventually(lambda: action("history"), lambda h: h["state"] in ("idle", "failed"), 45)
        self.assertEqual(page["state"], "idle")
        del model.child_plan
        self.assertEqual(len(model.results), 3)
        self.assertIn(model.markers["index"], model.results[1])
        self.assertIn(model.markers["page"], model.results[2])
        expected.extend([("/search?q=sample", "project"), ("/page", "project")])
        self.assertEqual(origin.hits, expected)
        await self.b.mcp.save(index.model_copy(update={"enabled": False}), expected_revision=1)
        _, revoked, remaining = await exercise(search, fetch)
        self.assertTrue(revoked["last_error"])
        self.assertFalse(remaining["last_error"])
        self.assertEqual(origin.hits, expected + [("/page", "project")])
        self.assertFalse(self.a.mcp.connections)
        self.assertEqual(await self.a.store.call(lambda db: db.execute(
            "SELECT count(*) AS n FROM mcp_catalogs").fetchone()["n"]), 0)
        for host, count in ((self.a, 0), (self.b, 8)):
            self.assertEqual(await host.store.call(lambda db: db.execute(
                "SELECT count(*) AS n FROM tool_intents").fetchone()["n"]), count)
        self.assertTrue(all(row["auth"] and not row["foreign"] for row in model.observed))

    async def test_command_output_errors_and_live_handle(self):
        model, _, action = await self.open_project(CommandMessages)
        model.results = []
        await action("configure", expected_revision=(await action("controls"))["revision"], changes={"review": "never"})
        def run(script, wait=8000):
            return ("exec_command", {"argv": [sys.executable, "-I", "-B", "-c", script], "yield_time_ms": wait})
        model.calls = [
            ("read", {"file_path": "missing.txt"}),
            run("print('sample')"),
            run("import sys; print('partial'); print('reason',file=sys.stderr); sys.exit(7)"),
            run("print(input())", 0),
        ]
        await action("send", text="Run the checks.")
        page = await eventually(lambda: action("history"), lambda h: h["state"] in ("idle", "failed"), 60)
        self.assertEqual(page["state"], "idle")
        missing, ok, failed, active, continuation = model.results
        self.assertIn("missing.txt", missing)
        self.assertNotIn("action_id", missing)
        self.assertEqual(ok.strip(), "sample")
        self.assertIn("partial", failed)
        self.assertIn("[stderr]\nreason", failed)
        self.assertIn("[exit code: 7]", failed)
        self.assertNotIn("command_session_id", failed)
        self.assertIn(json.loads(active)["state"], ("running", "starting"))
        self.assertEqual(continuation.strip(), "continued")
        self.assertEqual([request["last_error"] for request in model.observed[1:]],
                         [True, False, True, False, False])
        self.assertFalse(any(request["foreign"] for request in model.observed))

    async def test_project_command_resume_and_public_reply_scope(self):
        server, worker, action = await self.open_project(HarnessMessages)
        group, folder, rg = self.group, server.project, self.rg
        replies = [secrets.token_hex(12) for _ in range(2)]
        command = ("Get-Content input.txt | Set-Content result.txt; Get-Content result.txt"
                   if os.name == "nt" else "cat input.txt | tee result.txt")
        server.calls = [
            ("exec_command", {"command": command, "cwd": str(folder), "yield_time_ms": 8000}),
            None, None, ("reply_to_group", {"text": replies[0]}), None,
            ("reply_to_group", {"text": replies[1]}), None, None,
        ]

        async def idle():
            page = await eventually(lambda: action("history"), lambda h: h["state"] in ("idle", "failed"), 45)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(page["items"][-1]["text"], server.markers["answer"])

        await action("send", text="Check the project.")
        pending = await eventually(lambda: call(self.b, "inbox.list", kind="workspace", status="pending"),
                                   lambda page: page["items"], 45)
        item, = pending["items"]
        self.assertEqual((item["preview"]["kind"], item["preview"]["target"]), ("command", command))
        await call(self.b, "inbox.resolve", request_id=item["id"], approve=True)
        await idle()
        self.assertEqual((folder / "result.txt").read_text().strip(), server.markers["file"])
        self.assertFalse((worker.directory / "result.txt").exists())
        self.assertIn("file", server.observed[-1]["markers"])
        def receipts(db):
            return rows(db, "SELECT result_json FROM peer_receipts WHERE op='workspace.invoke' AND status='done'")
        self.assertFalse(await self.a.store.call(receipts))
        saved, = await self.b.store.call(receipts)
        result = json.loads(saved["result_json"])
        self.assertTrue(result["process_stopped"] and result["exit_code"] == 0)
        await action("logout")
        await action("resume")
        restored, = self.a.peers.projections.workers.values()
        self.assertEqual(restored.thread_id, worker.thread_id)
        await action("send", text="Continue.")
        await idle()
        self.assertEqual(server.logins, 0)
        self.assertIn("answer", server.observed[-1]["markers"])
        await action("join")
        member, = (await self.b.members.list(**group))["items"]
        board = next(item["id"] for item in (await self.b.boards.list(**group))["items"] if item["scope"] == "session")
        server.forbidden.extend([board, member["id"], group["session_id"]])
        for index, reply in enumerate(replies, 1):
            if index == 2:
                revision = (await action("controls"))["revision"]
                await action("configure", changes={"permission": "read-only"}, expected_revision=revision)
            sent = await call(self.b, "messages.send", spec=dict(board_id=board, external_mentions=[member["id"]],
                              content="Question", idempotency_key=secrets.token_hex(16)))
            public = await eventually(lambda: self.b.messages.list(board, project_id="p"),
                                      lambda page: len(page["items"]) >= index * 2, 45)
            self.assertEqual(len(public["items"]), index * 2)
            self.assertIn((sent["id"], reply), [(row["reply_to"], row["content"]) for row in public["items"]])
            await idle()
        await action("configure", changes={"permission": None}, expected_revision=(await action("controls"))["revision"])
        await action("send", text="Continue privately.")
        await idle()
        self.assertEqual(len(server.observed), 8)
        private = set(SCHEMAS) | {"subagent", "read", "write", "edit", "glob", "grep"}
        for index, entry in enumerate(server.observed):
            self.assertTrue(entry["auth"] and entry["project"] and not entry["foreign"])
            extra = {"reply_to_group"} if 3 <= index < 7 else set()
            self.assertEqual(entry["tools"], private | extra)

        server.first = len(server.observed)
        server.lock = threading.Lock()
        server.child_requests, server.results = set(), []
        server.child_prompt, server.parent_prompt = secrets.token_hex(12), secrets.token_hex(12)
        server.child_plan = iter([
            ("read", {"file_path": "input.txt"}),
            ("write", {"file_path": "child.md", "content": "Native check"}),
            ("edit", {"file_path": "child.md", "old_string": "check", "new_string": "success"}),
            ("glob", {"pattern": "*.txt"}),
            ("grep", {"pattern": "Native", "include": "*.md"}),
            ("grep", {"pattern": "absent-needle"}),
        ])
        await action("send", text=server.parent_prompt)
        approvals = []
        async with asyncio.timeout(90):
            while True:
                pending = await call(self.b, "inbox.list", kind="workspace", status="pending")
                for item in pending["items"]:
                    preview = item["preview"]
                    if preview["kind"] == "file":
                        self.assertEqual(Path(preview["target"]), folder / "child.md")
                    else:
                        self.assertEqual(preview["kind"], "command")
                        self.assertEqual(Path(shlex.split(preview["target"])[0]), rg)
                        self.assertIn("--no-config", preview["target"])
                    approvals.append(preview["kind"])
                    await call(self.b, "inbox.resolve", request_id=item["id"], approve=True)
                if (await action("history"))["state"] not in ("running", "waiting"):
                    break
                await asyncio.sleep(.2)
        self.assertEqual(approvals, ["file", "file", "command", "command", "command"])
        self.assertEqual((folder / "child.md").read_text(encoding="utf-8"), "Native success")
        self.assertFalse((restored.directory / "child.md").exists())
        self.assertEqual(len(server.results), 7)
        self.assertIn(server.markers["file"], server.results[1])
        self.assertIn("input.txt", server.results[4])
        self.assertIn("Native success", server.results[5])
        self.assertIn("No matches found", server.results[6])
        for index, entry in enumerate(server.observed[server.first:], server.first):
            self.assertTrue(entry["project"] and entry["auth"] and not entry["foreign"] and not entry["last_error"])
            self.assertEqual(entry["tools"], private - {"subagent"} if index in server.child_requests else private)
        child, = (await action("children"))["items"]
        self.assertEqual((child["state"], child["parent_id"]), ("completed", restored.thread_id))
        async def child_answer():
            page = await action("child_history", child_id=child["id"])
            self.assertTrue(page["read_only"])
            self.assertEqual(page["items"][-1]["text"], server.markers["answer"])
            return page["items"]

        original = await child_answer()
        await action("logout")
        await action("resume")
        self.assertEqual(await child_answer(), original)

    async def test_native_checkpoint_scope_and_session_policy(self):
        import zstandard

        server, worker, action = await self.open_project(CheckpointMessages)
        other = await self.conversation(write=False, commands=False)
        server.markers.update({key: secrets.token_hex(12) for key in ("first", "tail", "summary", "private")})

        async def controls(target=action):
            settings = await target("controls")
            return {item["id"]: item for item in settings["options"]}

        async def configure(**changes):
            original = await action("controls")
            await action("configure", expected_revision=original["revision"], changes=changes)

        async def turn(text, target=action, *, approve=False):
            await target("send", text=text)
            if approve:
                pending = await eventually(lambda: call(self.b, "inbox.list", kind="workspace", status="pending"),
                                           lambda page: page["items"], 45)
                item, = pending["items"]
                self.assertEqual(item["preview"]["kind"], "file")
                await call(self.b, "inbox.resolve", request_id=item["id"], approve=True)
            page = await eventually(lambda: target("history"), lambda h: h["state"] in ("idle", "failed"), 45)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(page["items"][-1]["text"], server.markers["answer"])
            return server.observed[-1]

        async def write(name, *, allowed, approve=False):
            server.calls = [None] * len(server.observed) + [("write", {"file_path": name, "content": name})]
            request = await turn(name, approve=approve)
            self.assertEqual(request["last_error"], not allowed)
            self.assertFalse((worker.directory / name).exists())
            self.assertEqual((server.project / name).exists(), allowed)
            if allowed:
                self.assertEqual((server.project / name).read_text(encoding="utf-8"), name)

        defaults = await controls()
        second = await controls(other)
        self.assertFalse(second["permission"]["editable"] or second["review"]["editable"])
        with self.assertRaises(RuntimeFault) as denied:
            await other("configure", expected_revision=(await other("controls"))["revision"],
                        changes={"permission": "workspace-write"})
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        pro = next(item["id"] for item in defaults["model"]["choices"] if item["id"] != defaults["model"]["value"])
        await configure(model=pro, reasoning_effort="max", permission="read-only")
        await write("readonly.txt", allowed=False)
        await configure(permission="workspace-write")
        await write("confirmed.txt", allowed=True, approve=True)
        await configure(review="never")
        await write("granted.txt", allowed=True)

        # Fill the unmodified native window. Neither the server nor OEA
        # triggers compaction, adjusts token usage or supplies old messages.
        for index in range(50):
            marker = {0: "first", 42: "tail"}.get(index)
            text = (server.markers[marker] if marker else "") + secrets.token_hex(31500)
            request = await turn(text)
            if "summary" in request["markers"]:
                break
        self.assertEqual(len(server.answers), 1)
        self.assertIn("first", server.observed[next(iter(server.answers))]["markers"])
        self.assertTrue({"summary", "tail"} <= request["markers"])
        self.assertNotIn("first", request["markers"])
        self.assertEqual((request["model"], request["effort"]), ("deepseek-v4-pro", "max"))
        self.assertEqual(await controls(other), second)
        independent = await turn(server.markers["private"], other)
        self.assertEqual(independent["markers"], {"private"})
        self.assertEqual((independent["model"], independent["effort"]), ("deepseek-flash", "high"))
        await action("logout")
        log, = (worker.directory / "sessions").rglob("*.jsonl.zstd")
        with log.open("rb") as source, zstandard.ZstdDecompressor().stream_reader(source, read_across_frames=True) as f:
            events = list(map(json.loads, f.read().splitlines()))
        self.assertEqual(events[0]["id"], worker.thread_id)
        self.assertEqual([e["type"] for e in events if e["type"].startswith("compaction/")],
                         ["compaction/start", "compaction/summary", "compaction/end"])
        summary = next(e["data"] for e in events if e["type"] == "compaction/summary")
        self.assertTrue(summary["llmStreamCall"] and summary["shadowedTokenCount"] > 0)
        self.assertEqual(summary["summary"][0]["text"], server.markers["summary"])
        self.assertIn("approval/policy", {e["type"] for e in events})
        self.assertIn("sandbox/mode", {e["type"] for e in events})
        await action("resume")
        await write("resumed.txt", allowed=True)
        restored = server.observed[-1]
        self.assertTrue({"summary", "tail"} <= restored["markers"])
        self.assertTrue({"first", "private"}.isdisjoint(restored["markers"]))
        self.assertEqual((restored["model"], restored["effort"]), ("deepseek-v4-pro", "max"))
        await configure(permission="read-only")
        await write("narrowed.txt", allowed=False)
        await configure(permission=None, review=None, model=None, reasoning_effort=None)
        await action("logout")
        await action("resume")
        self.assertEqual(await controls(), defaults)
        await write("default.txt", allowed=True, approve=True)
        self.assertEqual((server.observed[-1]["model"], server.observed[-1]["effort"]), ("deepseek-flash", "high"))
        for entry in server.observed:
            self.assertTrue(entry["auth"] and entry["project"] and not entry["foreign"])
