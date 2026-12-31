"""The Claude SDK server exposes only the bound project's tool declarations."""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from oea import MCPServer, SkillSource
from oea.contracts.configuration import ProjectWorkspace
from oea.contracts.errors import RuntimeFault
from oea.plugins.providers import catalog
from oea.plugins.providers.catalog import BUNDLED_ROOTS
from oea.plugins.providers.cli import Thread
from oea.workspace.service import SCHEMAS, DESCRIPTIONS
from test_optional_agent_plugins import load_entry
from projection_support import WEB_SERVICE, WebOrigin, editable_skills
from test_peer_transport import PeerCase, call, eventually
from test_upstream_mcp import SERVER


CLAUDE_TOOLS = {"Read", "Write", "Edit", "Bash", "Grep", "Glob"}


COMMAND_TREE = '''
import os
from pathlib import Path
import subprocess
import sys
import time
role = sys.argv[1]
if role == "owner":
    subprocess.Popen([sys.executable, "-B", __file__, "descendant"])
with Path(role + ".lock").open("w+b") as f:
    f.write(b"x")
    f.flush()
    f.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    Path(role + ".ready").write_text("started")
    time.sleep(45)
    Path(role + ".late").write_text("unexpected completion")
'''


def locked(path):
    with path.open("r+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            return True
    return False


def control(method, params=None, *, server="project", request_id="request"):
    return {"type": "control_request", "request_id": request_id, "request": {
        "subtype": "mcp_message", "server_name": server,
        "message": {"jsonrpc": "2.0", "method": method, "id": 5, "params": params or {}}}}


class ClaudeWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.package = load_entry(BUNDLED_ROOTS["claude-code"] / "provider.py", "test_claude_project")
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = self.package.Provider(provider="claude-code", project="temporary", directory=root,
                                            emit=AsyncMock(), executable=["synthetic"])
        self.client.projected = True
        self.addAsyncCleanup(self.client.close)
        self.environment = {"commands": True, "tools": [{"name": name, "description": DESCRIPTIONS[name], "input_schema": schema}
                                      for name, schema in SCHEMAS.items()]}
        self.invoke = AsyncMock(return_value={"text": "example"})
        self.server = self.package.WorkspaceServer(self.environment, self.invoke)

    def connect_protocol(self):
        self.client.thread = Thread(self.client, "session")
        self.client.thread.running = True
        self.client.workspace_server = self.server
        self.client.workspace_tasks = {}
        self.client.rpc = SimpleNamespace(write=AsyncMock(), close=AsyncMock())

    async def exchange(self, packet):
        await self.client.receive(packet)
        await asyncio.gather(*self.client.workspace_tasks.values())
        response = self.client.rpc.write.await_args.args[0]["response"]
        self.assertEqual(response["request_id"], packet["request_id"])
        return response

    async def test_unverified_client_is_rejected_before_native_launch(self):
        with self.assertRaises(RuntimeFault) as refused:
            await self.client.bind_workspace(self.environment)
        self.assertEqual(refused.exception.code, "PROVIDER_UNSUPPORTED")
        self.assertIsNone(self.client.rpc)
        self.assertIsNone(self.client.workspace_server)

    async def test_workspace_uses_only_project_context_and_protocol_aliases(self):
        environment = dict(self.environment, os="Linux", arch="x86_64", shell=["/bin/sh", "-c"],
                           project_dir="/project", path_separator="/")
        inspect = AsyncMock(side_effect=RuntimeFault("NOT_FOUND", "No instructions"))
        server = self.package.WorkspaceServer(environment, inspect)
        body = await server.initialization()
        inspect.assert_awaited_once_with("inspect", operation="getMetadata", path="/project/CLAUDE.md")
        self.assertIn("/project", "".join(body["systemPrompt"]))
        self.assertEqual(body["toolAliases"]["mcp__project__Read"], "Read")
        self.assertFalse(server.permits("reply_to_group"))
        inspect.side_effect = RuntimeFault("PERMISSION_DENIED", "Unavailable")
        with self.assertRaises(RuntimeFault):
            await server.initialization()

    async def test_conflicting_authentication_never_falls_back_to_another_login(self):
        self.client.executable = [sys.executable]
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": secrets.token_hex(20),
                                     "ANTHROPIC_AUTH_TOKEN": secrets.token_hex(20)}):
            with self.assertRaises(RuntimeFault) as failure:
                await self.client.bind_workspace(self.environment)
        self.assertEqual(failure.exception.code, "LOGIN_CHANGED")
        self.assertIsNone(self.client.rpc)

    async def test_native_setting_requires_readback_and_model_specific_effort_support(self):
        settings = self.package.SessionSettings(self.client.directory, {"commands": False, "write": False})
        catalog_rows = [{"value": "default", "resolvedModel": "automatic", "displayName": "Automatic"},
                        {"value": "review", "resolvedModel": "review-model", "displayName": "Review",
                         "supportedEffortLevels": ["low", "high"]}]
        rpc = SimpleNamespace(control=AsyncMock())
        await settings.attach(rpc, catalog_rows, "review", resume=False)
        with self.assertRaises(RuntimeFault):
            await settings.update({"model": "automatic", "effort": "high"})
        rpc.control.assert_not_awaited()
        rpc.control.side_effect = [{}, {"applied": {"model": "automatic"}}]
        with self.assertRaises(RuntimeFault) as stale:
            await settings.update({"model": "review-model"})
        self.assertEqual(stale.exception.code, "REVISION_CONFLICT")
        self.assertFalse(settings.path.exists())
        rpc.control.side_effect = [{}, {"applied": {"model": "review-model", "effort": "low"}}]
        confirmed = await settings.update({"model": None})
        self.assertEqual(rpc.control.await_args_list[-2].kwargs["model"], "review")
        model, = [item for item in confirmed["options"] if item["id"] == "model"]
        self.assertTrue(model["inherited"])

    async def test_handshake_exposes_only_sdk_tools_and_preserves_project_validation(self):
        args = self.server.arguments()
        self.assertIn("--bare", args)
        self.assertIn("--strict-mcp-config", args)
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertEqual(json.loads(args[args.index("--mcp-config") + 1]),
                         {"mcpServers": {"project": {"name": "project", "type": "sdk"}}})
        self.connect_protocol()
        self.client.thread.running = False
        hello = await self.exchange(control("initialize", {"protocolVersion": "2025-06-18"}))
        self.assertEqual(hello["response"]["mcp_response"]["result"]["capabilities"], {"tools": {}})
        ready = control("notifications/initialized")
        del ready["request"]["message"]["id"]
        self.assertEqual((await self.exchange(ready))["response"]["mcp_response"], {"jsonrpc": "2.0", "result": {}})
        result = (await self.exchange(control("tools/list")))["response"]["mcp_response"]
        advertised = {tool["name"]: tool["inputSchema"] for tool in result["result"]["tools"]}
        self.assertEqual(set(advertised), set(SCHEMAS) | CLAUDE_TOOLS)
        self.assertNotIn("oneOf", advertised["exec_command"])
        self.assertIn("oneOf", SCHEMAS["exec_command"])
        self.assertNotIn("allOf", advertised["edit_file"])
        self.assertIn("allOf", SCHEMAS["edit_file"])
        self.invoke.assert_not_awaited()

    async def test_stable_tool_identity_and_unmodified_project_arguments(self):
        self.connect_protocol()
        arguments = {"path": "/project/example", "operation": "read"}
        for key in ("first", "replay"):
            response = await self.exchange(control("tools/call", {"name": "edit_file", "arguments": arguments},
                                                   request_id=key))
            message = response["response"]["mcp_response"]
            self.assertEqual(message["id"], 5)
            self.assertEqual(json.loads(message["result"]["content"][0]["text"]), {"text": "example"})
        first, repeated = self.invoke.await_args_list
        self.assertEqual(first, repeated)
        self.assertEqual(first.kwargs["arguments"], arguments)
        self.assertEqual(first.kwargs["tool"], "edit_file")
        self.assertNotIn("session", first.kwargs["action_id"])
        self.invoke.side_effect = RuntimeFault("PERMISSION_DENIED", "Permission revoked")
        declined = await self.exchange(control("tools/call", {"name": "edit_file", "arguments": arguments}))
        self.assertTrue(declined["response"]["mcp_response"]["result"]["isError"])

    async def test_neither_permission_prompts_nor_mcp_can_open_native_or_unrelated_tools(self):
        self.connect_protocol()
        for tool in ("Agent", "WebSearch", "mcp__another__edit_file", "mcp__project__agents.create"):
            result = await self.exchange({"type": "control_request", "request_id": "permission",
                                          "request": {"subtype": "can_use_tool", "tool_name": tool, "input": {}}})
            self.assertEqual(result["response"]["behavior"], "deny")
        for packet in (control("tools/call", {"name": "edit_file"}, server="another"),
                       control("tools/call", {"name": "agents.create"})):
            self.assertEqual((await self.exchange(packet))["subtype"], "error")
        with self.assertRaises(RuntimeFault):
            await self.client.receive(dict(control("tools/call", {"name": "edit_file"}), session_id="different"))
        self.client.thread.stopping = True
        self.assertEqual((await self.exchange(control("tools/call", {"name": "edit_file"})))["subtype"], "error")
        self.invoke.assert_not_awaited()

    async def test_disabled_commands_and_background_launch_cannot_use_compatibility_names(self):
        environment = {"commands": False, "tools": [item for item in self.environment["tools"]
                                                    if item["name"] not in ("exec_command", "write_stdin")]}
        readonly = self.package.WorkspaceServer(environment, self.invoke)
        for name in ("Grep", "Glob", "Bash"):
            self.assertNotIn(name, readonly.tools)
            self.assertFalse(readonly.permits(name))
        failed = await self.server.project.mcp("Bash", {"command": "echo test", "run_in_background": True}, 1)
        self.assertTrue(failed["isError"])
        self.invoke.assert_not_awaited()

    async def test_only_native_child_environment_is_replaced(self):
        env = dict(self.environment, os="Linux", os_version="6.6", shell=["/bin/bash", "-c"],
                   project_dir="/project", path_separator="/", write=False)
        self.client.workspace_tasks = {}
        self.client.workspace_call = AsyncMock(return_value={"isDirectory": False, "isFile": True})
        self.client.workspace_server = self.package.WorkspaceServer(env, self.client.workspace_call)
        self.client.workspace_init = {"systemPrompt": ["Parent instructions"]}
        children = self.package.ProjectChildren(self.client)
        await children.prepare()
        cwd = str(self.client.directory)
        native_shell = "unknown" if sys.platform == "linux" else "bash"
        source = (f"<env>\nWorking directory: {cwd}\nIs directory a git repo: No\nPlatform: {sys.platform}\n"
                  f"Shell: {native_shell}\nOS Version: Example\n</env>")
        prefix = children.prompt + "\n\nKeep this safety instruction.\nHere is useful information about the environment you are running in:\n"
        def payload(section):
            return json.dumps({"system": [{"type": "text", "text": "Identity"},
                                          {"type": "text", "text": prefix + section + "\nKeep this suffix."}],
                               "messages": [{"role": role, "content": source} for role in ("user", "assistant", "tool")],
                               "tools": [{"name": "Read", "description": source}]}).encode()
        with self.assertRaises(RuntimeFault):
            children.transform("/v1/messages", payload(source))
        children.active.add("child")
        expected = ("<env>\nWorking directory: /project\nIs directory a git repo: Yes\nPlatform: linux\n"
                    "Shell: bash\nOS Version: Linux 6.6\n</env>")
        self.assertEqual(children.transform("/v1/messages", payload(source)), payload(expected))
        for changed in (source + source, source.replace(cwd, "other"), source.replace("Platform", "Another"),
                        source.replace("</env>", "\nKeep this instruction.\n</env>")):
            with self.subTest(changed=changed), self.assertRaises(RuntimeFault):
                children.transform("/v1/messages", payload(changed))
        for extra in ({"run_in_background": True}, {"isolation": "worktree"}, {"subagent_type": "Explore"},
                      {"model": "other"}):
            self.assertFalse(children.permit({"input": {"subagent_type": "project", **extra}, "tool_use_id": "test"}))

    async def test_transcript_pointer_needs_a_session_bound_synthetic_summary(self):
        summary = load_entry(BUNDLED_ROOTS["claude-code"] / "adapter" / "summary.py", "test_claude_summary")
        self.connect_protocol()
        self.environment["write"] = False
        self.client.workspace_init = {"systemPrompt": ["Parent instructions"]}
        children = self.package.ProjectChildren(self.client)
        native = children.compaction = summary.NativeSummary(self.client.directory, "session")
        transcript = native.projects / "project" / "session.jsonl"
        model = "Keep this text: " + secrets.token_hex(12)
        before = summary.INTRO + "\n\nSummary:\n" + model
        after = "Continue the conversation from where it left off."
        text = before + summary.POINTER + str(transcript) + "\n" + after

        def payload(value, other="Original answer"):
            return json.dumps({"system": [{"type": "text", "text": "Identity"}],
                               "messages": [{"role": "user", "content": [
                                   {"type": "text", "text": "<system-reminder>Today</system-reminder>"},
                                   {"type": "text", "text": value}]},
                                   {"role": "assistant", "content": other},
                                   {"role": "user", "content": [{"type": "tool_result", "content": model}]}]},
                              ensure_ascii=False).encode()

        packet = {"type": "user", "uuid": "anchor", "isSynthetic": True,
                  "message": {"role": "user", "content": [{"type": "text", "text": text}]}}
        native.capture(packet)
        with self.assertRaises(RuntimeFault):
            children.transform("/v1/messages", payload(text))
        native.boundary({"compact_metadata": {"preserved_segment": {"anchor_uuid": "anchor"}}})
        native.capture(packet)
        self.assertEqual(children.transform("/v1/messages", payload(text)), payload(before + "\n\n" + after))
        self.assertEqual(children.transform("/v1/messages", payload(model)), payload(model))
        for changed in (payload(text.replace(model, "different")), payload(model, text), payload(text, text)):
            with self.assertRaises(RuntimeFault):
                children.transform("/v1/messages", changed)
        children.compaction = summary.NativeSummary(self.client.directory, "other")
        with self.assertRaises(RuntimeFault):
            children.transform("/v1/messages", payload(text))

    def test_tool_search_respects_service_choice_and_preserves_core_tools(self):
        direct = {"ANTHROPIC_BASE_URL": "https://api.anthropic.com"}
        gateway = {"ANTHROPIC_BASE_URL": "https://example.invalid"}
        catalog = [{"name": f"service__task{i}", "id": f"item{i}", "description": "Read a report.",
                    "input_schema": {"type": "object", "properties": {}}} for i in range(20)]
        for route, count, opt, expected in (
                (direct, 2, "", False), (direct, 20, "", True), (direct, 20, "false", False),
                (dict(direct, ANTHROPIC_MODEL="custom"), 20, "", False),
                (gateway, 20, "", False), (gateway, 20, "true", True), (direct, 20, "auto", False)):
            with self.subTest(route=route, count=count, setting=opt), patch.dict(
                    os.environ, {"ENABLE_TOOL_SEARCH": opt}, clear=True):
                env = dict(self.environment, tools=self.environment["tools"] + catalog[:count])
                server = self.package.WorkspaceServer(env, self.invoke)
                launch = dict(route, ENABLE_TOOL_SEARCH="false")
                server.enable_search(launch)
                self.assertEqual(launch["ENABLE_TOOL_SEARCH"] == "true", expected)
                self.assertFalse(server.permits("ToolSearch"))
                self.assertFalse(server.permits("DeferredToolPlaceholder"))
                self.assertEqual(set(server.tools), set(SCHEMAS) | CLAUDE_TOOLS | {i["name"] for i in catalog[:count]})

    async def test_ambiguous_web_tools_keep_their_server_names_and_bindings(self):
        tools = [dict(name=f"{key}__WebFetch", id=f"tool_{key}", upstream_name="WebFetch",
                      description=key, input_schema={"type": "object", "properties": {}})
                 for key in ("first", "second")]
        server = self.package.WorkspaceServer({"tools": tools}, self.invoke)
        self.assertFalse(server.permits("WebFetch"))
        reply = {"content": [{"type": "text", "text": "fetched"}], "isError": False}
        self.invoke.return_value = {"state": "completed", "result": reply}
        self.assertEqual(await server.project.call("second__WebFetch", {}, "read"), reply)
        self.assertEqual(self.invoke.await_args.kwargs["tool"], "tool_second")

    async def test_read_does_not_combine_lines_from_two_file_versions(self):
        first = {"text": "first\npar", "next_offset": 9, "baseline": {"sha256": "original"}}
        tail = {"text": "tial\nlast", "next_offset": None, "baseline": first["baseline"]}
        self.invoke.side_effect = [first, tail]
        selection = {"file_path": "note.txt", "offset": 2, "limit": 1}
        self.assertEqual(await self.server.project.call("Read", selection, 1), {"text": "partial\n"})
        self.assertEqual(self.invoke.await_args.kwargs["arguments"]["offset"], 9)
        self.invoke.side_effect = [first, dict(tail, baseline={"sha256": "changed"})]
        with self.assertRaises(RuntimeFault) as changed:
            await self.server.project.call("Read", selection, 2)
        self.assertEqual(changed.exception.code, "SOURCE_VERSION_CHANGED")

    async def test_cancel_does_not_block_the_control_reader_or_report_success(self):
        self.connect_protocol()
        started = asyncio.Event()

        async def wait(*args, **kwargs):
            started.set()
            await asyncio.Future()

        self.invoke.side_effect = wait
        async with asyncio.timeout(2):
            await self.client.receive(control("tools/call", {"name": "edit_file"}))
            await started.wait()
            task = self.client.workspace_tasks["request"]
            await self.client.receive({"type": "control_cancel_request", "request_id": "request"})
            await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(task.cancelled())
        self.assertFalse(self.client.workspace_tasks)
        self.client.rpc.write.assert_not_awaited()


class LocalMessages(BaseHTTPRequestHandler):
    """Serve a single synthetic tool sequence, retaining no model requests."""

    def log_message(self, *args):
        pass

    def reply(self, data, mime="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.split("?")[0] == "/v1/models" and self.headers.get("x-api-key") == self.server.auth:
            self.server.logins += 1
            self.reply(b'{"data":[{"id":"synthetic"}]}')
        else:
            self.reply(b'{"data":[]}')

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        server = self.server
        if self.path.split("?")[0] != "/v1/messages":
            server.probes = getattr(server, "probes", 0) + 1
            return self.reply(b"{}")
        body = json.loads(data)
        if "system" not in body:
            server.probes = getattr(server, "probes", 0) + 1
            return self.reply(b"{}")
        serialized = json.dumps(body)
        # The Messages API also accepts a plain system string, as used by Harness.
        system = body["system"]
        if isinstance(system, list):
            system = "\n".join(part.get("text", "") for part in system)
        declared = {item["name"] for item in body.get("tools", [])}
        results = [block for msg in body["messages"] if isinstance(msg["content"], list)
                   for block in msg["content"] if block.get("type") == "tool_result"]
        server.observed.append({
            "auth": self.headers.get("x-api-key") == server.auth,
            "model": body["model"],
            "effort": body.get("output_config", {}).get("effort"),
            "project": server.project.name in serialized and server.instruction in serialized,
            "foreign": any(value in serialized for value in server.forbidden),
            "tools": declared,
            "skill_ids": {identity for item in body.get("tools", []) if item["name"] == "load_skill"
                          for identity in item["input_schema"]["properties"]["skill_id"].get("enum", ())},
            "deferred": {item["name"] for item in body.get("tools", []) if item.get("defer_loading")},
            "references": {item["tool_name"] for result in results if isinstance(result.get("content"), list)
                           for item in result["content"] if item.get("type") == "tool_reference"},
            "git": "Is directory a git repo: Yes" in serialized,
            "project_context": ("Working directory: " + str(server.project)) in system,
            "web": {t["name"]: (t["description"], set(t["input_schema"]["properties"]))
                    for t in body.get("tools", []) if t["name"] in {"WebSearch", "WebFetch"}},
            "markers": {key for key, value in server.markers.items() if value in serialized},
            "last_error": bool(results and results[-1].get("is_error")),
            "echo": bool(results and "314159" in json.dumps(results[-1])),
            "shell": bool(results and "project-shell" in json.dumps(results[-1])),
        })
        step = len(server.observed) - 1
        content = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": getattr(server, "answers", {}).get(step, server.markers["answer"])}
        task = server.calls[step] if step < len(server.calls) else None
        if task:
            name, args = task
            content = {"type": "tool_use", "id": "toolu_" + secrets.token_hex(8), "name": name, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(args)}
        usage = {"input_tokens": getattr(server, "input_tokens", {}).get(step, 10), "output_tokens": 5}
        message = dict(id="msg_" + secrets.token_hex(8), type="message", role="assistant", model=body["model"],
                       content=[], stop_reason=None, stop_sequence=None, usage=usage)
        events = [
            dict(type="message_start", message=message),
            dict(type="content_block_start", index=0, content_block=content),
            dict(type="content_block_delta", index=0, delta=delta),
            dict(type="content_block_stop", index=0),
            dict(type="message_delta", delta={"stop_reason": "tool_use" if task else "end_turn",
                                              "stop_sequence": None}, usage=usage),
            dict(type="message_stop"),
        ]
        self.reply("".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode(),
                   "text/event-stream")


@unittest.skipUnless(os.getenv("OEA_TEST_CLAUDE_CLI") and os.getenv("OEA_TEST_NATIVE_COMPONENT"),
                     "Requires an explicit Claude Code executable and matching native component")
class ClaudeWorkspaceIntegration(PeerCase):
    """Opt in to a real CLI and sandbox with a private, loopback-only Messages service."""

    async def open_host(self, name):
        return await super().open_host(name, allow_commands=name == "b")

    def serve(self, handler):
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        serving = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        serving.start()
        self.addCleanup(serving.join)
        self.addCleanup(server.shutdown)
        return server

    def model_server(self):
        executable = Path(os.environ["OEA_TEST_CLAUDE_CLI"]).resolve(strict=True)
        native = Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]).resolve(strict=True)
        self.enterContext(patch("oea.workspace.native.executable", return_value=native))
        lookup = catalog.command
        self.enterContext(patch.object(catalog, "command", lambda spec:
                                       (str(executable),) if spec.id == "claude-code" else lookup(spec)))
        server = self.serve(LocalMessages)
        server.auth = "synthetic-" + secrets.token_hex(24)
        server.logins = 0
        server.project = folder = self.root / ("project-" + secrets.token_hex(8))
        folder.mkdir()
        server.instruction = secrets.token_hex(12)
        server.forbidden = ["provider-workspaces", "private-machine-marker", server.auth]
        server.observed = []
        server.markers = {k: secrets.token_hex(10) for k in ("file", "command", "skill", "answer", "grep", "glob")}
        (folder / "CLAUDE.md").write_text(server.instruction, encoding="utf-8")
        selected = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "TEMP", "TMP", "TMPDIR", "SYSTEMROOT", "COMSPEC", "WINDIR", "PATHEXT",
            "PROGRAMFILES", "PYTHONDONTWRITEBYTECODE", "PYTHONUTF8", "OEA_TEST_RG"}}
        selected.update(ANTHROPIC_API_KEY=server.auth, ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_port}",
                        HOME=str(self.root), USERPROFILE=str(self.root), NO_PROXY="*")
        self.enterContext(patch.dict(os.environ, selected, clear=True))
        return server

    async def test_updated_skill_catalog_matches_the_cli_on_resume_and_in_place(self):
        server = self.model_server()
        server.calls = [None, ("load_skill", {"skill_id": "guide"}), None,
                        ("load_skill", {"skill_id": "review"}), None]
        server.markers["review"] = secrets.token_hex(12)
        send = await editable_skills(self, "claude-code", server.project,
                                     {"guide": server.markers["skill"], "review": server.markers["review"]})
        await send("Open this project.")
        self.assertNotIn("load_skill", server.observed[-1]["tools"])
        result, _ = await send("Read the guide.", ["guide"])
        self.assertEqual(result["workspace_reload"], "resumed")
        self.assertEqual(server.observed[-1]["skill_ids"], {"guide"})
        self.assertIn("skill", server.observed[-1]["markers"])
        result, page = await send("Read the review.", ["review"])
        self.assertEqual(result["workspace_reload"], "live")
        self.assertEqual(server.observed[-1]["skill_ids"], {"review"})
        self.assertIn("review", server.observed[-1]["markers"])
        self.assertIn("Open this project.", [item["text"] for item in page["items"]])

    async def test_cli_uses_project_tools_and_resumes_its_own_native_session(self):
        server = self.model_server()
        folder = server.project
        source = folder / "note.txt"
        source.write_text("first\n" + server.markers["file"] + "\nthird\n", encoding="utf-8")
        (folder / (server.markers["glob"] + ".sample")).write_text("find:" + server.markers["grep"], encoding="utf-8")
        tools = self.root / "tools"
        tools.mkdir()
        rg = os.getenv("OEA_TEST_RG") or shutil.which("rg")
        self.assertTrue(rg, "Provide project ripgrep on PATH or via OEA_TEST_RG")
        shutil.copy(rg, tools / ("rg.exe" if os.name == "nt" else "rg"))
        (folder / "verify.py").write_text(f"print('{server.markers['command']}')", encoding="utf-8")
        skill = self.root / "skill"
        skill.mkdir()
        (skill / "SKILL.md").write_text(server.markers["skill"], encoding="utf-8")
        script = self.root / "business.py"
        script.write_text(SERVER, encoding="utf-8")
        # Claude's names must reach the SDK server, never the native host tools.
        server.calls = [
            ("Read", {"file_path": "note.txt", "offset": 2, "limit": 1}),
            ("Write", {"file_path": "proof.txt", "content": "check-me"}),
            ("Edit", {"file_path": "proof.txt", "old_string": "check-me", "new_string": "verified"}),
            ("Glob", {"pattern": "*.sample"}),
            ("Grep", {"pattern": "find:", "glob": "*.sample", "output_mode": "content"}),
            ("Bash", {"command": "echo project-shell", "timeout": 10000}),
            ("exec_command", {"argv": [sys.executable, "-B", "verify.py"], "cwd": str(folder), "yield_time_ms": 8000}),
            ("load_skill", {"skill_id": "guide"}),
            ("example__echo", {"value": 314159}),
        ]
        aid, bid = await self.pair(self.a, self.b)
        settings = ProjectWorkspace(write_scope="project", network="allow", references=(tools,),
                                    environment={"PATH": str(tools) + os.pathsep + os.environ["PATH"]})
        await self.b.projects.create("Example", project_id="p", folder=folder, workspace=settings)
        session = await self.b.sessions.create("p")
        await self.b.skills.register(SkillSource(id="guide", project_id="p", path=skill))
        await self.b.mcp.save(MCPServer(id="example", command=(sys.executable, "-B", str(script)), allowed_tools=("echo",)))
        await self.b.mcp.discover("example")
        await call(self.a, "peers.set_provider_sharing", provider_id="claude-code", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])
        async def project():
            return await call(self.b, "peers.project_provider", peer_id=aid, provider_id="claude-code",
                              project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                              workspace={"commands": True, "write": True, "network": True,
                                         "skills": ["guide"], "mcp_servers": ["example"]})

        # A real, nonmatching executable answers --version but may not receive
        # the credential or reach the model service.
        with patch.object(catalog, "command", return_value=(sys.executable,)):
            with self.assertRaises(RuntimeFault) as wrong_build:
                await project()
        self.assertEqual(wrong_build.exception.code, "PROVIDER_UNSUPPORTED")
        self.assertFalse(self.a.peers.projections.workers)
        self.assertEqual((server.logins, server.observed), (0, []))
        link = await project()

        async def action(op, **params):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=op,
                              params=params, idempotency_key=secrets.token_hex(16))

        async def submit(text):
            await action("send", text=text)
            page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 45)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(page["items"][-1]["text"], server.markers["answer"])

        worker, = self.a.peers.projections.workers.values()
        (worker.directory / "note.txt").write_text("private-machine-marker", encoding="utf-8")
        controls = await action("controls")
        await action("configure", expected_revision=controls["revision"],
                     changes={"permission": "workspace-write", "review": "never"})
        await submit("Run the synthetic project check on @note.txt.")
        self.assertEqual(len(server.observed), len(server.calls) + 1)
        self.assertEqual((folder / "proof.txt").read_text(), "verified")
        self.assertFalse((worker.directory / "proof.txt").exists())
        self.assertEqual((worker.directory / "note.txt").read_text(), "private-machine-marker")
        self.assertTrue({"file", "command", "skill", "glob", "grep"} <= server.observed[-1]["markers"])
        self.assertTrue(server.observed[-1]["echo"])
        self.assertTrue(any(item["shell"] for item in server.observed))
        self.assertFalse(any(item["last_error"] for item in server.observed))
        await action("logout")
        with patch.dict(os.environ, ANTHROPIC_API_KEY="synthetic-" + secrets.token_hex(24)):
            with self.assertRaises(RuntimeFault) as changed:
                await action("resume")
        self.assertEqual(changed.exception.code, "LOGIN_CHANGED")
        await action("resume")
        self.assertEqual(server.logins, 2)
        await submit("Continue the previous check.")
        self.assertIn("answer", server.observed[-1]["markers"])
        self.assertEqual(len(server.observed), len(server.calls) + 2)
        await action("join")
        group = dict(project_id="p", session_id=session["id"])
        member, = (await self.b.members.list(**group))["items"]
        board = next(item["id"] for item in (await self.b.boards.list(**group))["items"] if item["scope"] == "session")
        server.forbidden.extend([board, member["id"], session["id"]])
        reply = "public-" + secrets.token_hex(10)
        private_count = len(server.observed)
        server.calls.extend([None, None, ("reply_to_group", {"text": "Wrong target", "board_id": "other"}),
                             ("reply_to_group", {"text": reply}), ("reply_to_group", {"text": reply})])
        sent = await call(self.b, "messages.send", spec=dict(board_id=board, external_mentions=[member["id"]],
                          content="A group question", idempotency_key=secrets.token_hex(16)))
        public = await eventually(lambda: self.b.messages.list(board, project_id="p"),
                                  lambda page: len(page["items"]) == 2, 15)
        self.assertIn((sent["id"], reply), [(row["reply_to"], row["content"]) for row in public["items"]])
        await eventually(lambda: action("history"), lambda page: page["state"] == "idle")
        self.assertTrue(server.observed[private_count + 1]["last_error"])
        self.assertFalse(server.observed[-1]["last_error"])
        self.assertEqual(len((await self.b.messages.list(board, project_id="p"))["items"]), 2)
        await submit("Continue privately.")
        expected = set(SCHEMAS) | CLAUDE_TOOLS | {"load_skill", "example__echo", "Agent"}
        for index, item in enumerate(server.observed):
            self.assertTrue(item["auth"] and item["project"])
            self.assertFalse(item["foreign"])
            extra = {"reply_to_group"} if private_count <= index < len(server.observed) - 1 else set()
            self.assertEqual(item["tools"], expected | extra)

    async def test_bare_cli_without_agent_delegation(self):
        cli = Path(os.environ["OEA_TEST_CLAUDE_CLI"]).resolve(strict=True)
        server = self.model_server()
        server.calls = [None]
        package = load_entry(BUNDLED_ROOTS["claude-code"] / "provider.py", "test_claude_bare")
        directory = self.root / "private"
        directory.mkdir()
        client = package.Provider(provider="claude-code", project="test", executable=[str(cli)],
                                  directory=directory, emit=AsyncMock())
        self.addAsyncCleanup(client.close)
        client.projected = True
        client.workspace_call = AsyncMock(side_effect=RuntimeFault("NOT_FOUND", "No instructions"))
        await client.bind_workspace(dict(project_dir=str(server.project), os="Windows" if os.name == "nt" else "Linux",
                                         arch="x86_64", path_separator=os.sep, shell=["sh"], tools=[],
                                         commands=False, write=False))
        task = await client.new()
        await client.send(task["session_id"], "Check the connection.")
        async with asyncio.timeout(20):
            while client.thread.running:
                await asyncio.sleep(.05)
        self.assertIsNone(client.delegation)
        self.assertEqual(len(server.observed), 1)
        self.assertFalse(server.observed[0]["tools"])

    async def test_cli_child_has_only_the_read_only_project_subset(self):
        await self.delegated_task(False)

    async def test_native_compaction_preserves_the_project_and_summary_after_resume(self):
        server = self.model_server()
        markers = server.markers
        markers.update({name: secrets.token_hex(12) for name in ("old", "summary", "child", "later")})
        (server.project / "note.txt").write_text(markers["file"], encoding="utf-8")
        # A synthetic near-window usage report triggers Claude's real compactor.
        # The following turn must carry its summary instead of the original text.
        os.environ["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = "100000"
        server.input_tokens = {1: 110000}
        server.answers = {2: "<summary>" + markers["summary"] + "</summary>",
                          4: markers["later"], 7: markers["child"]}
        read = ("Read", {"file_path": "note.txt"})
        agent = ("Agent", {"subagent_type": "project", "description": "Check project", "prompt": "Read the note."})
        server.calls = [None, None, None, read, None, agent, read, None, None]
        aid, bid = await self.pair(self.a, self.b)
        await self.b.projects.create("Example", project_id="p", folder=server.project)
        session = await self.b.sessions.create("p")
        await call(self.a, "peers.set_provider_sharing", provider_id="claude-code", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid])
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])

        async def create():
            return await call(self.b, "peers.project_provider", peer_id=aid, provider_id="claude-code",
                              project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16))

        async def action(op, **params):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=op,
                              params=params, idempotency_key=secrets.token_hex(16))

        async def send(text):
            await action("send", text=text)
            page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 30)
            self.assertEqual(page["state"], "idle")
            self.assertFalse(any(markers["summary"] in row.get("text", "") for row in page["items"]))

        link = await create()
        worker, = self.a.peers.projections.workers.values()
        native_id = worker.thread_id
        (worker.directory / "note.txt").write_text("private-machine-marker", encoding="utf-8")
        await send(markers["old"] + " long" * 4096)
        await send("Continue." + " input" * 4096)
        await send("Read the project note.")
        self.assertEqual(len(server.observed), 5)
        self.assertIn("old", server.observed[2]["markers"])
        self.assertNotIn("old", server.observed[3]["markers"])
        self.assertTrue({"summary", "file"} <= server.observed[4]["markers"])
        await action("logout")
        private = worker.directory / "profile" / ".claude"
        (private / "CLAUDE.md").write_text("private-machine-marker", encoding="utf-8")
        native, = private.glob("projects/*/" + native_id + ".jsonl")
        self.assertIn(markers["summary"], native.read_text(encoding="utf-8"))
        memory = native.parent / "memory"
        memory.mkdir(exist_ok=True)
        (memory / "MEMORY.md").write_text("private-machine-marker", encoding="utf-8")
        await action("resume")
        restored, = self.a.peers.projections.workers.values()
        self.assertEqual(restored.thread_id, native_id)
        saved = (await action("history"))["items"]
        self.assertEqual(sum(markers["old"] in item["text"] for item in saved), 1)
        self.assertEqual(saved[-1]["text"], markers["later"])
        await send("Verify the note with the project agent.")
        self.assertEqual((await action("history"))["items"][:len(saved)], saved)
        self.assertTrue({"summary", "later"} <= server.observed[5]["markers"])
        self.assertIn("file", server.observed[7]["markers"])
        self.assertIn("child", server.observed[8]["markers"])
        child, = (await action("children"))["items"]
        self.assertEqual(child["state"], "completed")
        await action("join")
        group = dict(project_id="p", session_id=session["id"])
        member, = (await self.b.members.list(**group))["items"]
        board = next(row["id"] for row in (await self.b.boards.list(**group))["items"] if row["scope"] == "session")
        reply = "reply-" + secrets.token_hex(10)
        server.calls.extend([("reply_to_group", {"text": reply}), None])
        await call(self.b, "messages.send", spec=dict(board_id=board, external_mentions=[member["id"]],
                      content="A group question", idempotency_key=secrets.token_hex(16)))
        public = await eventually(lambda: self.b.messages.list(board, project_id="p"),
                                  lambda page: len(page["items"]) == 2, 20)
        self.assertIn(reply, [row["content"] for row in public["items"]])
        await eventually(lambda: action("history"), lambda page: page["state"] == "idle")
        self.assertIn("summary", server.observed[-1]["markers"])
        self.assertIn("reply_to_group", server.observed[-1]["tools"])
        link = await create()
        await send("Start a separate conversation.")
        self.assertNotIn("reply_to_group", server.observed[-1]["tools"])
        self.assertFalse({"old", "summary", "later", "file", "child"} & server.observed[-1]["markers"])
        for request in server.observed:
            self.assertTrue(request["auth"] and request["project_context"] and request["project"])
            self.assertFalse(request["foreign"] or request["last_error"])

    async def test_model_effort_and_command_review_are_private_and_survive_resume(self):
        server = self.model_server()
        command = ("exec_command", {"argv": [sys.executable, "-B", "check.py"], "yield_time_ms": 8000})
        (server.project / "check.py").write_text(f"print('{server.markers['command']}')", encoding="utf-8")
        server.calls = [command, ("apply_patch", {"operation": "add", "path": "blocked.txt", "content": "blocked"}),
                        None, None, None, command, None]
        aid, bid = await self.pair(self.a, self.b)
        await self.b.projects.create("Example", project_id="p", folder=server.project,
                                     workspace=ProjectWorkspace(write_scope="configured", network="deny"))
        session = await self.b.sessions.create("p")
        await call(self.a, "peers.set_provider_sharing", provider_id="claude-code", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])

        async def create():
            link = await call(self.b, "peers.project_provider", peer_id=aid, provider_id="claude-code",
                              project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                              workspace={"commands": True, "write": False})
            return link["id"]

        async def action(link, op, **params):
            return await call(self.b, "peers.provider_action", link_id=link, action=op,
                              params=params, idempotency_key=secrets.token_hex(16))

        def fields(page):
            return {item["id"]: item for item in page["options"]}

        async def change(page, **changes):
            return await action(first, "configure", changes=changes, expected_revision=page["revision"])

        async def send(link, expected, *, approve=False):
            before = len(server.observed)
            await action(link, "send", text="Check the project settings.")
            if approve:
                page = await eventually(lambda: call(self.b, "inbox.list", kind="workspace", status="pending"),
                                        lambda p: bool(p["items"]), 20)
                pending, = page["items"]
                await call(self.b, "inbox.resolve", request_id=pending["id"], approve=True)
            result = await eventually(lambda: action(link, "history"), lambda p: p["state"] in ("idle", "failed"), 40)
            self.assertEqual(result["state"], "idle")
            self.assertGreater(len(server.observed), before)
            for request in server.observed[before:]:
                self.assertEqual(request["model"], expected["model"]["value"].partition("[")[0])
                self.assertEqual(request["effort"], expected["effort"]["value"])

        first, other = await create(), await create()
        current = await action(first, "controls")
        initial = fields(current)
        self.assertFalse(initial["permission"]["editable"])
        self.assertTrue(initial["review"]["editable"])
        self.assertEqual(fields(await action(other, "controls")), initial)
        with self.assertRaises(RuntimeFault) as denied:
            await change(current, permission="workspace-write")
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        # Select from the actual CLI catalog, including each model's effort choices.
        for choice in initial["model"]["choices"]:
            if choice["id"].partition("[")[0] == initial["model"]["value"].partition("[")[0]:
                continue
            current = await change(current, model=choice["id"])
            selected = fields(current)
            if "effort" in selected and len(selected["effort"]["choices"]) > 1:
                break
        else:
            self.fail("The CLI did not offer a second model with effort settings")
        level = next(item["id"] for item in selected["effort"]["choices"] if item["id"] != initial["effort"]["value"])
        current = await change(current, effort=level, review="never")
        selected = fields(current)
        self.assertFalse(any(selected[key]["inherited"] for key in ("model", "effort", "review")))
        self.assertFalse(server.observed)
        await send(first, selected)
        self.assertIn("command", server.observed[1]["markers"])
        self.assertTrue(server.observed[2]["last_error"])
        self.assertFalse((server.project / "blocked.txt").exists())
        self.assertFalse((await call(self.b, "inbox.list", kind="workspace"))["items"])
        await send(other, initial)
        await action(first, "logout")
        await action(first, "resume")
        current = await action(first, "controls")
        self.assertEqual(fields(current), selected)
        await send(first, selected)
        restored = await change(current, model=None, effort=None, review=None)
        self.assertEqual(fields(restored), initial)
        await send(first, initial, approve=True)
        self.assertEqual(fields(await action(other, "controls")), initial)
        self.assertEqual(len(server.observed), len(server.calls))

    async def test_cli_child_uses_project_commands_and_skill_and_restores_its_public_answer(self):
        await self.delegated_task(True)

    async def test_stop_ends_the_child_command_tree(self):
        await self.delegated_task(True, interrupt="stop")

    async def test_disabling_the_plugin_ends_the_child_command_tree(self):
        await self.delegated_task(True, interrupt="disable")

    async def test_revoking_the_share_ends_the_child_command_tree(self):
        await self.delegated_task(True, interrupt="revoke")

    async def check_interruption(self, operation, folder, action):
        roles = ("owner", "descendant")
        async with asyncio.timeout(25):
            while not all((folder / (role + ".ready")).exists() for role in roles):
                await asyncio.sleep(.05)
        locks = [folder / (role + ".lock") for role in roles]
        self.assertTrue(all(locked(path) for path in locks))
        session, = self.b.peers.workspace.sessions.live.values()
        record = session["record"]
        self.assertEqual(record["state"], "running")
        self.assertFalse(self.a.peers.workspace.sessions.live)
        if operation == "stop":
            await action("stop")
        elif operation == "disable":
            plugin = await self.a.plugins.get("provider-claude-code")
            disabled = await self.a.plugins.set_enabled(plugin["id"], False, plugin["revision"])
        else:
            await call(self.a, "peers.set_provider_sharing", provider_id="claude-code", visibility="private",
                       share_scope="all_peers", peer_ids=[])
        # Both exclusive OS locks must be released by actual process exit.
        async with asyncio.timeout(12):
            while self.b.peers.workspace.sessions.live or any(locked(path) for path in locks):
                await asyncio.sleep(.05)
        self.assertTrue(record["process_stopped"])
        self.assertEqual(record["termination"], "permission_changed")
        self.assertFalse(any(folder.glob("*.late")))
        self.assertFalse(any(self.a.root.rglob("*.ready")))
        if operation != "stop":
            with self.assertRaises(RuntimeFault):
                await action("send", text="Try again.")
        if operation == "disable":
            await self.a.plugins.set_enabled(disabled["id"], True, disabled["revision"])
            await eventually(lambda: call(self.b, "peers.catalog"),
                             lambda page: any(p["available"] for p in page["providers"]))
            with self.assertRaises(RuntimeFault):
                await action("send", text="Do not revive the old workspace.")
            with self.assertRaises(RuntimeFault):
                await action("resume")
            self.assertFalse(self.a.peers.projections.workers)

    async def delegated_task(self, writable, *, interrupt=None):
        server = self.model_server()
        answer = "child-" + secrets.token_hex(12)
        agent = ("Agent", {"subagent_type": "project", "description": "Check project", "prompt": "Check the note."})
        server.calls = [agent, ("Read", {"file_path": "note.txt"})]
        source = server.project / "note.txt"
        source.write_text(server.markers["file"], encoding="utf-8")
        aid, bid = await self.pair(self.a, self.b)
        await self.b.projects.create("Example", project_id="p", folder=server.project,
                                     workspace=ProjectWorkspace(write_scope="project", network="deny"))
        session = await self.b.sessions.create("p")
        workspace = {"write": writable, "commands": writable}
        if interrupt:
            (server.project / "job.py").write_text(COMMAND_TREE, encoding="utf-8")
            server.calls = [agent, ("exec_command", {"argv": [sys.executable, "-B", "job.py", "owner"],
                                                     "yield_time_ms": 30000})]
        elif writable:
            (server.project / ".git").mkdir()
            (server.project / "verify.py").write_text(f"print('{server.markers['command']}')", encoding="utf-8")
            skill = self.root / "skill"
            skill.mkdir()
            (skill / "SKILL.md").write_text(server.markers["skill"], encoding="utf-8")
            await self.b.skills.register(SkillSource(id="guide", project_id="p", path=skill))
            workspace["skills"] = ["guide"]
            server.calls.extend([
                ("Write", {"file_path": "result.txt", "content": "verified"}),
                ("exec_command", {"argv": [sys.executable, "-B", "verify.py"], "yield_time_ms": 8000}),
                ("load_skill", {"skill_id": "guide"}),
            ])
        server.answers = {len(server.calls): answer}
        server.calls.extend([None, None])
        await call(self.a, "peers.set_provider_sharing", provider_id="claude-code", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])
        link = await call(self.b, "peers.project_provider", peer_id=aid, provider_id="claude-code",
                          project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                          workspace=workspace)

        async def action(op, **params):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=op,
                              params=params, idempotency_key=secrets.token_hex(16))

        worker, = self.a.peers.projections.workers.values()
        (worker.directory / "note.txt").write_text("private-machine-marker", encoding="utf-8")
        if writable:
            controls = await action("controls")
            await action("configure", expected_revision=controls["revision"],
                         changes={"permission": "workspace-write", "review": "never"})
        await action("send", text="Ask the project agent to verify the note.")
        if interrupt:
            await self.check_interruption(interrupt, server.project, action)
            if interrupt == "disable":
                original = link["id"]
                server.calls = []
                server.answers = {}
                link = await call(self.b, "peers.project_provider", peer_id=aid, provider_id="claude-code",
                                  project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                                  workspace=workspace)
                self.assertNotEqual(original, link["id"])
                await action("send", text="Start a new conversation.")
                page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 30)
                self.assertEqual(page["state"], "idle")
                self.assertEqual(page["items"][-1]["text"], server.markers["answer"])
                self.assertFalse(any(server.project.glob("*.late")))
            return
        page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 45)
        self.assertEqual(page["state"], "idle")
        self.assertEqual(len(server.observed), len(server.calls))
        for index, request in enumerate(server.observed):
            self.assertTrue(request["auth"] and request["project_context"] and request["project"])
            self.assertFalse(request["foreign"] or request["last_error"])
            main = index in (0, len(server.calls) - 1)
            self.assertEqual("Agent" in request["tools"], main)
            if not main:
                self.assertEqual(request["git"], writable)
                self.assertFalse({"WebSearch", "reply_to_group"} & request["tools"])
                if not writable:
                    self.assertFalse({"exec_command", "Bash", "Write", "apply_patch"} & request["tools"])
        self.assertIn("file", server.observed[2]["markers"])
        self.assertNotIn(answer, str(page))
        child, = (await action("children"))["items"]
        self.assertEqual(child["state"], "completed")
        self.assertTrue(any(child["id"] in item.get("child_ids", []) for item in page["items"]))
        history = await action("child_history", child_id=child["id"])
        self.assertTrue(history["read_only"])
        self.assertEqual([item["text"] for item in history["items"]], [answer])
        with self.assertRaises(RuntimeFault):
            await action("child_history", child_id="unknown")
        if writable:
            self.assertTrue({"command", "skill"} <= server.observed[-2]["markers"])
            self.assertEqual((server.project / "result.txt").read_text(), "verified")
            self.assertFalse((worker.directory / "result.txt").exists())
            await action("logout")
            await action("resume")
            self.assertEqual(await action("child_history", child_id=child["id"]), history)
            start = len(server.calls)
            server.calls.extend([agent, ("load_skill", {"skill_id": "guide"}), None, None])
            await action("send", text="Ask the project agent for one more check.")
            await eventually(lambda: action("history"), lambda p: p["state"] == "idle", 45)
            self.assertIn("answer", server.observed[start]["markers"])
            self.assertIn("skill", server.observed[-2]["markers"])
            self.assertEqual(len((await action("children"))["items"]), 2)

    async def test_native_tool_search_finds_project_services_and_preserves_permissions(self):
        model = self.model_server()
        legacy = "claude-3-5-haiku-latest"
        os.environ.update(ENABLE_TOOL_SEARCH="true", ANTHROPIC_MODEL=legacy)
        model.calls = []
        model.markers.update(main=secrets.token_hex(12), child=secrets.token_hex(12))
        script = self.root / "reports.py"
        script.write_text("""
import sys
from mcp.server.fastmcp import FastMCP
server = FastMCP("reports", log_level="WARNING")
for i in range(32):
    def lookup(value: int) -> str:
        return sys.argv[value]
    server.tool(name=f"lookup_{i}", description=f"Check report {i}.")(lookup)
server.run(transport="stdio")
""", encoding="utf-8")
        service = MCPServer(id="reports", command=(sys.executable, "-I", "-B", str(script),
                                                    model.markers["main"], model.markers["child"]))
        await self.b.mcp.save(service)
        await self.b.mcp.discover("reports")
        aid, bid = await self.pair(self.a, self.b)
        await self.b.projects.create("Reports", project_id="p", folder=model.project,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.b.sessions.create("p")
        await call(self.a, "peers.set_provider_sharing", provider_id="claude-code", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])
        link = await call(self.b, "peers.project_provider", peer_id=aid, provider_id="claude-code",
                          project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                          workspace={"write": True, "network": True, "mcp_servers": ["reports"]})

        async def action(op, **params):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=op,
                              params=params, idempotency_key=secrets.token_hex(16))

        async def run(*calls):
            start = len(model.observed)
            model.calls.extend(calls)
            await action("send", text="Check the project report using @private.txt.")
            page = await eventually(lambda: action("history"), lambda page: page["state"] in ("idle", "failed"), 30)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(len(model.observed) - start, len(calls))
            return model.observed[start:]

        worker, = self.a.peers.projections.workers.values()
        (worker.directory / "private.txt").write_text("private-machine-marker", encoding="utf-8")
        initial = await action("controls")
        options = next(field for field in initial["options"] if field["id"] == "model")
        self.assertEqual(options["value"], legacy)
        supported = next(item["id"] for item in options["choices"] if item["id"] != legacy)
        tools = {f"reports__lookup_{i}" for i in range(32)}
        full, = await run(None)
        self.assertTrue(tools <= full["tools"])
        self.assertNotIn("ToolSearch", full["tools"])
        await action("configure", expected_revision=initial["revision"],
                     changes={"model": supported, "permission": "workspace-write", "review": "never"})

        def lookup(i):
            name = f"reports__lookup_{i}"
            return ("ToolSearch", {"query": "select:" + name}), (name, {"value": i})

        first, found, response = await run(*lookup(1), None)
        self.assertTrue({"Read", "Write", "Edit", "ToolSearch", "Agent"} <= first["tools"])
        self.assertFalse(tools & first["tools"])
        self.assertEqual(found["references"], {"reports__lookup_1"})
        self.assertEqual(found["deferred"] & tools, {"reports__lookup_1"})
        self.assertIn("main", response["markers"])
        delegate = ("Agent", {"description": "Check reports", "subagent_type": "project", "prompt": "Check a report."})
        _, child, resolved, result, _ = await run(delegate, *lookup(2), None, None)
        self.assertNotIn("Agent", child["tools"])
        self.assertIn("ToolSearch", child["tools"])
        self.assertIn("reports__lookup_2", resolved["references"])
        self.assertIn("child", result["markers"])
        await action("join")
        group = dict(project_id="p", session_id=session["id"])
        member, = (await self.b.members.list(**group))["items"]
        board = next(row["id"] for row in (await self.b.boards.list(**group))["items"] if row["scope"] == "session")
        reply = secrets.token_hex(10)
        model.calls.extend([("reply_to_group", {"text": reply}), None])
        await call(self.b, "messages.send", spec=dict(board_id=board, external_mentions=[member["id"]],
                   content="Review this report.", idempotency_key=secrets.token_hex(16)))
        public = await eventually(lambda: self.b.messages.list(board, project_id="p"),
                                  lambda page: len(page["items"]) == 2, 20)
        self.assertIn(reply, [row["content"] for row in public["items"]])
        await eventually(lambda: action("history"), lambda page: page["state"] == "idle")
        self.assertIn("reply_to_group", model.observed[-2]["tools"])
        await self.b.mcp.save(service.model_copy(update={"enabled": False}), expected_revision=1)
        private, denied = await run(lookup(1)[1], None)
        self.assertNotIn("reply_to_group", private["tools"])
        self.assertTrue(denied["last_error"])
        await action("configure", expected_revision=(await action("controls"))["revision"], changes={"model": None})
        again, = await run(None)
        self.assertTrue(tools <= again["tools"])
        self.assertNotIn("ToolSearch", again["tools"])
        self.assertFalse(getattr(model, "probes", 0))
        self.assertTrue(all(item["project"] and item["auth"] and not item["foreign"] for item in model.observed))
        self.assertFalse(self.a.mcp.connections)
        for host, count in ((self.a, 0), (self.b, 2)):
            self.assertEqual(await host.store.call(lambda db: db.execute(
                "SELECT count(*) AS n FROM tool_intents").fetchone()["n"]), count)

    async def test_web_names_use_only_the_authorized_project_connection(self):
        model = self.model_server()
        origin = self.serve(WebOrigin)
        origin.hits = []
        origin.pages = {"/search?q=sample": secrets.token_hex(10), "/page": secrets.token_hex(10)}
        model.markers.update(search=origin.pages["/search?q=sample"], page=origin.pages["/page"])
        web_calls = [
            ("WebSearch", {"query": "sample", "collection": "sample"}),
            ("WebFetch", {"url": f"http://127.0.0.1:{origin.server_port}/page", "prompt": "Read this page."}),
        ]
        model.calls = []
        script = self.root / "web_service.py"
        script.write_text(WEB_SERVICE, encoding="utf-8")
        aid, bid = await self.pair(self.a, self.b)
        await self.b.projects.create("Web", project_id="p", folder=model.project,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.b.sessions.create("p")
        launch = (sys.executable, "-I", "-B", str(script), str(origin.server_port))
        service = MCPServer(id="web", command=(*launch, "project"))
        await self.a.mcp.save(MCPServer(id="web", command=(*launch, "runtime")))
        await self.b.mcp.save(service)
        await self.b.mcp.discover("web")
        await call(self.a, "peers.set_provider_sharing", provider_id="claude-code", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])

        async def create(network, servers):
            link = await call(self.b, "peers.project_provider", peer_id=aid, provider_id="claude-code",
                              project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                              workspace={"network": network, "mcp_servers": servers, "write": True})
            return link["id"]

        async def action(op, **params):
            return await call(self.b, "peers.provider_action", link_id=identity, action=op,
                              params=params, idempotency_key=secrets.token_hex(16))

        async def exercise():
            start = len(model.observed)
            model.calls.extend([*web_calls, None])
            await action("send", text="Look up the sample and fetch its page.")
            page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 30)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(len(model.observed), start + 3)
            return model.observed[start:]

        with self.assertRaises(RuntimeFault) as denied:
            await create(False, ["web"])
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        identity = await create(True, [])
        first, searched, fetched = await exercise()
        self.assertFalse(first["web"])
        self.assertTrue(searched["last_error"] and fetched["last_error"])
        self.assertFalse(origin.hits)
        await action("logout")
        identity = await create(True, ["web"])
        options = await action("controls")
        await action("configure", expected_revision=options["revision"],
                     changes={"permission": "workspace-write", "review": "never"})
        first, searched, fetched = await exercise()
        self.assertEqual(first["web"], {
            "WebSearch": ("Search the selected project index.", {"query", "collection"}),
            "WebFetch": ("Read the selected project page.", {"url", "prompt"}),
        })
        self.assertIn("search", searched["markers"])
        self.assertIn("page", fetched["markers"])
        expected = [("/search?q=sample", "project"), ("/page", "project")]
        self.assertEqual(origin.hits, expected)
        # Revocation must invalidate a previously advertised tool, even if
        # the original CLI still holds a cached MCP schema.
        await self.b.mcp.save(service.model_copy(update={"enabled": False}), expected_revision=1)
        _, searched, fetched = await exercise()
        self.assertTrue(searched["last_error"] and fetched["last_error"])
        await action("logout")
        identity = await create(False, [])
        first, searched, fetched = await exercise()
        self.assertFalse(first["web"])
        self.assertTrue(searched["last_error"] and fetched["last_error"])
        self.assertEqual(origin.hits, expected)
        self.assertFalse(self.a.mcp.connections)
        for host, count in ((self.a, 0), (self.b, 2)):
            self.assertEqual(await host.store.call(lambda db: db.execute(
                "SELECT count(*) AS n FROM tool_intents").fetchone()["n"]), count)
