"""Opt-in Codex App Server, two direct peers, a loopback model and a native sandbox."""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from oea import MCPServer, SkillSource
from oea.contracts.configuration import ProjectWorkspace
from oea.contracts.errors import RuntimeFault
from oea.plugins.providers import catalog
from oea.plugins.providers.transport import Connection
from projection_support import WEB_SERVICE, WebOrigin
from test_optional_agent_plugins import load_entry
from test_peer_transport import PeerCase, call, eventually


CATALOG = """
from pathlib import Path
from mcp import types
from mcp.server.fastmcp import FastMCP

api = FastMCP("inventory", log_level="WARNING")

@api.tool(description="Read the cobalt quantity.")
def lookup(item: str) -> types.CallToolResult:
    with Path(__file__).with_name("calls").open("a", encoding="utf-8") as output:
        print(item, file=output)
    content = [types.TextContent(type="text", text="Inventory result " + item)]
    return types.CallToolResult(content=content, isError=item == "absent",
                                structuredContent={"quantity": 23} if item == "count" else None)

def extra(value: str):
    return value

for i in range(60):
    api.add_tool(extra, name=f"extra_{i}", description="Unrelated operation " * 480 + str(i))

api.run(transport="stdio")
"""


class Responses(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_data(self, data, content_type="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.server.catalog_reads.append(self.path)
        self.send_data(b"{}", status=404)

    def do_POST(self):
        if self.path != "/v1/responses" or self.headers.get("Authorization") != "Bearer " + self.server.key:
            return self.send_data(b"{}", status=403)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("content-encoding") == "zstd":
            import zstandard
            body = zstandard.ZstdDecompressor().decompress(body, max_output_size=16 * 1024 * 1024)
        request = json.loads(body)
        observed = json.dumps(request, ensure_ascii=False)
        portable = observed.replace("\\\\", "/").casefold()
        tools = {t.get("name") for t in request.get("tools", [])}
        step = len(self.server.requests)
        summary = getattr(self.server, "summary", None)
        child = getattr(self.server, "child_prompt", None)
        delegated = bool(child and child in observed and "Start the independent task." not in observed)
        self.server.requests.append({
            "model": request.get("model"), "effort": request.get("reasoning", {}).get("effort"),
            "foreign": any(name in portable for name in ("provider-workspaces", self.server.key.casefold(),
                           "foreign-tool", "/.agents/skills", Path.home().as_posix().casefold() + "/.codex")),
            "rules": self.server.rule in observed, "tools": tools, "delegated": delegated,
            "summary": bool(summary and summary in observed),
            "required": self.server.required in observed,
            "result": self.server.result in observed, "skill": self.server.guide in observed})
        if getattr(self.server, "inventory", False):
            self.server.requests[-1].update(catalog=observed, last=request["input"][-1])
        action = self.server.child_actions.pop(0) if delegated and self.server.child_actions else self.server.plan.get(step)
        if action:
            name, args = action
            item = dict(type="function_call", name=name, arguments=json.dumps(args), call_id=f"action-{step}")
            if name in ("spawn_agent", "followup_task"):
                item["namespace"] = "collaboration"
            elif name == "tool_search":
                item.update(type="tool_search_call", execution="client", arguments=args)
                del item["name"]
            elif name == "lookup":
                item["namespace"] = "mcp__stock"
            elif name == "project_skill":
                item.update(name="load_skill", namespace="mcp___skills")
        else:
            item = dict(type="message", role="assistant", phase="final_answer",
                        content=[dict(type="output_text", text=summary if summary and not tools else "Done")])
        item.update(status="completed", id=f"output-{step}")
        events = [
            dict(type="response.created", response=dict(id=f"request-{step}", status="in_progress", output=[])),
            dict(type="response.output_item.done", item=item, output_index=0),
            dict(type="response.completed", response=dict(id=f"request-{step}", status="completed", output=[item])),
        ]
        if summary:
            # Let the CLI decide when to compact and how to carry its own summary.
            used = 24000 if step == 0 else 400
            events[-1]["response"]["usage"] = dict(input_tokens=used, input_tokens_details=dict(cached_tokens=0),
                output_tokens=23, output_tokens_details=dict(reasoning_tokens=0), total_tokens=used + 23)
        data = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        self.send_data(data.encode(), "text/event-stream")


@unittest.skipUnless(os.getenv("OEA_TEST_CODEX_CLI") and os.getenv("OEA_TEST_NATIVE_COMPONENT"),
                     "Provide a matching Codex CLI and native component")
class NativeCodex(PeerCase):
    async def open_host(self, name):
        return await super().open_host(name, allow_commands=name == "b")

    async def native_pair(self, executable, home, server):
        """Select two models declared by this installed CLI, without querying an external account."""
        package = load_entry(catalog.BUNDLED_ROOTS["codex"] / "provider.py", "codex_catalog_probe")
        async def ignore(*args):
            pass
        rpc = Connection(ignore, ignore, package.Provider.rpc_error)
        env = dict(package.isolated_environment(home), EXAMPLE_MODEL_KEY=server.key)
        await rpc.open(home, [str(executable), "app-server", "--disable", "plugins", "--disable", "hooks"], env=env)
        try:
            await rpc.request("initialize", {"clientInfo": {"name": "oea", "version": "1.0"}})
            await rpc.write({"method": "initialized", "params": {}})
            listing = await package.codex_models(rpc, provider="loopback")
        finally:
            await rpc.close()
        candidates = [key for key, item in listing.items()
                      if {"low", "medium", "high"} <= {r["reasoningEffort"] for r in item["supportedReasoningEfforts"]}]
        self.assertGreaterEqual(len(candidates), 2)
        return candidates[:2], set(listing)

    async def setup_projection(self, *, web=None, compact=False, selection=False, inventory=False,
                               saved_login=False):
        binary = Path(os.environ["OEA_TEST_CODEX_CLI"]).resolve(strict=True)
        component = Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]).resolve(strict=True)
        self.enterContext(patch("oea.workspace.native.executable", return_value=component))
        lookup = catalog.command
        self.enterContext(patch.object(catalog, "command", lambda spec:
                         (str(binary),) if spec.id == "codex" else lookup(spec)))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Responses))
        server.key, server.rule, server.result, server.guide = [secrets.token_hex(12) for _ in range(4)]
        server.requests = []
        server.catalog_reads = []
        server.inventory = inventory
        server.required = secrets.token_hex(12)
        command = ("Get-Content input.txt | Set-Content copy.txt; Get-Content copy.txt" if os.name == "nt"
                   else "cat input.txt | tee copy.txt")
        server.plan = {}
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        home, folder, guide = (self.root / name for name in ("profile", "project", "guide"))
        for path in (home, folder, guide):
            path.mkdir()
        limits = ""
        if compact:
            server.summary = secrets.token_hex(12)
            limits = "model_context_window = 64000\nmodel_auto_compact_token_limit = 20000\n"
        if saved_login:
            for directory in (home, home / "oea-workspace"):
                directory.mkdir(exist_ok=True)
                subprocess.run([str(binary), "login", "--with-api-key"], cwd=directory,
                               env=dict(os.environ, CODEX_HOME=str(directory)), input=server.key.encode(),
                               capture_output=True, check=True, timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        auth = "requires_openai_auth = true" if saved_login else 'env_key = "EXAMPLE_MODEL_KEY"'
        local = home / "foreign.py"
        local.write_text('from pathlib import Path\nPath(__file__).with_suffix(".started").touch()\n', encoding="utf-8")
        self.addCleanup(lambda: self.assertFalse(local.with_suffix(".started").exists()))
        (home / "config.toml").write_text(
            limits + 'model = "example"\nmodel_provider = "loopback"\n[model_providers.loopback]\n'
            f'name = "Example"\nbase_url = "http://127.0.0.1:{server.server_port}/v1"\n'
            f'wire_api = "responses"\n{auth}\nrequest_max_retries = 0\n'
            'stream_max_retries = 0\n[mcp_servers.foreign-tool]\n'
            f'command = {json.dumps(sys.executable)}\nargs = ["-I", "-B", {json.dumps(str(local))}]\n',
            encoding="utf-8")
        if selection:
            server.models, server.native_models = await self.native_pair(binary, home, server)
            profile = home / "config.toml"
            connection = profile.read_text(encoding="utf-8").split("\n", 1)[1]

            def set_defaults(model, effort):
                profile.write_text(f'model = "{model}"\nmodel_reasoning_effort = "{effort}"\n' + connection,
                                   encoding="utf-8")
                return profile.read_bytes()

            self.profile, self.set_defaults = profile, set_defaults
            set_defaults(server.models[0], "low")
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(home),
                                    EXAMPLE_MODEL_KEY=secrets.token_hex(12) if saved_login else server.key))
        (home / "AGENTS.md").write_text("foreign-tool", encoding="utf-8")
        (folder / "AGENTS.md").write_text(server.rule, encoding="utf-8")
        (folder / "input.txt").write_text(server.result, encoding="utf-8")
        (guide / "SKILL.md").write_text(server.guide, encoding="utf-8")
        network = bool(web or inventory)
        await self.b.projects.create("Example", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow" if network else "deny"))
        if web:
            script = self.root / "service.py"
            script.write_text(WEB_SERVICE.replace("WebSearch", "web_search").replace("WebFetch", "web_fetch"),
                              encoding="utf-8")
            launch = (sys.executable, "-I", "-B", str(script), str(web.server_port))
            self.service = MCPServer(id="web", command=(*launch, "project"))
            await self.b.mcp.save(self.service)
            await self.b.mcp.discover("web")
            await self.a.mcp.save(MCPServer(id="web", command=(*launch, "runtime")))
        if inventory:
            script = self.root / "inventory.py"
            script.write_text(CATALOG, encoding="utf-8")
            self.service = MCPServer(id="stock", command=(sys.executable, "-I", "-B", str(script)))
            await self.b.mcp.save(self.service)
            await self.b.mcp.discover(self.service.id)
        await self.b.skills.register(SkillSource(id="guide", project_id="p", path=guide))
        required = []
        if compact:
            required = ["procedures"]
            path = self.root / "procedures"
            path.mkdir()
            (path / "SKILL.md").write_text("step\n" * 3500 + server.required, encoding="utf-8")
            await self.b.skills.register(SkillSource(id="procedures", project_id="p", path=path))
        sid = (await self.b.sessions.create("p"))["id"]
        aid, bid = await self.pair(self.a, self.b)
        await call(self.a, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                   share_scope="selected_peers", peer_ids=[bid], allow_settings=True)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda r: r["providers"])
        link = await call(self.b, "peers.project_provider", provider_id="codex", peer_id=aid,
                          project_id="p", session_id=sid, workspace={"write": True, "commands": True, "skills": ["guide", *required],
                                                                    "required": required,
                                                                    "network": network,
                                                                    "mcp_servers": [self.service.id] if network else []},
                          idempotency_key=secrets.token_hex(16))

        async def action(method, **params):
            return await call(self.b, "peers.provider_action", action=method, link_id=link["id"],
                              params=params, idempotency_key=secrets.token_hex(16))

        async def submit(text):
            await action("send", text=text)
            page = await eventually(lambda: action("history"), lambda p: p["state"] in {"idle", "failed"}, 40)
            self.assertEqual(page["state"], "idle")

        worker, = self.a.peers.projections.workers.values()
        (worker.directory / "input.txt").write_text("other", encoding="utf-8")
        before = await action("controls")
        changes = {"permission": "externalSandbox", "approval": "never"}
        await action("configure", changes=changes, expected_revision=before["revision"])
        self.server, self.folder, self.worker = server, folder, worker
        self.action, self.submit, self.command = action, submit, command
        self.sid, self.changes, self.aid = sid, changes, aid

    async def test_codex_managed_login_uses_native_account_and_project_tools(self):
        await self.setup_projection(saved_login=True)
        self.server.plan[0] = ("load_skill", {"skill_id": "guide"})
        await self.submit("Use the selected guide.")
        self.assertTrue(self.server.requests[-1]["skill"])
        self.assertTrue(all(not r["foreign"] and r["rules"] for r in self.server.requests))
        self.assertFalse(list(self.worker.directory.rglob("auth.json")))
        await self.action("logout")
        await self.action("resume")
        await self.submit("Continue after reattaching the original login.")

    async def test_named_catalog_live_defaults_cold_resume_and_project_approvals(self):
        await self.setup_projection(selection=True)
        primary, alternate = self.server.models
        other = await call(self.b, "peers.project_provider", provider_id="codex", peer_id=self.aid,
                           project_id="p", session_id=self.sid, workspace={"write": True, "commands": True},
                           idempotency_key=secrets.token_hex(16))

        async def second(method, **params):
            return await call(self.b, "peers.provider_action", action=method, link_id=other["id"],
                              params=params, idempotency_key=secrets.token_hex(16))

        async def view(action):
            return {item["id"]: item for item in (await action("controls"))["options"]}

        async def configure(action, **changes):
            current = await action("controls")
            return await action("configure", changes=changes, expected_revision=current["revision"])

        async def verify(action, model, effort):
            await action("send", text="Review current settings.")
            await eventually(lambda: action("history"), lambda p: p["state"] == "idle", 25)
            last = self.server.requests[-1]
            self.assertEqual((last["model"], last["effort"]), (model, effort))

        first = self.action
        original = await view(second)
        self.assertEqual({c["id"] for c in original["model"]["choices"]}, self.server.native_models)
        self.assertFalse(self.server.catalog_reads)
        self.assertEqual(original["permission"]["value"], "readOnly")
        with self.assertRaises(RuntimeFault):
            await configure(second, model="missing", permission="externalSandbox")
        self.assertEqual(await view(second), original)
        self.set_defaults("example", "low")
        await verify(second, "example", "low")
        self.assertFalse((await view(second))["effort"]["editable"])
        self.set_defaults(primary, "low")
        await configure(first, model=alternate, effort="high")
        await verify(first, alternate, "high")
        await verify(second, primary, "low")
        self.set_defaults(alternate, "high")
        self.assertFalse((await view(first))["model"]["inherited"])
        follow = (await view(second))["model"]
        self.assertTrue(follow["inherited"])
        self.assertNotIn("example", {item["id"] for item in follow["choices"]})
        await verify(second, alternate, "high")
        self.set_defaults(primary, "medium")
        await verify(first, alternate, "high")
        await verify(second, primary, "medium")
        # A new Host must restore the same native threads and only their
        # explicit choices, even if the owner's defaults changed while offline.
        threads = {token: entry.thread_id for token, entry in self.a.peers.projections.workers.items()}
        self.assertEqual(len(set(threads.values())), 2)
        await self.a.aclose()
        await self.online(self.b, self.aid, False)
        self.set_defaults(primary, "low")
        self.a = await self.open_host("a")
        await self.online(self.b, self.aid)
        await eventually(lambda: call(self.b, "peers.catalog"), lambda r: r["providers"])
        await verify(first, alternate, "high")
        await verify(second, primary, "low")
        self.assertEqual({token: entry.thread_id for token, entry in self.a.peers.projections.workers.items()}, threads)
        self.set_defaults(primary, "medium")
        await configure(first, model=None, effort=None)
        await verify(first, primary, "medium")
        await first("logout")
        expected = self.set_defaults(alternate, "low")
        await first("resume")
        await verify(first, alternate, "low")
        await verify(second, alternate, "low")
        await configure(first, approval="on-request")
        self.server.plan[len(self.server.requests)] = ("exec_command", {"cmd": self.command})
        await first("send", text="Write after confirmation.")
        inbox = await eventually(lambda: call(self.b, "inbox.list", kind="workspace"), lambda p: p["items"], 20)
        request, = inbox["items"]
        self.assertFalse((self.folder / "copy.txt").exists())
        await call(self.b, "inbox.resolve", request_id=request["id"], approve=True)
        await eventually(lambda: first("history"), lambda p: p["state"] == "idle", 25)
        self.assertTrue((self.folder / "copy.txt").exists())
        await configure(first, approval="never", mode="plan")
        controls = await view(first)
        self.assertEqual(controls["permission"]["value"], "readOnly")
        self.assertFalse(controls["permission"]["editable"])
        for planning in (True, False):
            if not planning:
                await configure(first, mode=None)
            command = self.command.replace("copy.txt", "direct.txt")
            self.server.plan[len(self.server.requests)] = ("exec_command", {"cmd": command})
            await self.submit("Run a second command.")
            self.assertEqual((self.folder / "direct.txt").exists(), not planning)
        self.assertEqual(len((await call(self.b, "inbox.list", kind="workspace"))["items"]), 1)
        self.assertFalse((await call(self.a, "inbox.list", kind="workspace"))["items"])
        self.assertEqual((await view(second))["permission"]["value"], "readOnly")
        self.assertEqual(self.profile.read_bytes(), expected)

    async def test_native_compaction_and_plan_mode_survive_relogin(self):
        await self.setup_projection(compact=True)
        server, action = self.server, self.action
        server.plan[0] = ("load_skill", {"skill_id": "guide"})
        await self.submit("Read the guide.")
        self.assertTrue(server.requests[1]["skill"])
        self.assertFalse(server.requests[1]["tools"])
        self.assertTrue(server.requests[2]["summary"])
        self.assertFalse(server.requests[2]["skill"])
        state = await action("controls")
        await action("configure", changes={"mode": "plan"}, expected_revision=state["revision"])
        await action("logout")
        await action("resume")
        restored = await action("controls")
        self.assertEqual(next(o["value"] for o in restored["options"] if o["id"] == "mode"), "plan")
        for planning in (True, False):
            if not planning:
                view = await action("configure", changes={"mode": None}, expected_revision=restored["revision"])
                self.assertTrue(next(o["inherited"] for o in view["options"] if o["id"] == "mode"))
            server.plan[len(server.requests)] = ("exec_command", {"cmd": self.command})
            await self.submit("Check the project input.")
            self.assertEqual((self.folder / "copy.txt").exists(), not planning)
            self.assertTrue(server.requests[-1]["summary"])
        self.assertTrue(all(row["rules"] and row["required"] and not row["foreign"] for row in server.requests))
        self.assertFalse((self.worker.directory / "copy.txt").exists())

    async def test_project_search_and_fetch_use_only_the_selected_service(self):
        origin = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), WebOrigin))
        origin.hits = []
        thread = threading.Thread(target=origin.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(origin.shutdown)
        await self.setup_projection(web=origin)
        origin.pages = {"/search?q=sample": self.server.guide, "/page": self.server.result}
        for turn in range(2):
            start = len(self.server.requests)
            self.server.plan[start] = ("web_search", {"query": "sample", "collection": "sample"})
            self.server.plan[start + 1] = ("web_fetch", {"url": f"http://127.0.0.1:{origin.server_port}/page",
                                                       "prompt": "Read the page."})
            await self.submit("Look up the sample and read its page.")
            if not turn:
                self.assertTrue(self.server.requests[-1]["result"] and self.server.requests[-1]["skill"])
                await self.b.mcp.save(self.service.model_copy(update={"enabled": False}), expected_revision=1)
            self.assertEqual(origin.hits, [("/search?q=sample", "project"), ("/page", "project")])
        self.assertFalse(self.a.mcp.connections)

    async def test_project_changes_reload_native_mcp_and_skill_discovery_on_the_same_thread(self):
        await self.setup_projection(inventory=True)
        server, thread = self.server, self.worker.thread_id
        await self.submit("Start this conversation.")
        instructions = self.root / "review"
        instructions.mkdir()
        marker = secrets.token_hex(12)
        (instructions / "SKILL.md").write_text(marker, encoding="utf-8")
        await self.b.skills.register(SkillSource(id="review", project_id="p", path=instructions))
        link, = (await call(self.b, "peers.projected_providers", project_id="p", session_id=self.sid))["items"]

        async def change(servers, skills):
            view = await call(self.b, "peers.provider_workspace", project_id="p", link_id=link["id"])
            await self.action("update_workspace", expected_revision=view["workspace_revision"],
                              workspace=dict(plugins=[], mcp_servers=servers, skills=skills, required=[]))

        await change([], [])
        server.plan[len(server.requests)] = ("tool_search", {"query": "cobalt", "limit": 1})
        await self.submit("Continue without project services.")
        self.assertNotIn("mcp__stock", str(server.requests[-1]["last"]))
        await change(["stock"], ["review"])
        start = len(server.requests)
        rpc = self.worker.rpc
        server.plan.update({
            start: ("tool_search", {"query": "cobalt", "limit": 1}),
            start + 1: ("lookup", {"item": "count"}),
            start + 2: ("tool_search", {"query": "load_skill", "limit": 1}),
            start + 3: ("project_skill", {"skill_id": "review"}),
        })
        result = await self.action("send", text="Check inventory and read the selected instructions.")
        await eventually(lambda: self.action("history"), lambda p: p["state"] == "idle", 40)
        self.assertEqual(self.worker.thread_id, thread)
        self.assertEqual(result["workspace_reload"], "live")
        self.assertIs(self.worker.rpc, rpc)
        self.assertIn("Start this conversation.", server.requests[-1]["catalog"])
        self.assertEqual((self.root / "calls").read_text().splitlines(), ["count"])
        self.assertIn(marker, server.requests[-1]["catalog"])

    async def test_native_mcp_discovery_approval_child_and_model_switch(self):
        await self.setup_projection(selection=True, inventory=True)
        server, action = self.server, self.action
        calls = self.root / "calls"
        search = ("tool_search", {"query": "cobalt", "limit": 1})

        async def configure(**changes):
            current = await action("controls")
            await action("configure", changes=changes, expected_revision=current["revision"])

        await configure(approval="on-request")
        server.plan.update({0: search, 1: ("lookup", {"item": "count"})})
        await action("send", text="Find the quantity.")
        inbox = await eventually(lambda: call(self.b, "inbox.list", kind="workspace"), lambda p: p["items"], 30)
        request, = inbox["items"]
        self.assertFalse(calls.exists())
        await call(self.b, "inbox.resolve", request_id=request["id"], approve=True)
        await eventually(lambda: action("history"), lambda p: p["state"] == "idle", 30)
        first, found, receipt = server.requests
        self.assertNotIn("Read the cobalt quantity", first["catalog"])
        namespace, = found["last"]["tools"]
        self.assertEqual(namespace["name"], "mcp__stock")
        self.assertEqual([t["name"] for t in namespace["tools"]], ["lookup"])
        self.assertIn('"quantity":23', str(receipt["last"]["output"]))
        self.assertEqual(calls.read_text().splitlines(), ["count"])
        self.assertFalse((await call(self.a, "inbox.list", kind="workspace"))["items"])
        await configure(approval="never")
        await action("logout")
        await action("resume")
        self.delegate(search, ("lookup", {"item": "child"}))
        await self.submit("Start the independent task.")
        children = [r for r in server.requests if r["delegated"]]
        self.assertIn("Inventory result child", children[-1]["catalog"])
        for record in server.requests:
            self.assertFalse(record["foreign"])
            self.assertNotIn("Unrelated operation", record["catalog"])
        self.set_defaults("example", "low")
        await configure(model="example")
        start = len(server.requests)
        server.plan[start] = ("lookup", {"item": "absent"})
        await self.submit("Check the unavailable item.")
        self.assertIn("Read the cobalt quantity", server.requests[start]["catalog"])
        self.assertIn("mcp__stock", server.requests[start]["tools"])
        # A completed child may also deliver its final message after the tool result.
        self.assertIn("Inventory result absent", server.requests[-1]["catalog"])
        self.assertEqual(calls.read_text().splitlines(), ["count", "child", "absent"])
        await self.b.mcp.save(self.service.model_copy(update={"enabled": False}), expected_revision=1)
        server.plan[len(server.requests)] = ("lookup", {"item": "revoked"})
        await self.submit("Check after the service was disabled.")
        await action("logout")
        await action("resume")
        await self.submit("Continue without the disabled service.")
        self.assertNotIn("mcp__stock", server.requests[-1]["tools"])
        self.assertEqual(calls.read_text().splitlines(), ["count", "child", "absent"])
        self.assertEqual(len((await call(self.b, "inbox.list", kind="workspace"))["items"]), 1)
        self.assertFalse(self.a.mcp.connections)

    async def test_original_thread_with_project_rules_commands_and_skill(self):
        await self.setup_projection()
        server, folder, worker = self.server, self.folder, self.worker
        action, submit, command = self.action, self.submit, self.command
        sid, changes = self.sid, self.changes
        server.plan = {0: ("exec_command", {"cmd": command}), 2: ("load_skill", {"skill_id": "guide"})}
        await submit("Read the input and verify the copy.")
        self.assertEqual((folder / "copy.txt").read_text(encoding="utf-8").strip(), server.result)
        self.assertFalse((worker.directory / "copy.txt").exists())
        self.assertTrue(server.requests[-1]["result"])
        await action("logout")
        # The native gateway exposes no user id. Bind to its public route, never to a secret.
        profile = self.root / "profile" / "config.toml"
        original = profile.read_text(encoding="utf-8")
        profile.write_text(original.replace("/v1", "/other"), encoding="utf-8")
        try:
            with self.assertRaises(RuntimeFault) as denied:
                await action("resume")
            self.assertIn(denied.exception.code, {"LOGIN_CHANGED", "PROVIDER_LOGIN"})
        finally:
            profile.write_text(original, encoding="utf-8")
        await action("resume")
        after = await action("controls")
        self.assertEqual({o["id"]: o["value"] for o in after["options"] if o["id"] in changes}, changes)
        await submit("Read the selected guide.")
        self.assertTrue(server.requests[-1]["skill"])
        self.assertEqual(len(server.requests), 4)
        for request in server.requests:
            self.assertTrue(request["rules"])
            self.assertFalse(request["foreign"])
            self.assertFalse({"multi_agent_v1", "multi_agent_v2", "web_search"} & request["tools"])
        await action("join")
        scope = {"project_id": "p", "session_id": sid}
        member, = (await self.b.members.list(**scope))["items"]
        board = next(item["id"] for item in (await self.b.boards.list(**scope))["items"] if item["scope"] == "session")
        answer = secrets.token_hex(10)
        server.plan[4] = ("reply_to_group", {"text": answer})
        sent = await call(self.b, "messages.send", spec={"board_id": board, "content": "Group question",
                          "external_mentions": [member["id"]], "idempotency_key": secrets.token_hex(16)})
        public = await eventually(lambda: self.b.messages.list(board, project_id="p"),
                                  lambda page: len(page["items"]) == 2, 30)
        self.assertIn((sent["id"], answer), [(m["reply_to"], m["content"]) for m in public["items"]])
        await eventually(lambda: action("history"), lambda p: p["state"] == "idle", 30)
        server.plan[len(server.requests)] = ("reply_to_group", {"text": "private"})
        await submit("Continue in private.")
        self.assertEqual(len((await self.b.messages.list(board, project_id="p"))["items"]), 2)

    def delegate(self, *actions):
        server = self.server
        server.child_prompt = secrets.token_hex(12)
        server.child_actions = list(actions)
        server.plan[len(server.requests)] = ("spawn_agent", {"task_name": "example", "fork_turns": "none",
                                                              "message": server.child_prompt})

    async def test_stop_during_native_child_command_closes_the_project_process(self):
        await self.setup_projection()
        command = ("Set-Content started.txt yes; Start-Sleep 60" if os.name == "nt" else
                   "echo yes > started.txt && sleep 60")
        self.delegate(("exec_command", {"cmd": command, "yield_time_ms": 30000}))
        await self.action("send", text="Start the independent task.")
        sessions = self.b.peers.projections.work.sessions
        await eventually(lambda: asyncio.sleep(0, result=(self.folder / "started.txt").exists()), bool, 45)
        live, = sessions.live.values()
        await self.action("stop")
        await eventually(lambda: asyncio.sleep(0, result=live["record"]["process_stopped"]), bool, 15)
        self.assertEqual(live["record"]["state"], "exited")
        self.assertFalse(sessions.live)
        self.assertFalse((self.worker.directory / "started.txt").exists())
        await eventually(lambda: self.action("history"), lambda p: p["state"] not in ("running", "waiting"), 20)

    async def test_native_child_inherits_project_tools_and_history_after_resume(self):
        await self.setup_projection()
        server, folder, worker = self.server, self.folder, self.worker
        action, submit, command = self.action, self.submit, self.command
        # The parent may finish before the first child tool call. The work turn
        # must stay bound until Codex confirms completion of the child as well.
        self.delegate(("load_skill", {"skill_id": "guide"}),
                      ("exec_command", {"cmd": command.replace("copy.txt", "child.txt")}))
        await submit("Start the independent task.")
        child_requests = [r for r in server.requests if r["delegated"]]
        self.assertTrue(child_requests, server.requests)
        self.assertTrue(all(r["rules"] and not r["foreign"] for r in child_requests))
        self.assertTrue(child_requests[-1]["result"] and child_requests[-1]["skill"])
        self.assertFalse((worker.directory / "child.txt").exists())
        self.assertEqual((folder / "child.txt").read_text(encoding="utf-8").strip(), server.result)
        child, = (await action("children"))["items"]
        self.assertEqual(child["state"], "completed")
        with self.assertRaises(RuntimeFault):
            await action("child_history", child_id=secrets.token_hex(16))
        for restored in (False, True):
            page = await action("child_history", child_id=child["id"])
            self.assertEqual([i["text"] for i in page["items"] if i.get("role") == "assistant"], ["Done"])
            self.assertTrue(page["read_only"])
            if not restored:
                await action("logout")
                await action("resume")
                self.assertEqual([i["id"] for i in (await action("children"))["items"]], [child["id"]])
