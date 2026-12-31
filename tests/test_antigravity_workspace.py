"""Antigravity's isolated main agent and its project-only MCP connection."""

import asyncio
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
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
from projection_support import WEB_SERVICE, WebOrigin, editable_skills
from test_optional_agent_plugins import load_entry
from test_peer_transport import PeerCase, call, eventually
from test_upstream_mcp import SERVER


class AntigravityWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        plugin = load_entry(catalog.BUNDLED_ROOTS["antigravity"] / "provider.py", "agy_workspace")
        self.module, self.subagents = plugin.workspace, plugin.subagents

    async def test_only_the_fixed_child_can_receive_a_foreground_call(self):
        from uuid import uuid4
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        thread = SimpleNamespace(id=str(uuid4()), running=True, stopping=False)
        client = SimpleNamespace(directory=root, threads={thread.id: thread}, project_tools={"edit_file"},
                                 project_prompt="Working directory: /work")
        scope = self.subagents.Reviews(client, {"os": "Linux", "project_dir": "/work", "path_separator": "/"})
        await scope.attach(thread.id)
        scope.begin(thread, "turn")
        path = "/v1beta/models/example:streamGenerateContent"
        self.assertTrue(self.subagents.allowed("POST", path, b"alt=sse"))
        self.assertFalse(self.subagents.allowed("GET", path, b"alt=sse"))
        self.assertFalse(self.subagents.allowed("POST", path, b"alt=sse&key=alternate"))

        def response(name, args):
            part = {"functionCall": {"name": name, "args": args}}
            data = {"candidates": [{"content": {"parts": [part]}}]}
            scope.inspect_response(path, "text/event-stream", json.dumps(data).encode())

        def request(names, prompt, parts):
            return {"systemInstruction": {"parts": [{"text": prompt}]},
                    "tools": [{"functionDeclarations": [{"name": n} for n in names]}],
                    "contents": [{"role": "user", "parts": parts}]}

        names = self.subagents._BASE_TOOLS
        source = [{"text": f"User text <user_information>{root}</user_information>"}]
        body = request(names | {"invoke_subagent"}, "Parent", source)
        raw = json.dumps(body).encode()
        self.assertEqual(scope.transform(path, raw), raw)
        args = {"TypeName": self.subagents.REVIEWER, "Prompt": "Inspect", "Role": "Reviewer"}
        for override in ({"Workspace": "branch"}, {"Workspace": "share"}, {"TypeName": "browser"},
                         {"Model": "other"}, {"hook": {}}, {"TypeName": "self"}):
            with self.subTest(override=override), self.assertRaises(RuntimeFault):
                response("invoke_subagent", args | override)
        for name in ("read_file", "run_command", "define_subagent", "manage_task", "send_message"):
            with self.assertRaises(RuntimeFault):
                response(name, {})
        with self.assertRaises(RuntimeFault):
            scope.inspect_response(path, "text/event-stream", b'{"candidates":[],"candidates":[]}')
        with self.assertRaises(RuntimeFault):
            response("call_mcp_tool", {"ServerName": "project", "ToolName": "edit_file", "Workspace": "branch"})
        response("invoke_subagent", args)
        child = str(uuid4())
        platform = "windows" if os.name == "nt" else "linux"
        prompt = self.subagents._CHILD + (
            f"The USER's OS version is {platform}.\nActive Workspaces:\n- {root}\nCommand Working Directory: {root}\n"
            f"Keep this safety rule.\nApp Data Directory: {scope.profile}\nConversation ID: {child}\n"
            f'</user_information>\n<subagent_reminder>\nYou are running as a subagent, invoked by a caller agent '
            f'(name: "parent", id: "{thread.id}").\n</subagent_reminder>')
        parts = [*source, {"functionResponse": {"name": "call_mcp_tool", "response": {"output": str(root)}},
                           "thoughtSignature": "opaque"}]
        body = request(names | {"send_message"}, prompt, parts)
        converted = json.loads(scope.transform(path, json.dumps(body).encode()))
        self.assertEqual(converted["contents"], body["contents"])
        generated = converted["systemInstruction"]["parts"][0]["text"]
        self.assertNotIn(str(root), generated)
        self.assertIn("Keep this safety rule.", generated)
        self.assertIn(client.project_prompt, generated)
        self.assertTrue(scope.permits(child + ":call"))
        self.assertFalse(scope.permits("unrelated:call"))
        with self.assertRaises(RuntimeFault):
            response("invoke_subagent", args)
        with self.assertRaises(RuntimeFault):
            response("send_message", {"Recipient": "other", "Message": "hello"})
        with self.assertRaises(RuntimeFault):
            response("call_mcp_tool", {"ServerName": "project", "ToolName": "reply_to_group", "Arguments": {}})
        response("send_message", {"Recipient": thread.id, "Message": "hello"})
        parent = request(names | {"invoke_subagent"}, "Parent", [
            {"functionResponse": {"name": "invoke_subagent", "response": {"output":
                self.subagents._SPAWN + json.dumps({
                    "conversationId": child, "workspaceUris": [root.as_uri()],
                    "logAbsoluteUri": (scope.profile / "brain" / child / ".system_generated/logs/transcript.jsonl").as_uri()
                }) + "\nOriginal native reply"}}}])
        receipt = json.loads(scope.transform(path, json.dumps(parent).encode()))
        output = receipt["contents"][0]["parts"][0]["functionResponse"]["response"]["output"]
        self.assertIn(child, output)
        self.assertIn("file:///work", output)
        self.assertNotIn(root.as_uri(), output)
        self.assertTrue(output.endswith("\nOriginal native reply"))
        thread.stopping = True
        with self.assertRaises(RuntimeFault):
            response("call_mcp_tool", {"ServerName": "project", "ToolName": "edit_file", "Arguments": {}})
        client.child_update = AsyncMock()
        await scope.finish("cancelled")
        thread.stopping = False
        scope.begin(thread, "next")
        scope.transform(path, raw)
        response("invoke_subagent", args)
        with self.assertRaises(RuntimeFault):
            scope.transform(path, json.dumps(body).encode())
        self.assertFalse(scope.permits(child + ":late"))

    def test_only_selected_mcp_requests_can_receive_single_call_permission(self):
        fields = {"ServerName": "project", "ToolName": "edit_file", "Arguments": {"path": "sample"}}
        request = {"toolCall": {"name": "call_mcp_tool", "rawInput": fields},
                   "options": [{"kind": "allow_always", "optionId": "all"}, {"kind": "allow_once", "optionId": "one"}]}
        permitted = self.module.permission
        self.assertEqual(permitted(request, {"edit_file"}), "one")
        for other in ({"name": "run_command"}, {"rawInput": dict(fields, ServerName="other")},
                      {"rawInput": dict(fields, ToolName="missing")}):
            self.assertIsNone(permitted(dict(request, toolCall=request["toolCall"] | other), {"edit_file"}))
        self.assertIsNone(permitted(dict(request, options=request["options"][:1]), {"edit_file"}))

    async def test_missing_or_conflicting_accounts_do_not_attempt_login(self):
        with patch.dict(os.environ, GOOGLE_API_KEY="synthetic"), patch("httpx.AsyncClient.get") as get:
            for key in ("", secrets.token_hex(12)):
                with self.assertRaises(RuntimeFault) as denied:
                    await self.module.verify_login("https://example.invalid", key)
                self.assertEqual(denied.exception.code, "LOGIN_CHANGED")
            get.assert_not_called()

    async def test_an_unmatched_executable_cannot_start_authentication(self):
        profile = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.object(self.module, "verify_login") as login:
            with self.assertRaises(RuntimeFault) as denied:
                await self.module.prepare_client((sys.executable,), profile, ["1.5.31", "1.6.7"])
            self.assertEqual(denied.exception.code, "PROVIDER_UNSUPPORTED")
            login.assert_not_called()
        self.assertFalse((profile / ".agents").exists())

    async def test_only_missing_project_instructions_may_be_omitted(self):
        project = {"project_dir": r"D:\project", "os": "Windows", "path_separator": "\\", "shell": ["pwsh"], "tools": []}
        callback = AsyncMock(side_effect=RuntimeFault("NOT_FOUND", "Missing"))
        prompt = await self.module.project_prompt(project, callback, [])
        self.assertIn(project["project_dir"], prompt)
        callback.assert_awaited_once_with("inspect", operation="getMetadata", path=r"D:\project\GEMINI.md")
        linux = dict(project, project_dir="/work/example", os="Linux", path_separator="/", shell=["/bin/sh"])
        self.assertIn("Platform: Linux", await self.module.project_prompt(linux, callback, []))
        callback.assert_awaited_with("inspect", operation="getMetadata", path="/work/example/GEMINI.md")
        callback.side_effect = RuntimeFault("PERMISSION_DENIED", "Denied")
        with self.assertRaises(RuntimeFault):
            await self.module.project_prompt(project, callback, [])


class GeminiMessages(BaseHTTPRequestHandler):
    """Loopback model protocol fixture. Keep only the verification outcomes."""

    def log_message(self, *args):
        pass

    def reply(self, data, mime="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/v1beta/models") and self.headers.get("x-goog-api-key") == self.server.key:
            self.reply(b'{"models":[{"name":"models/synthetic"}]}')
        else:
            self.reply(b'{}')

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if ":streamGenerateContent" not in self.path:
            return self.reply(b"{}")
        server = self.server
        body = json.loads(data)
        if getattr(server, "file_inputs", None):
            # Inspect title requests as well as normal model traffic.
            if any(marker.encode() in data for marker in server.forbidden):
                server.foreign_input = True
            if body.get("tools"):
                # A resumed CLI can append a native restart notice after the user request.
                current = next((part["text"] for item in reversed(body["contents"]) if item["role"] == "user"
                                for part in item["parts"] if part.get("text", "").startswith("<USER_REQUEST>\n")), "")
                server.delivered.update(query for query in server.file_inputs
                                        if current.startswith(f"<USER_REQUEST>\n{query}\n</USER_REQUEST>"))
        part = {"text": server.answer}
        tools = {fn["name"] for item in body.get("tools", []) for fn in item.get("functionDeclarations", [])}
        if tools:
            step = len(server.observed)
            outputs = [b["functionResponse"]["response"] for msg in body["contents"]
                       for b in msg["parts"] if "functionResponse" in b]
            server.observed.append({"tools": tools, "instructions": server.instruction.encode() in data,
                                    "foreign": any(text.encode() in data for text in server.forbidden),
                                    "restored": server.answer.encode() in data,
                                    "results": {name for name, marker in server.markers.items()
                                                if marker in json.dumps(outputs)},
                                    "unknown": "unknown tool" in json.dumps(outputs)})
            if step < len(server.tasks) and server.tasks[step]:
                name, args = server.tasks[step]
                part = {"functionCall": {"name": name, "args": args}}
            if getattr(server, "review", False):
                is_child = "send_message" in tools
                if is_child and server.review_tasks:
                    name, args = server.review_tasks.pop(0)
                    part = {"functionCall": {"name": name, "args": args}}
                elif not is_child and not server.invoked:
                    server.invoked = True
                    part = {"functionCall": {"name": "invoke_subagent", "args": {
                        "TypeName": "project-reviewer", "Role": "Project reviewer",
                        "Prompt": "Review the current project.", "Workspace": "inherit"}}}
        else:
            # The native CLI may request a short title for the new conversation.
            part = {"text": "Synthetic project"}
        reply = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}],
                 "usageMetadata": {"promptTokenCount": 30, "candidatesTokenCount": 3, "totalTokenCount": 33}}
        self.reply(b"data: " + json.dumps(reply).encode() + b"\n\n", "text/event-stream")


class ContinuityMessages(GeminiMessages):
    """A deterministic Gemini service. The real CLI decides when and how to compact."""

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if ":streamGenerateContent" not in self.path:
            return self.reply(b"{}")
        body = json.loads(raw)
        server = self.server
        count = 60
        part = {"text": "Synthetic title"}
        if body.get("tools"):
            contents = body["contents"]
            latest = contents[-1]["parts"][-1]
            summary = "Wrap your response in <summary>" in latest.get("text", "")
            checkpoint = next((item["text"] for message in contents for item in message["parts"]
                               if item.get("text", "").startswith("<CONTEXT_SUMMARY>")), "")
            prompt = body["systemInstruction"]
            responses = [p["functionResponse"]["response"] for message in contents for p in message["parts"]
                         if "functionResponse" in p]
            server.observed.append({
                "summary": summary, "checkpoint": server.checkpoint in checkpoint,
                "fact": server.fact.encode() in raw, "other": server.other.encode() in raw,
                "required": server.markers["skill"] in json.dumps(prompt),
                "skill": server.markers["skill"] in json.dumps(responses),
                "error": any("error" in item for item in responses),
                "instruction": server.instruction in json.dumps(prompt),
                "foreign": any(value.encode() in raw for value in server.forbidden),
                "environment": hashlib.sha256(json.dumps([prompt, body["tools"]], sort_keys=True).encode()).hexdigest(),
                "model": self.path.partition(":")[0],
                "reasoning": body["generationConfig"].get("thinkingConfig"),
            })
            if summary:
                part = {"text": f"<summary>{server.checkpoint} {server.fact}</summary>"}
            elif server.plan:
                name, arguments = server.plan.pop(0)
                part = {"functionCall": {"name": "call_mcp_tool", "args": {
                    "ServerName": "project", "ToolName": name, "Arguments": arguments}}}
            else:
                part = {"text": server.answer}
                if server.pressure:
                    # Simulated usage, not a claim to have submitted a million tokens.
                    count = 992000
                    server.pressure = False
        reply = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}],
                 "usageMetadata": {"promptTokenCount": count, "candidatesTokenCount": 3, "totalTokenCount": count + 3}}
        self.reply(b"data: " + json.dumps(reply).encode() + b"\n\n", "text/event-stream")


@unittest.skipUnless(os.getenv("OEA_TEST_AGY_CLI") and os.getenv("OEA_TEST_NATIVE_COMPONENT"),
                     "Requires the matching native component and Antigravity CLI executable")
class AntigravityIntegration(PeerCase):
    async def open_host(self, name):
        return await super().open_host(name, allow_commands=name == "b")

    async def open_service(self, handler):
        import uvicorn
        from oea.web.app import create_app

        executable = Path(os.environ["OEA_TEST_AGY_CLI"]).resolve(strict=True)
        native = Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]).resolve(strict=True)
        self.enterContext(patch("oea.workspace.native.executable", return_value=native))
        command = catalog.command
        self.enterContext(patch.object(catalog, "command", lambda spec:
                                       (str(executable),) if spec.id == "antigravity" else command(spec)))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        runner = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        runner.start()
        self.addCleanup(runner.join)
        self.addCleanup(server.shutdown)
        server.key = "synthetic-" + secrets.token_hex(16)
        server.observed = []
        server.answer = secrets.token_hex(12)
        server.instruction = secrets.token_hex(12)
        server.forbidden = ["provider-workspaces", server.key, "private-machine-marker"]
        server.markers = {key: secrets.token_hex(12) for key in ("file", "command", "skill")}
        server.markers["business"] = "314159"
        server.markers["shell"] = "project-shell"
        selected = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "TEMP", "TMP", "TMPDIR", "SYSTEMROOT", "COMSPEC", "WINDIR", "PATHEXT",
            "PROGRAMFILES", "PYTHONDONTWRITEBYTECODE", "PYTHONUTF8"}}
        selected.update(GEMINI_API_KEY=server.key, GOOGLE_GEMINI_BASE_URL=f"http://127.0.0.1:{server.server_port}",
                        HOME=str(self.root), USERPROFILE=str(self.root), NO_PROXY="*")
        self.enterContext(patch.dict(os.environ, selected, clear=True))
        listener = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        api = create_app(host=self.a, client_url=f"http://127.0.0.1:{listener.getsockname()[1]}")
        web = uvicorn.Server(uvicorn.Config(api, log_level="warning", access_log=False, proxy_headers=False))
        serving = asyncio.create_task(web.serve(sockets=[listener]))

        async def stop():
            await self.a.peers.projections.close()
            web.should_exit = True
            await asyncio.wait_for(serving, 10)

        self.addAsyncCleanup(stop)
        await eventually(lambda: asyncio.sleep(0, result=web.started), bool)
        return server

    async def test_updated_project_tools_use_the_same_native_conversation(self):
        server = await self.open_service(GeminiMessages)
        server.tasks = [None, ("call_mcp_tool", {"ServerName": "project", "ToolName": "load_skill",
                                                  "Arguments": {"skill_id": "guide"}})]
        folder = self.root / "project"
        folder.mkdir()
        send = await editable_skills(self, "antigravity", folder, {"guide": server.markers["skill"]})
        await send("Begin this project.")
        result, page = await send("Read the guide.", ["guide"])
        self.assertEqual(result["workspace_reload"], "resumed")
        self.assertIn("skill", server.observed[-1]["results"])
        self.assertTrue(server.observed[-1]["restored"])
        self.assertIn("Begin this project.", [item["text"] for item in page["items"]])

    async def test_native_checkpoint_resume_and_independent_session_settings(self):
        server = await self.open_service(ContinuityMessages)
        server.plan, server.pressure = [], False
        server.fact, server.other, server.checkpoint = (secrets.token_hex(12) for _ in range(3))
        folder = self.root / "project"
        folder.mkdir()
        (folder / "GEMINI.md").write_text(server.instruction)
        guide = self.root / "guide"
        guide.mkdir()
        (guide / "SKILL.md").write_text(server.markers["skill"])
        aid, bid = await self.pair(self.a, self.b)
        await self.b.projects.create("Example", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="deny"))
        session = await self.b.sessions.create("p")
        await self.b.skills.register(SkillSource(id="guide", project_id="p", path=guide))
        await call(self.a, "peers.set_provider_sharing", provider_id="antigravity", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda p: p["providers"])

        async def create():
            return await call(self.b, "peers.project_provider", peer_id=aid, provider_id="antigravity",
                              project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                              workspace={"commands": True, "write": True, "skills": ["guide"], "required": ["guide"]})

        async def action(link, operation, **params):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=operation,
                              params=params, idempotency_key=secrets.token_hex(16))

        async def send(link, text, *plan, approve=False):
            server.plan = list(plan)
            await action(link, "send", text=text)
            if approve:
                pending = await eventually(lambda: call(self.b, "inbox.list", kind="workspace"),
                                           lambda p: any(x["status"] == "pending" for x in p["items"]), 20)
                item, = [x for x in pending["items"] if x["status"] == "pending"]
                self.assertFalse((folder / "reviewed.txt").exists())
                await call(self.b, "inbox.resolve", request_id=item["id"], approve=True)
            page = await eventually(lambda: action(link, "history"), lambda p: p["state"] in ("idle", "failed"), 25)
            self.assertEqual(page["state"], "idle")
            self.assertFalse(server.plan)
            return server.observed[-1]

        async def change(link, **fields):
            before = await action(link, "controls")
            return await action(link, "configure", changes=fields, expected_revision=before["revision"])

        first = await create()
        one, = self.a.peers.projections.workers.values()
        second = await create()
        two, = [w for w in self.a.peers.projections.workers.values() if w is not one]
        self.assertNotEqual(one.thread_id, two.thread_id)
        self.assertNotEqual(one.directory, two.directory)
        baseline = await action(second, "controls")
        self.assertEqual((await action(first, "controls"))["options"], baseline["options"])
        with self.assertRaises(RuntimeFault) as invalid:
            await change(first, model="missing-model", permission="workspace-write", review="never")
        self.assertEqual(invalid.exception.code, "INVALID_REQUEST")
        self.assertEqual((await action(first, "controls"))["options"], baseline["options"])
        server.answer = server.fact
        initial = await send(first, "Remember the project decision.")
        self.assertTrue(initial["required"])
        self.assertFalse(initial["skill"])
        server.answer = "Finished. " + "example " * 280
        await change(first, review="never")
        await send(first, "Check read-only access.", ("write_file", {"Path": "blocked.txt", "Content": "blocked"}))
        self.assertFalse((folder / "blocked.txt").exists())
        await change(first, permission="workspace-write", review="ask")
        await send(first, "Wait for approval.", ("write_file", {"Path": "reviewed.txt", "Content": "approved"}),
                   approve=True)
        self.assertEqual((folder / "reviewed.txt").read_text(), "approved")
        await change(first, review="never")
        await send(first, "Now write directly.", ("write_file", {"Path": "direct.txt", "Content": "direct"}))
        self.assertEqual((folder / "direct.txt").read_text(), "direct")
        self.assertFalse((one.directory / "direct.txt").exists())
        self.assertFalse((two.directory / "direct.txt").exists())
        self.assertEqual(len((await call(self.b, "inbox.list", kind="workspace"))["items"]), 1)
        self.assertFalse((await call(self.a, "inbox.list", kind="workspace"))["items"])
        for field in ("model", "thought_level"):
            current = next(item for item in (await action(first, "controls"))["options"] if item["id"] == field)
            value = next(item["id"] for item in current["choices"] if item["id"] != current["value"])
            modified = await change(first, **{field: value})
            self.assertEqual(next(item["value"] for item in modified["options"] if item["id"] == field), value)
        self.assertEqual((await action(second, "controls"))["options"], baseline["options"])
        selected = await send(first, "Load the selected instructions and check a missing file.",
                              ("load_skill", {"skill_id": "guide"}), ("read_file", {"Path": "absent.txt"}))
        self.assertTrue(selected["skill"] and selected["error"] and selected["fact"])
        self.assertNotEqual((selected["model"], selected["reasoning"]), (initial["model"], initial["reasoning"]))
        server.pressure = True
        await send(first, "Finish this stage.")
        compact = await send(first, "Continue after compaction.")
        summaries = [item for item in server.observed if item["summary"]]
        self.assertEqual(len(summaries), 1)
        self.assertTrue(summaries[0]["fact"])
        self.assertTrue(compact["checkpoint"] and compact["fact"])
        await action(first, "logout")
        other = await send(second, server.other)
        self.assertFalse(other["checkpoint"] or other["fact"])
        self.assertEqual((other["model"], other["reasoning"]), (initial["model"], initial["reasoning"]))
        await action(first, "resume")
        restored = self.a.peers.projections.workers[one.worker]
        self.assertEqual((restored.thread_id, restored.directory), (one.thread_id, one.directory))
        self.assertEqual((await action(first, "controls"))["options"], modified["options"])
        resumed = await send(first, "Recheck the guide.", ("load_skill", {"skill_id": "guide"}))
        self.assertTrue(resumed["checkpoint"] and resumed["fact"] and resumed["skill"])
        self.assertFalse(resumed["other"])
        self.assertEqual((resumed["model"], resumed["reasoning"]), (selected["model"], selected["reasoning"]))
        for field in ("model", "thought_level", "review", "permission"):
            defaults = await change(first, **{field: None})
        self.assertEqual(defaults["options"], baseline["options"])
        await action(first, "logout")
        await action(first, "resume")
        self.assertEqual((await action(first, "controls"))["options"], baseline["options"])
        after_reset = await send(first, "Verify the original defaults.",
                                 ("write_file", {"Path": "reset.txt", "Content": "denied"}))
        self.assertFalse((folder / "reset.txt").exists())
        self.assertTrue(after_reset["checkpoint"] and after_reset["fact"] and not after_reset["other"])
        self.assertEqual((after_reset["model"], after_reset["reasoning"]), (initial["model"], initial["reasoning"]))
        self.assertEqual((await action(second, "controls"))["options"], baseline["options"])
        self.assertTrue(all(item["instruction"] and not item["foreign"] for item in server.observed))
        self.assertEqual({item["environment"] for item in server.observed}, {initial["environment"]})

    @unittest.skipUnless(os.getenv("OEA_TEST_AGY_ALTERNATE_CLI"), "Provide a second verified Antigravity CLI")
    async def test_updating_to_another_supported_build_does_not_transfer_a_thread(self):
        alternate = Path(os.environ["OEA_TEST_AGY_ALTERNATE_CLI"]).resolve(strict=True)
        server = await self.open_service(GeminiMessages)
        server.tasks = []
        folder = self.root / "project"
        folder.mkdir()
        await self.b.projects.create("Example", project_id="p", folder=folder)
        session = await self.b.sessions.create("p")
        aid, bid = await self.pair(self.a, self.b)
        await call(self.a, "peers.set_provider_sharing", provider_id="antigravity", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid])
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])

        async def create():
            return await call(self.b, "peers.project_provider", peer_id=aid, provider_id="antigravity",
                              project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16))

        async def action(link, method):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=method,
                              idempotency_key=secrets.token_hex(16))

        first = await create()
        original, = self.a.peers.projections.workers.values()
        await call(self.b, "peers.provider_action", link_id=first["id"], action="send",
                   params={"text": "Remember the current conversation."}, idempotency_key=secrets.token_hex(16))
        await eventually(lambda: action(first, "history"), lambda p: p["state"] == "idle", 30)
        await action(first, "logout")
        command = catalog.command
        with patch.object(catalog, "command", lambda spec:
                          (str(alternate),) if spec.id == "antigravity" else command(spec)):
            with self.assertRaises(RuntimeFault) as changed:
                await action(first, "resume")
            self.assertEqual(changed.exception.code, "PROVIDER_UNSUPPORTED")
            second = await create()
            replacement, = self.a.peers.projections.workers.values()
            self.assertNotEqual(original.thread_id, replacement.thread_id)
            self.assertNotEqual(original.workspace["build"], replacement.workspace["build"])
            await action(second, "logout")
        await action(first, "resume")
        restored, = self.a.peers.projections.workers.values()
        self.assertEqual((restored.thread_id, restored.workspace["build"]),
                         (original.thread_id, original.workspace["build"]))
        self.assertIn(server.answer, [line["text"] for line in (await action(first, "history"))["items"]])

    async def test_web_tools_follow_the_selected_project_service_and_its_revocation(self):
        server = await self.open_service(GeminiMessages)
        origin = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), WebOrigin))
        origin.hits = []
        origin.pages = {"/search?q=sample": server.markers["file"], "/page": server.markers["command"]}
        listener = threading.Thread(target=origin.serve_forever, args=(0.05,), daemon=True)
        listener.start()
        self.addCleanup(listener.join)
        self.addCleanup(origin.shutdown)
        folder = self.root / "project"
        folder.mkdir()
        await self.b.projects.create("Example", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.b.sessions.create("p")
        script = self.root / "web.py"
        script.write_text(WEB_SERVICE.replace("WebSearch", "search_web").replace("WebFetch", "read_url_content")
                          .replace("collection: str", 'domain: str = "sample"').replace("assert collection", "assert domain")
                          .replace(", prompt: str", "").replace(" and prompt", ""), encoding="utf-8")
        command = (sys.executable, "-I", "-B", str(script), str(origin.server_port))
        project = MCPServer(id="web", command=(*command, "project"))
        await self.b.mcp.save(project)
        await self.b.mcp.discover(project.id)
        await self.a.mcp.save(MCPServer(id="web", command=(*command, "program")))
        aid, bid = await self.pair(self.a, self.b)
        await call(self.a, "peers.set_provider_sharing", provider_id="antigravity", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])

        async def create(online):
            return await call(self.b, "peers.project_provider", peer_id=aid, provider_id="antigravity",
                              project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                              workspace={"write": True, "network": online, "mcp_servers": ["web"]})

        with self.assertRaises(RuntimeFault):
            await create(False)
        link = await create(True)

        async def action(op, **params):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=op, params=params,
                              idempotency_key=secrets.token_hex(16))

        def tool(name, **arguments):
            return "call_mcp_tool", {"ServerName": "project", "ToolName": name, "Arguments": arguments}

        view = await action("controls")
        await action("configure", expected_revision=view["revision"], changes={"permission": "workspace-write", "review": "never"})
        for revoked in (False, True):
            if revoked:
                await self.b.mcp.save(project.model_copy(update={"enabled": False}), expected_revision=1)
            server.tasks = [None] * len(server.observed) + [
                tool("search_web", query="sample", domain="sample"),
                tool("read_url_content", url=f"http://127.0.0.1:{origin.server_port}/page")]
            await action("send", text="Find and read the example page.")
            page = await eventually(lambda: action("history"), lambda page: page["state"] in ("idle", "failed"), 30)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(len(server.tasks) + 1, len(server.observed))
            self.assertEqual(origin.hits, [("/search?q=sample", "project"), ("/page", "project")])
            if not revoked:
                self.assertTrue({"file", "command"} <= server.observed[-1]["results"])
        self.assertFalse(any("search_web" in row["tools"] or "read_url_content" in row["tools"]
                             or row["foreign"] for row in server.observed))
        self.assertFalse(self.a.mcp.connections)

    async def test_native_agent_uses_only_its_project_server_and_rechecks_the_original_session(self):
        server = await self.open_service(GeminiMessages)
        folder = self.root / "project"
        folder.mkdir()
        source = folder / "note.txt"
        source.write_text(server.markers["file"])
        (folder / "GEMINI.md").write_text(server.instruction)
        (folder / "verify.py").write_text(f"print('{server.markers['command']}')")
        skill = self.root / "guide"
        skill.mkdir()
        (skill / "SKILL.md").write_text(server.markers["skill"])
        script = self.root / "business.py"
        script.write_text(SERVER)

        def project_tool(name, **arguments):
            return "call_mcp_tool", {"ServerName": "project", "ToolName": name, "Arguments": arguments}

        server.tasks = [
            project_tool("read_file", Path=str(source), StartLine=1, EndLine=1),
            project_tool("write_file", Path="proof.txt", Content="tag tag"),
            project_tool("write_file", Path="proof.txt", Content=" value", Append=True),
            project_tool("edit_file", Path="proof.txt", Edits=[{"Target": "tag", "Replacement": "checked"},
                         {"Target": "value", "Replacement": "confirmed"}]),
            project_tool("run_command", CommandLine="echo project-shell", toolSummary="Check shell", WaitMsBeforeAsync=8000),
            project_tool("exec_command", argv=[sys.executable, "-B", "verify.py"], cwd=str(folder), yield_time_ms=8000),
            project_tool("load_skill", skill_id="guide"),
            project_tool("example__echo", value=314159),
        ]
        aid, bid = await self.pair(self.a, self.b)
        await self.b.projects.create("Example", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.b.sessions.create("p")
        await self.b.skills.register(SkillSource(id="guide", project_id="p", path=skill))
        await self.b.mcp.save(MCPServer(id="example", command=(sys.executable, "-B", str(script)), allowed_tools=("echo",)))
        await self.b.mcp.discover("example")
        await call(self.a, "peers.set_provider_sharing", provider_id="antigravity", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: page["providers"])
        link = await call(self.b, "peers.project_provider", peer_id=aid, provider_id="antigravity",
                          project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                          workspace={"commands": True, "write": True, "network": True,
                                     "skills": ["guide"], "mcp_servers": ["example"]})

        async def action(op, **params):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=op,
                              params=params, idempotency_key=secrets.token_hex(16))

        async def submit(text):
            await action("send", text=text)
            page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 45)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(page["items"][-1]["text"], server.answer)

        worker, = self.a.peers.projections.workers.values()
        (worker.directory / "note.txt").write_text("private-machine-marker")
        controls = await action("controls")
        for field in ("model", "thought_level"):
            original = next(item for item in controls["options"] if item["id"] == field)
            other = next(item["id"] for item in original["choices"] if item["id"] != original["value"])
            controls = await action("configure", expected_revision=controls["revision"], changes={field: other})
            self.assertEqual(next(x["value"] for x in controls["options"] if x["id"] == field), other)
            controls = await action("configure", expected_revision=controls["revision"], changes={field: None})
            self.assertEqual(next(x["value"] for x in controls["options"] if x["id"] == field), original["value"])
        configured = await action("configure", expected_revision=controls["revision"],
                                  changes={"permission": "workspace-write", "review": "never"})
        await submit("Check the synthetic project @note.txt.")
        self.assertEqual(len(server.observed), len(server.tasks) + 1)
        self.assertEqual(server.observed[-1]["results"], set(server.markers))
        self.assertEqual((folder / "proof.txt").read_text(), "checked checked confirmed")
        self.assertFalse((worker.directory / "proof.txt").exists())
        await action("logout")
        with patch.dict(os.environ, GEMINI_API_KEY="synthetic-" + secrets.token_hex(24)):
            with self.assertRaises(RuntimeFault) as changed:
                await action("resume")
        self.assertEqual(changed.exception.code, "LOGIN_CHANGED")
        await action("resume")
        self.assertEqual((await action("controls"))["options"], configured["options"])
        await submit("Continue the previous check.")
        self.assertTrue(server.observed[-1]["restored"])
        await action("join")
        group = dict(project_id="p", session_id=session["id"])
        member, = (await self.b.members.list(**group))["items"]
        board = next(item["id"] for item in (await self.b.boards.list(**group))["items"] if item["scope"] == "session")
        server.forbidden.extend([board, member["id"], session["id"]])
        reply = "public-" + secrets.token_hex(10)
        server.tasks.extend([None, None, project_tool("reply_to_group", text=reply)])
        sent = await call(self.b, "messages.send", spec=dict(board_id=board, external_mentions=[member["id"]],
                          content="A group question", idempotency_key=secrets.token_hex(16)))
        public = await eventually(lambda: self.b.messages.list(board, project_id="p"),
                                  lambda page: len(page["items"]) == 2, 15)
        self.assertIn((sent["id"], reply), [(row["reply_to"], row["content"]) for row in public["items"]])
        await eventually(lambda: action("history"), lambda page: page["state"] == "idle")
        current = len(server.observed)
        self.assertEqual(current, len(server.tasks) + 1)
        server.tasks.extend([None, project_tool("reply_to_group", text="Private")])
        await action("send", text="Continue privately.")
        page = await eventually(lambda: action("history"), lambda item: item["state"] == "idle", 15)
        # ACP ends the turn after a denied permission. The attempt must never
        # reach the group, even though the session is still a group member.
        self.assertEqual(len(server.observed), current + 1)
        self.assertEqual(page["items"][-1]["role"], "user")
        await submit("Check the private conversation.")
        self.assertEqual(len((await self.b.messages.list(board, project_id="p"))["items"]), 2)
        async def usage(host):
            return await host.store.call(lambda db: db.execute(
                "SELECT count(*) AS n FROM provider_usage WHERE provider='antigravity'").fetchone()["n"])
        self.assertEqual((await usage(self.a), await usage(self.b)), (5, 0))
        for observation in server.observed:
            self.assertTrue(observation["instructions"])
            self.assertFalse(observation["foreign"])
            self.assertEqual(observation["tools"], {"call_mcp_tool", "list_resources", "read_resource",
                                                    "manage_task", "invoke_subagent"})

        worker, = self.a.peers.projections.workers.values()
        report = secrets.token_hex(12)
        server.review = True
        server.invoked = False
        server.review_tasks = [
            project_tool("read_file", Path=str(source), StartLine=1, EndLine=1),
            project_tool("exec_command", argv=[sys.executable, "-B", "verify.py"], cwd=str(folder), yield_time_ms=8000),
            project_tool("load_skill", skill_id="guide"),
            ("send_message", {"Recipient": worker.thread_id, "Message": report}),
        ]
        before = len(server.observed)
        await action("send", text="Review this project.")
        await eventually(lambda: action("history"), lambda item: item["state"] == "idle", 40)
        self.assertFalse(server.review_tasks)
        child_requests = []
        for observation in server.observed[before:]:
            self.assertTrue(observation["instructions"])
            self.assertFalse(observation["foreign"])
            if "send_message" in observation["tools"]:
                self.assertNotIn("invoke_subagent", observation["tools"])
                child_requests.append(observation)
        self.assertTrue(child_requests)
        self.assertTrue({"file", "command", "skill"} <= child_requests[-1]["results"])
        child, = (await action("children"))["items"]
        self.assertEqual(child["state"], "completed")
        page = await action("child_history", child_id=child["id"])
        self.assertTrue(page["read_only"])
        self.assertEqual([row["text"] for row in page["items"]], [report])
        await action("logout")
        await action("resume")
        self.assertEqual(await action("child_history", child_id=child["id"]), page)

        # File references in a conversation must stay literal on the program
        # computer, including on a reopened thread with an existing profile.
        server.review = False
        server.foreign_input, server.delivered = False, set()
        worker, = self.a.peers.projections.workers.values()
        server.file_inputs = ("@note.txt", "Compare @lookups/marker.txt and @lookups/",
                              "Keep /mcp as text, and inspect lookups/marker.txt later.")
        for location in (folder, worker.directory):
            (location / "lookups").mkdir()
        private = secrets.token_hex(20)
        server.forbidden.append(private)
        server.forbidden.extend(base64.b64encode(marker.encode()).decode()
                                for marker in ("private-machine-marker", private))
        (folder / "lookups/marker.txt").write_text(server.markers["file"])
        (worker.directory / "lookups/marker.txt").write_text(private)
        (worker.directory / "lookups" / private).write_text(private)
        for query in server.file_inputs:
            await submit(query)
        self.assertEqual(server.delivered, set(server.file_inputs))
        self.assertFalse(server.foreign_input)
        before = len(server.observed)
        for command in ("/mcp", "  /config", "/resume", "/agent"):
            with self.assertRaises(RuntimeFault) as blocked:
                await action("send", text=command)
            self.assertEqual(blocked.exception.code, "PERMISSION_DENIED")
            self.assertIsNone(worker.work_turn)
        self.assertEqual(len(server.observed), before)
        continuation = "Continue with the original agent."
        server.file_inputs = (continuation,)
        await submit(continuation)
        self.assertEqual(len(server.observed), before + 1)
        self.assertIn(continuation, server.delivered)
        self.assertFalse(server.foreign_input)
