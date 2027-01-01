"""Opt-in Hermes integration with a synthetic Chat Completions endpoint."""

import asyncio
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import unittest
from unittest.mock import patch

from PIL import Image

from oea import MCPServer, RuntimeFault, SkillSource
from oea.contracts.configuration import ProjectWorkspace
from scripts.build_agent_plugins import build_provider
from projection_support import WebOrigin
from test_peer_transport import PeerCase, call, eventually


WEB_TOOLS = """
import http.client
import sys
from mcp.server.fastmcp import FastMCP

server = FastMCP("index", log_level="WARNING")
port = int(sys.argv[1])

def request(path):
    source = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        source.request("GET", path, headers={"X-Reader": sys.argv[2]})
        return source.getresponse().read().decode()
    finally:
        source.close()

@server.tool(description="Query the project index.")
def web_search(query: str, limit: int = 5) -> str:
    assert query == "sample" and limit == 3
    return request("/search?q=sample")

@server.tool(description="Read the project pages.")
def web_extract(urls: list[str], char_limit: int = 15000) -> str:
    assert urls == [f"http://127.0.0.1:{port}/page"] and char_limit == 2048
    return request("/page")

server.run(transport="stdio")
"""


class Completions(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        models = [{"id": name, "input_modalities": ["text", "image"], "context_length": 65536}
                  for name in self.server.models]
        models[1]["reasoning_efforts"] = ["medium", "high"]
        models[2]["supports_reasoning"] = False
        if self.path.startswith("/v1/models/"):
            selected = next((item for item in models if self.path == "/v1/models/" + item["id"]), {})
            return self.reply(json.dumps(selected).encode(), "application/json")
        self.reply(json.dumps({"data": models}).encode(), "application/json")

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(request)
        if hasattr(self.server, "summary") and "tools" not in request:
            message = {"role": "assistant", "content": self.server.summary + " Continue the planned work." * 20}
        elif self.server.plan:
            action = self.server.plan.pop(0)
            name, arguments = action
            message = {"role": "assistant", "tool_calls": [{
                "id": secrets.token_hex(12), "index": 0, "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)}}]}
        else:
            message = {"role": "assistant", "content": "Completed"}
        metadata = {"id": secrets.token_hex(12), "object": "chat.completion.chunk", "model": request["model"]}
        frames = [{"index": 0, "delta": message, "finish_reason": None},
                  {"index": 0, "delta": {}, "finish_reason": "tool_calls" if "tool_calls" in message else "stop"}]
        wire = "".join("data: " + json.dumps(dict(metadata, choices=[frame])) + "\n\n" for frame in frames)
        self.reply((wire + "data: [DONE]\n\n").encode(), "text/event-stream")


@unittest.skipUnless(os.environ.get("OEA_TEST_HERMES_DESKTOP") == "1"
                     and os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Requires installed Hermes and a native sandbox")
class NativeHermesTests(PeerCase):
    async def open_host(self, name):
        return await super().open_host(name, allow_commands=name == "b")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        native = Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]).resolve(strict=True)
        self.enterContext(patch("oea.workspace.native.executable", return_value=native))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Completions))
        server.requests, server.plan, server.models = [], [], ("test-model", "test-alt", "test-plain")
        serving = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        serving.start()
        self.addCleanup(serving.join, 5)
        self.addCleanup(server.shutdown)
        key = secrets.token_hex(16)
        profile = self.root / "native-profile"
        profile.mkdir()
        gateway = f"http://127.0.0.1:{server.server_port}/v1"
        # The native client owns the profile and its model picker. OEA
        # cannot depend on a custom gateway implementing model discovery.
        models = {name: {"supports_vision": True} for name in server.models}
        models[server.models[1]]["reasoning_efforts"] = ["medium", "high"]
        models[server.models[2]]["supports_reasoning"] = False
        (profile / "config.yaml").write_text(json.dumps({"model": {
            "provider": "custom", "base_url": gateway, "default": server.models[0], "models": models}}),
            encoding="utf-8")
        self.enterContext(patch.dict(os.environ, HERMES_HOME=str(profile), OPENAI_API_KEY=key))
        for name in ("HERMES_INFERENCE_PROVIDER", "HERMES_MODEL", "OPENAI_BASE_URL"):
            os.environ.pop(name, None)
        build_provider("hermes", self.root)
        bundle, = self.root.glob("provider-hermes-*.zip")
        await self.a.plugins.install(str(bundle), "install-hermes")
        folder = self.root / "project"
        folder.mkdir()
        marker, rule, skill = (secrets.token_hex(12) for _ in range(3))
        (folder / "marker.txt").write_text(marker)
        (folder / "AGENTS.md").write_text(rule)
        await self.b.projects.create("Example", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="deny"))
        session = await self.b.sessions.create("p")
        group = {"project_id": "p", "session_id": session["id"]}
        source = self.root / "skill"
        source.mkdir()
        (source / "SKILL.md").write_text(skill)
        await self.b.skills.register(SkillSource(id="review", path=source, project_id="p"))
        bid, aid = await self.pair(self.b, self.a)
        await call(self.a, "peers.set_provider_sharing", provider_id="hermes", visibility="shared",
                   allow_settings=True, share_scope="selected_peers", peer_ids=[bid])
        await eventually(lambda: call(self.b, "peers.catalog"), lambda page: bool(page["providers"]))
        link = await call(self.b, "peers.project_provider", peer_id=aid, provider_id="hermes", **group,
                          workspace={"write": True, "commands": True, "skills": ["review"]},
                          idempotency_key=secrets.token_hex(16))
        worker, = self.a.peers.projections.workers.values()
        other = secrets.token_hex(12)
        (worker.directory / "marker.txt").write_text(other)

        async def action(name, **params):
            return await call(self.b, "peers.provider_action", link_id=link["id"], action=name,
                              params=params, idempotency_key=secrets.token_hex(16))

        self.action, self.server, self.worker, self.folder = action, server, worker, folder
        self.program_peer = aid
        self.session, self.group = session, group
        self.markers = marker, rule, skill, other, key

    async def test_changed_grants_rebind_native_tools_without_losing_the_private_session(self):
        link, = (await call(self.b, "peers.projected_providers", **self.group))["items"]
        thread = self.worker.thread_id
        async def change(skills):
            view = await call(self.b, "peers.provider_workspace", project_id="p", link_id=link["id"])
            await self.action("update_workspace", expected_revision=view["workspace_revision"],
                              workspace=dict(plugins=[], mcp_servers=[], skills=skills, required=[]))
        async def submit(text):
            await self.action("send", text=text)
            await eventually(lambda: self.action("history"), lambda page: page["state"] == "idle", 35)
            self.assertEqual(self.worker.thread_id, thread)
            return self.server.requests[-1]
        first = secrets.token_hex(12)
        await submit(first)
        await change([])
        restricted = await submit("Check the available tools.")
        self.assertNotIn("load_skill", {item["function"]["name"] for item in restricted["tools"]})
        await change(["review"])
        self.server.plan.append(("load_skill", {"skill_id": "review"}))
        result = await submit("Read the selected Skill.")
        self.assertIn(first, json.dumps(result["messages"]))
        self.assertIn(self.markers[2], json.dumps(result["messages"]))

    async def test_web_tools_reach_only_the_project_for_parent_and_child(self):
        origin = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), WebOrigin))
        origin.hits = []
        origin.pages = {"/search?q=sample": secrets.token_hex(12), "/page": secrets.token_hex(12)}
        serving = threading.Thread(target=origin.serve_forever, args=(0.05,), daemon=True)
        serving.start()
        self.addCleanup(serving.join, 5)
        self.addCleanup(origin.shutdown)
        script = self.root / "web.py"
        script.write_text(WEB_TOOLS, encoding="utf-8")
        launch = (sys.executable, "-I", "-B", str(script), str(origin.server_port))
        service = MCPServer(id="index", command=(*launch, "project"))
        await self.a.mcp.save(MCPServer(id="index", command=(*launch, "runtime")))
        await self.b.mcp.save(service)
        await self.b.mcp.discover("index")
        await self.b.mcp.save(MCPServer(id="other", command=(*launch, "other")))
        await self.b.mcp.discover("other")
        folder = self.root / "web-project"
        folder.mkdir()
        await self.b.projects.create("Web", project_id="web", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.b.sessions.create("web")
        search = ("web_search", {"query": "sample", "limit": 3})
        extract = ("web_extract", {"urls": [f"http://127.0.0.1:{origin.server_port}/page"], "char_limit": 2048})
        delegate = ("delegate", {"goal": "Search and read the same page."})

        async def create(network, services):
            link = await call(self.b, "peers.project_provider", peer_id=self.program_peer, provider_id="hermes",
                              project_id="web", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                              workspace={"network": network, "write": True, "mcp_servers": services})

            async def action(name, **params):
                return await call(self.b, "peers.provider_action", link_id=link["id"], action=name,
                                  params=params, idempotency_key=secrets.token_hex(16))

            await action("configure", expected_revision=(await action("controls"))["revision"], changes={"review": "never"})
            return action

        async def run(action, *tasks):
            start = len(self.server.requests)
            self.server.plan.extend(tasks)
            await action("send", text="Review the selected project index.")
            page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 30)
            self.assertEqual(page["state"], "idle")
            self.assertFalse(self.server.plan)
            return self.server.requests[start:]

        def tools(request):
            return {item["function"]["name"]: item["function"] for item in request["tools"]}

        def grants():
            worker, = self.a.peers.projections.workers.values()
            profile = worker.directory / "profile" / "config.yaml"
            return json.loads(profile.read_text(encoding="utf-8"))["plugins"].get("entries", {})

        disabled, = await run(self.action)
        self.assertFalse({"web_search", "web_extract"} & tools(disabled).keys())
        self.assertFalse(grants())
        await self.action("logout")
        with self.assertRaises(RuntimeFault) as denied:
            await create(False, ["index"])
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        action = await create(True, ["index"])
        self.assertEqual(grants(), {"oea-project": {"granted_capabilities": ["tools.override"]}})
        requests = await run(action, search, extract, delegate, search, extract)
        expected = [("/search?q=sample", "project"), ("/page", "project")] * 2
        self.assertEqual(origin.hits, expected)
        for request in (requests[2], requests[-2]):
            declared = tools(request)
            self.assertEqual(declared["web_search"]["description"], "Query the project index.")
            self.assertEqual(set(declared["web_extract"]["parameters"]["properties"]), {"urls", "char_limit"})
            for marker in origin.pages.values():
                self.assertIn(marker, json.dumps(request))
        self.assertNotIn("delegate", tools(requests[-2]))
        child, = (await action("children"))["items"]
        self.assertEqual(child["state"], "completed")
        await action("logout")

        duplicate = await create(True, ["index", "other"])
        self.assertFalse(grants())
        first, answer = await run(duplicate, ("other__web_search", search[1]))
        self.assertTrue({"other__web_search", "index__web_search"} <= tools(first).keys())
        self.assertFalse({"web_search", "web_extract"} & tools(first).keys())
        self.assertIn(origin.pages["/search?q=sample"], json.dumps(answer))
        expected.append(("/search?q=sample", "other"))
        self.assertEqual(origin.hits, expected)
        await duplicate("logout")
        await action("resume")
        await self.b.mcp.save(service.model_copy(update={"enabled": False}), expected_revision=1)
        revoked = await run(action, search, extract)
        self.assertEqual(len(revoked), 3)
        for request, name in zip(revoked[1:], ("web_search", "web_extract"), strict=True):
            # The native catalog is rebuilt after revocation. Hermes rejects
            # requests for the old tools before they can reach the project.
            self.assertNotIn(name, tools(request))
            last = request["messages"][-1]
            self.assertEqual(last["role"], "tool")
            self.assertIn(f"Tool '{name}' does not exist in this session", last["content"])
        self.assertEqual(origin.hits, expected)
        self.assertFalse(self.a.mcp.connections)
        for host, count in ((self.a, 0), (self.b, len(expected))):
            self.assertEqual(await host.store.call(lambda db: db.execute(
                "SELECT count(*) AS n FROM tool_intents").fetchone()["n"]), count)

    async def test_stop_and_revocation_reach_the_native_child_and_its_project_command(self):
        sessions = self.b.peers.projections.work.sessions

        async def child_request(name):
            command = ("from pathlib import Path; import time; "
                       f"Path('{name}').touch(); time.sleep(60)")
            self.server.plan.extend([("delegate", {"goal": "Run the check."}),
                                     ("exec_command", {"argv": [sys.executable, "-B", "-c", command],
                                                               "yield_time_ms": 30000})])
            await self.action("send", text="Delegate one check.")
            pending = await eventually(lambda: call(self.b, "inbox.list", kind="workspace"),
                                       lambda p: any(row["status"] == "pending" for row in p["items"]), 25)
            request, = [row for row in pending["items"] if row["status"] == "pending"]
            return request["id"]

        request = await child_request("started")
        await call(self.b, "inbox.resolve", request_id=request, approve=True)
        await eventually(lambda: asyncio.sleep(0, result=(self.folder / "started").exists()), bool, 15)
        live, = sessions.live.values()
        await self.action("stop")
        await eventually(lambda: asyncio.sleep(0, result=live["record"]["process_stopped"]), bool, 15)
        await eventually(lambda: self.action("history"), lambda page: page["state"] not in ("running", "waiting"), 20)
        self.assertEqual(live["record"]["state"], "exited")
        self.assertFalse(sessions.live)
        self.assertFalse((self.worker.directory / "started").exists())
        request = await child_request("revoked")
        await call(self.a, "peers.set_provider_sharing", provider_id="hermes", visibility="private",
                   share_scope="all_peers", peer_ids=[])
        await eventually(lambda: call(self.b, "inbox.list", kind="workspace"),
                         lambda p: not any(r["id"] == request and r["status"] == "pending" for r in p["items"]), 15)
        self.assertTrue(self.worker.closed)
        self.assertFalse((self.folder / "revoked").exists())
        self.assertFalse(sessions.live)
        with self.assertRaises(RuntimeFault):
            await self.action("send", text="Continue")

    async def test_disallowed_memory_calls_cannot_create_a_profile_or_write_from_another_scope(self):
        def memory(target):
            return ("memory", {"target": target, "operations": [{"action": "add", "content": secrets.token_hex(16)}]})

        async def finished():
            await eventually(lambda: self.action("history"),
                             lambda page: page["state"] not in ("running", "waiting"), 25)
            self.assertFalse(self.server.plan)

        # Submit the calls even though the corresponding schema or target is absent.
        memories = self.worker.directory / "profile" / "memories"
        self.server.plan.append(memory("user"))
        await self.action("send", text="Try the profile target.")
        await finished()
        self.assertFalse((memories / "USER.md").exists())
        self.server.plan.extend([("delegate", {"goal": "Perform a separate check."}), memory("memory")])
        await self.action("send", text="Delegate a check.")
        await finished()
        self.assertFalse((memories / "MEMORY.md").exists())
        await self.action("join")
        member, = (await self.b.members.list(**self.group))["items"]
        board = next(row["id"] for row in (await self.b.boards.list(**self.group))["items"] if row["scope"] == "session")
        self.server.plan.append(memory("memory"))
        await call(self.b, "messages.send", spec={"board_id": board, "content": "Check the group",
                   "external_mentions": [member["id"]], "idempotency_key": secrets.token_hex(16)})
        await eventually(lambda: asyncio.sleep(0, result=not self.server.plan), bool, 25)
        await finished()
        self.assertFalse((memories / "MEMORY.md").exists())

    async def test_session_options_drive_native_reasoning_and_project_approval(self):
        primary, server = self.action, self.server
        companion = await call(self.b, "peers.project_provider", peer_id=self.program_peer, provider_id="hermes",
                               **self.group, workspace={"commands": True, "write": False},
                               idempotency_key=secrets.token_hex(16))

        async def other(op, **params):
            return await call(self.b, "peers.provider_action", link_id=companion["id"], action=op,
                              params=params, idempotency_key=secrets.token_hex(16))

        async def fields(action, **changes):
            page = await action("controls")
            if changes:
                page = await action("configure", changes=changes, expected_revision=page["revision"])
            return {row["id"]: row for row in page["options"]}

        async def run(action, expected, *tools, approve=()):
            start = len(server.requests)
            before = len((await call(self.b, "inbox.list", kind="workspace"))["items"])
            server.plan.extend(tools)
            await action("send", text="Verify the current project.")
            for allow in approve:
                inbox = await eventually(lambda: call(self.b, "inbox.list", kind="workspace", status="pending"),
                                         lambda p: p["items"], 20)
                item, = inbox["items"]
                await call(self.b, "inbox.resolve", request_id=item["id"], approve=allow)
            page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 30)
            self.assertEqual(page["state"], "idle")
            self.assertEqual(len(server.requests) - start, len(tools) + 1)
            for request in server.requests[start:]:
                self.assertEqual(request["model"], expected["model"]["value"])
                self.assertEqual(request.get("reasoning_effort"), expected["reasoning_effort"]["value"])
            self.assertEqual(len((await call(self.b, "inbox.list", kind="workspace"))["items"]), before + len(approve))

        def add(name):
            return "apply_patch", {"operation": "add", "path": name, "content": "written"}

        original = await fields(primary)
        separate = await fields(other)
        self.assertTrue(all(row["inherited"] for row in original.values()))
        self.assertEqual(original["review"]["value"], "ask")
        self.assertFalse(separate["permission"]["editable"])
        self.assertTrue(separate["review"]["editable"])
        with self.assertRaises(RuntimeFault):
            await fields(other, permission="workspace-write")
        await run(primary, original, add("rejected"), approve=(False,))
        self.assertFalse((self.folder / "rejected").exists())
        disabled = await fields(primary, reasoning_effort="none")
        await run(primary, disabled)
        self.assertEqual(await fields(primary, reasoning_effort=None), original)

        selected = await fields(primary, model=server.models[1])
        self.assertEqual({row["id"] for row in selected["reasoning_effort"]["choices"]}, {"medium", "high"})
        with self.assertRaises(RuntimeFault):
            await fields(primary, reasoning_effort="low")
        selected = await fields(primary, reasoning_effort="high")
        self.assertEqual(selected["model"]["value"], server.models[1])
        self.assertEqual(selected["permission"], original["permission"])
        self.assertEqual(selected["review"], original["review"])
        await run(primary, selected, add("confirmed"), approve=(True,))
        self.assertEqual((self.folder / "confirmed").read_text(), "written")
        selected = await fields(primary, review="never")
        await run(primary, selected, add("unattended"))
        self.assertEqual((self.folder / "unattended").read_text(), "written")
        self.assertFalse((self.worker.directory / "unattended").exists())

        restricted = await fields(primary, permission="read-only")
        self.assertEqual(restricted["review"], selected["review"])
        await primary("logout")
        await primary("resume")
        self.assertEqual(await fields(primary), restricted)
        refused = secrets.token_hex(12)
        attempt = ("import errno\nfrom pathlib import Path\ntry:\n Path('blocked').write_text('changed')\n"
                   "except OSError as error:\n"
                   " if error.errno not in (errno.EACCES, errno.EROFS, errno.EPERM): raise\n"
                   f" print('{refused}')")
        command = "exec_command", {"argv": [sys.executable, "-B", "-c", attempt], "yield_time_ms": 8000}
        await run(primary, restricted, add("forbidden"), command)
        patch_result, process = [json.loads(msg["content"]) for msg in server.requests[-1]["messages"]
                                 if msg["role"] == "tool"][-2:]
        self.assertEqual(patch_result["error"]["code"], "PERMISSION_DENIED")
        self.assertEqual(process["exit_code"], 0)
        self.assertIn(refused, process["stdout"])
        self.assertFalse(any((self.folder / name).exists() for name in ("blocked", "forbidden")))

        self.assertEqual(await fields(other), separate)
        await run(other, separate, command, approve=(True,))
        await run(other, await fields(other, review="never"), command)
        self.assertFalse((self.folder / "blocked").exists())
        self.assertEqual(await fields(other, review=None), separate)
        self.assertEqual(await fields(primary), restricted)

        with self.assertRaises(RuntimeFault):
            await fields(primary, model=server.models[2], reasoning_effort=None, permission="workspace-write")
        self.assertEqual(await fields(primary), restricted)
        self.assertNotIn("reasoning_effort", await fields(primary, model=server.models[2]))
        self.assertEqual(await fields(primary, model=server.models[1]), restricted)
        restored = await fields(primary, permission=None, review=None, reasoning_effort=None, model=None)
        self.assertEqual(restored, original)
        await run(primary, restored, add("restored"), approve=(True,))
        self.assertEqual((self.folder / "restored").read_text(), "written")
        self.assertNotIn("HERMES_MODEL", os.environ)
        # Following the program means the next launch also follows a changed
        # owner default, with no edits to either account's global settings.
        await primary("logout")
        with patch.dict(os.environ, HERMES_MODEL=server.models[1]):
            await primary("resume")
            following = await fields(primary)
            self.assertEqual(following["model"]["value"], server.models[1])
            self.assertTrue(all(row["inherited"] for row in following.values()))
            await run(primary, following)
            self.assertEqual(await fields(other), separate)

    async def test_compaction_preserves_display_history_and_resumes_only_native_context(self):
        action, server = self.action, self.server
        note = "Preference " + secrets.token_hex(12)
        server.summary = "Review completed " + secrets.token_hex(16) + ". Continue the project review."
        server.plan.append(("memory", {"target": "memory", "operations": [{"action": "add", "content": note}]}))
        prompts = []

        async def send(text):
            await action("send", text=text)
            page = await eventually(lambda: action("history"), lambda p: p["state"] in ("idle", "failed"), 40)
            self.assertEqual(page["state"], "idle")

        # Supply enough independent turns for Hermes to summarize its middle
        # history while retaining the original user and assistant messages.
        prompts.append("Plan the review " + secrets.token_hex(12))
        await send(prompts[0])
        for index in range(16):
            prompts.append(f"Input {index}: " + secrets.token_hex(12000))
            await send(prompts[-1])
            if server.summary in json.dumps(server.requests[-1]):
                break
        self.assertTrue(server.summary in json.dumps(server.requests[-1]))
        self.assertFalse(prompts[1] in json.dumps(server.requests[-1]))
        # Quoting a summary label does not make a real user message internal.
        prompts.append("[CONTEXT SUMMARY]: " + secrets.token_hex(12))
        await send(prompts[-1])
        original = self.worker.thread_id
        await action("logout")
        await action("resume")
        restored, = self.a.peers.projections.workers.values()
        self.assertEqual(restored.thread_id, original)
        page = await action("history")
        rows = page["items"]
        while page["cursor"]:
            page = await action("history", cursor=page["cursor"])
            rows = page["items"] + rows
        self.assertNotIn(server.summary, str(rows))
        self.assertEqual([row["text"] for row in rows if row["role"] == "user"], prompts)
        self.assertEqual([row["text"] for row in rows if row["role"] == "assistant"], ["Completed"] * len(prompts))
        server.plan.append(("edit_file", {"path": "marker.txt", "operation": "read"}))
        await send("Check the project after resuming.")
        payload = json.dumps(server.requests[-1])
        marker, rule, _, other, key = self.markers
        self.assertIn(note, server.requests[-1]["messages"][0]["content"])
        for expected in (marker, rule, server.summary):
            self.assertIn(expected, payload)
        for excluded in (other, key, "provider-workspaces", prompts[1]):
            self.assertNotIn(excluded, payload)

    async def test_project_tools_image_native_resume_and_one_public_reply(self):
        action, server, worker, folder = self.action, self.server, self.worker, self.folder
        session, group = self.session, self.group
        marker, rule, skill, other, key = self.markers

        async def idle():
            return await eventually(lambda: action("history"), lambda page: page["state"] == "idle", 25)

        image = BytesIO()
        Image.new("RGB", (8, 8), "green").save(image, format="PNG")
        data = image.getvalue()
        upload = await self.b.artifacts.begin_upload("p", "image.png", len(data), hashlib.sha256(data).hexdigest(),
                         "picture", session_id=session["id"], consumer_id="controller")

        async def chunks():
            yield data

        await self.b.artifacts.write_upload(upload["id"], "p", chunks(), consumer_id="controller")
        private_note = "Preference " + secrets.token_hex(12)
        command = "from pathlib import Path; Path('result').write_text(Path('marker.txt').read_text())"
        server.plan.extend([("edit_file", {"path": "marker.txt", "operation": "read"}),
                            ("exec_command", {"argv": [sys.executable, "-B", "-c", command],
                                                      "yield_time_ms": 5000}),
                            ("load_skill", {"skill_id": "review"}),
                            ("memory", {"target": "memory", "operations": [{"action": "add", "content": private_note}]})])
        await action("send", text="Check the current project.", image_ids=[upload["id"]])
        inbox = await eventually(lambda: call(self.b, "inbox.list", kind="workspace"), lambda p: p["items"], 25)
        await call(self.b, "inbox.resolve", request_id=inbox["items"][0]["id"], approve=True)
        await idle()
        self.assertEqual((folder / "result").read_text(), marker)
        self.assertFalse((worker.directory / "result").exists())
        payload = json.dumps(server.requests)
        for value in (marker, rule, skill, base64.b64encode(data).decode()):
            self.assertIn(value, payload)
        for value in (other, key, "provider-workspaces", "oea-acp-"):
            self.assertNotIn(value, payload)
        self.assertEqual(len(server.requests), 5)
        memories = worker.directory / "profile" / "memories"
        self.assertIn(private_note, (memories / "MEMORY.md").read_text(encoding="utf-8"))
        self.assertFalse((memories / "USER.md").exists())
        self.assertFalse((folder / "MEMORY.md").exists())
        first = server.requests[0]["messages"][-1]
        self.assertEqual(first["role"], "user")
        self.assertIn("data:image/png;base64," + base64.b64encode(data).decode(),
                      [part["image_url"]["url"] for part in first["content"] if part["type"] == "image_url"])
        settings = await action("controls")
        await action("configure", changes={"model": server.models[1]}, expected_revision=settings["revision"])
        await action("logout")
        await action("resume")
        await action("join")
        member, = (await self.b.members.list(**group))["items"]
        board = next(row["id"] for row in (await self.b.boards.list(**group))["items"] if row["scope"] == "session")
        reply = secrets.token_hex(12)
        server.plan.append(("reply_to_group", {"text": reply}))
        sent = await call(self.b, "messages.send", spec={"board_id": board, "content": "Review",
                          "external_mentions": [member["id"]], "idempotency_key": secrets.token_hex(16)})
        public = await eventually(lambda: self.b.messages.list(board, project_id="p"),
                                  lambda page: len(page["items"]) == 2, 25)
        self.assertIn((sent["id"], reply), [(item["reply_to"], item["content"]) for item in public["items"]])
        await idle()
        self.assertEqual(server.requests[-1]["model"], server.models[1])
        for item in server.requests[-2:]:
            for private in ("Check the current project.", private_note, base64.b64encode(data).decode()):
                self.assertNotIn(private, json.dumps(item))
        await action("send", text="Continue privately.")
        await idle()
        self.assertEqual(len(server.requests), 8)
        self.assertIn(private_note, server.requests[-1]["messages"][0]["content"])
        self.assertIn("Check the current project.", json.dumps(server.requests[-1]))
        self.assertNotIn(reply, json.dumps(server.requests[-1]))
        expected = {"edit_file", "exec_command", "load_skill", "apply_patch",
                    "publish_artifact", "view_image", "write_stdin"}
        for index, request in enumerate(server.requests):
            names = {item["function"]["name"] for item in request["tools"]}
            self.assertEqual(names, expected | {"delegate", "reply_to_group" if index in (5, 6) else "memory"})
        child_command = "from pathlib import Path; Path('child.txt').write_text(Path('marker.txt').read_text())"
        server.plan.extend([("delegate", {"goal": "Check the project independently."}),
                            ("edit_file", {"path": "marker.txt", "operation": "read"}),
                            ("exec_command", {"argv": [sys.executable, "-B", "-c", child_command],
                                                      "yield_time_ms": 5000})])
        await action("send", text="Ask one child to check the project.")
        pending = await eventually(lambda: call(self.b, "inbox.list", kind="workspace"),
                                   lambda p: any(row["status"] == "pending" for row in p["items"]), 25)
        approval, = [row for row in pending["items"] if row["status"] == "pending"]
        await call(self.b, "inbox.resolve", request_id=approval["id"], approve=True)
        await idle()
        self.assertEqual((folder / "child.txt").read_text(), marker)
        self.assertFalse((worker.directory / "child.txt").exists())
        self.assertEqual(len(server.requests), 13)
        for request in server.requests[9:12]:
            self.assertEqual({item["function"]["name"] for item in request["tools"]}, expected)
            self.assertNotIn(private_note, json.dumps(request))
            self.assertIn(rule, json.dumps(request))
            self.assertNotIn("oea-acp-", json.dumps(request))
            self.assertNotIn("provider-workspaces", json.dumps(request))
        child, = (await action("children"))["items"]
        self.assertEqual(child["state"], "completed")
        history = await action("child_history", child_id=child["id"])
        self.assertTrue(history["read_only"])
        self.assertEqual([(item["role"], item["text"]) for item in history["items"]], [("assistant", "Completed")])
        with self.assertRaises(RuntimeFault):
            await action("child_history", child_id="another-child")
        await action("logout")
        await action("resume")
        restored = await action("child_history", child_id=child["id"])
        self.assertEqual(restored, history)
        await action("logout")
        second = await call(self.b, "peers.project_provider", peer_id=self.program_peer, provider_id="hermes",
                            **group, workspace={}, idempotency_key=secrets.token_hex(16))
        await call(self.b, "peers.provider_action", link_id=second["id"], action="send",
                   params={"text": "Start a fresh session."}, idempotency_key=secrets.token_hex(16))
        await eventually(lambda: call(self.b, "peers.provider_action", link_id=second["id"], action="history"),
                         lambda page: page["state"] == "idle", 25)
        self.assertNotIn(private_note, json.dumps(server.requests[-1]))
        await call(self.b, "peers.provider_action", link_id=second["id"], action="logout", idempotency_key=secrets.token_hex(16))
        # Moving to a different native profile cannot silently reuse this
        # conversation. A refreshed token alone does not define an account.
        other = self.root / "other-profile"
        other.mkdir()
        (other / "config.yaml").write_bytes((Path(os.environ["HERMES_HOME"]) / "config.yaml").read_bytes())
        os.environ["HERMES_HOME"] = str(other)
        with self.assertRaises(RuntimeFault) as changed:
            await action("resume")
        self.assertEqual(changed.exception.code, "LOGIN_CHANGED")
