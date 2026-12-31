"""Provider work stays on the project host, including command sessions and artifacts."""

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import sys
from unittest import skipUnless
from unittest.mock import patch

from PIL import Image

from oea import MCPServer, SkillSource
from oea.contracts.configuration import ProjectWorkspace
from oea.contracts.errors import RuntimeFault
from oea.peer.client import Connection
from oea.plugins.service import NAMESPACE, PLUGIN_SCHEMA
from projection_support import install_projection
from test_peer_transport import PeerCase, call, eventually
from test_upstream_mcp import SERVER, content


def invoke(identity, tool, **arguments):
    return dict(action="invoke", action_id=identity, tool=tool, arguments=arguments)


class ProjectionNegotiationTests(PeerCase):
    async def test_incompatible_provider_is_visible_but_cannot_start_or_reuse_legacy_execution(self):
        aid, bid = await self.pair(self.a, self.b)
        await self.a.projects.create("Example", project_id="p")
        session = await self.a.sessions.create("p")
        with patch("oea.plugins.providers.catalog.workspace_build", return_value=None):
            await call(self.b, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                       share_scope="selected_peers", peer_ids=[aid])
            catalog = await eventually(lambda: call(self.a, "peers.catalog"), lambda data: data["providers"])
            provider, = catalog["providers"]
            self.assertFalse(provider["available"])
            self.assertIsNone(provider["workspace_protocol"])
            self.assertTrue(provider["reason"])
            params = dict(provider_id="codex", project_id="p", session_id=session["id"])
            with self.assertRaises(RuntimeFault) as blocked:
                await call(self.a, "peers.project_provider", peer_id=bid, **params, idempotency_key=secrets.token_hex(16))
            self.assertEqual(blocked.exception.code, "PROVIDER_UNSUPPORTED")
            with self.assertRaises(RuntimeFault) as old:
                await self.a.peers.connections[bid].call("provider.project", params, secrets.token_hex(16))
            self.assertEqual(old.exception.code, "PROVIDER_UNSUPPORTED")
        self.assertFalse(self.b.peers.projections.workers)
        self.assertFalse((self.b.root / "provider-workspaces").exists())
        self.assertFalse((await call(self.a, "peers.projected_providers",
                                     project_id="p", session_id=session["id"]))["items"])


@skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Requires the matching native sandbox")
class ProviderCommandTests(PeerCase):
    async def open_host(self, name):
        return await super().open_host(name, allow_commands=name == "a")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])))
        install_projection(self, self.b)
        self.aid, self.bid = await self.pair(self.a, self.b)
        await call(self.b, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                   allow_settings=True, share_scope="selected_peers", peer_ids=[self.aid])
        await eventually(lambda: call(self.a, "peers.catalog"), lambda page: page["providers"])

    async def open_project(self, pid):
        folder = self.root / pid / "work"
        folder.mkdir(parents=True)
        (folder / "source.txt").write_text(pid, encoding="utf-8")
        workspace = ProjectWorkspace(write_scope="project", network="deny")
        await self.a.projects.create(pid, project_id=pid, folder=folder, workspace=workspace)
        session = await self.a.sessions.create(pid)
        link = await call(self.a, "peers.project_provider", provider_id="codex", peer_id=self.bid,
                          project_id=pid, session_id=session["id"], idempotency_key=secrets.token_hex(16),
                          workspace={"commands": True, "write": True})
        return link["id"], folder

    async def action(self, link, action, **params):
        return await call(self.a, "peers.provider_action", action=action, link_id=link,
                          params=params, idempotency_key=secrets.token_hex(16))

    async def enable_writes(self, link):
        settings = await self.action(link, "controls")
        return await self.action(link, "configure", changes={"permission": "workspace-write", "review": "never"},
                                 expected_revision=settings["revision"])

    async def submit(self, link, *actions):
        await self.action(link, "send", text=json.dumps(actions))
        history = await self.action(link, "history")
        return json.loads(history["items"][-1]["text"])

    async def test_scoped_commands_preserve_input_and_stop_in_the_project_sandbox(self):
        link, folder = await self.open_project("first")
        await self.enable_writes(link)
        command = [sys.executable, "-B", "-c", "import pathlib; print(pathlib.Path('source.txt').read_text(), input())"]
        request = invoke("start", "exec_command", argv=command, cwd=str(folder), yield_time_ms=25)
        invalid = invoke("invalid", "write_stdin", command_session_id="missing", chars="invalid")
        feed = dict(invoke("input", "write_stdin", chars="hello\n", yield_time_ms=8000),
                    references={"command_session_id": [0, "command_session_id"]})
        stop = dict(invoke("stop", "write_stdin", terminate=True, yield_time_ms=8000),
                    references={"command_session_id": [3, "command_session_id"]})
        started, result, other, waiting, stopped = await self.submit(
            link, request, feed, invalid, dict(request, action_id="second"), stop)
        self.assertEqual(started["state"], "running", started)
        self.assertEqual(result["stdout"].strip(), "first hello", result)
        self.assertTrue(other.get("isError") or other.get("error"), other)
        self.assertEqual(waiting["state"], "running")
        self.assertNotEqual(waiting["command_session_id"], started["command_session_id"])
        self.assertEqual((stopped["state"], stopped["termination"], stopped["process_stopped"]),
                         ("exited", "cancelled", True))
        self.assertFalse(self.b.peers.workspace.sessions.by_run)

    async def test_input_confirmation_references_the_approved_command(self):
        link, _ = await self.open_project("interactive")
        controls = await self.action(link, "controls")
        await self.action(link, "configure", changes={"permission": "workspace-write"},
                          expected_revision=controls["revision"])
        start = invoke("start", "exec_command", argv=[sys.executable, "-B", "-c", "print(input())"],
                       yield_time_ms=30)
        send = dict(invoke("input", "write_stdin", chars="approved\n", yield_time_ms=8000),
                    references={"command_session_id": [0, "command_session_id"]})
        work = asyncio.create_task(self.submit(link, start, send))
        try:
            previews = []
            for kind in ("command", "input"):
                inbox = await eventually(lambda: call(self.a, "inbox.list", kind="workspace", status="pending"),
                                         lambda data: data["items"])
                item, = inbox["items"]
                self.assertEqual(item["preview"]["kind"], kind)
                previews.append(item["preview"])
                await call(self.a, "inbox.resolve", request_id=item["id"], approve=True)
            started, finished = await work
        finally:
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
        self.assertEqual(previews[1]["detail"], previews[0]["target"])
        self.assertNotIn(started["command_session_id"], str(previews))
        self.assertEqual(finished["stdout"].strip(), "approved")

    async def test_lost_command_and_delivery_replies_never_repeat_the_write(self):
        link, folder = await self.open_project("reply")
        await self.enable_writes(link)
        command = "from pathlib import Path; Path('count').open('a').write('1'); print('saved')"
        request = invoke("once", "exec_command", argv=[sys.executable, "-B", "-c", command], yield_time_ms=8000)
        original = Connection.call
        calls = []

        async def lose_reply(conn, op, params, key=None):
            result = await original(conn, op, params, key)
            calls.append(op)
            if op in {"provider.work_invoke", "provider.send"}:
                raise RuntimeFault("UNCERTAIN", "Lost acknowledgement")
            return result

        intent = dict(link_id=link, action="send", params={"text": json.dumps([request])},
                      idempotency_key=secrets.token_hex(16))
        with patch.object(Connection, "call", lose_reply):
            first = await call(self.a, "peers.provider_action", **intent)
            replay = await call(self.a, "peers.provider_action", **intent)
        self.assertEqual(first, replay)
        self.assertEqual(calls.count("provider.work_invoke"), 1)
        self.assertEqual(calls.count("provider.work_receipt"), 1)
        self.assertEqual(calls.count("provider.send"), 1)
        self.assertEqual(calls.count("provider.delivery"), 2)
        history = await self.action(link, "history")
        result, = json.loads(history["items"][-1]["text"])
        self.assertEqual(result["stdout"].strip(), "saved")
        self.assertEqual((folder / "count").read_text(), "1")
        self.assertFalse(list(self.b.root.rglob("count")))

    async def test_file_drafts_images_and_artifacts_remain_scoped_to_the_correct_project(self):
        first, folder = await self.open_project("first")
        second, other = await self.open_project("second")
        configured = await self.enable_writes(first)
        settings = await self.action(second, "controls")
        self.assertTrue(all(option["inherited"] for option in settings["options"]))
        path = folder / "source.txt"
        picture = folder / "example.png"
        Image.new("RGB", (3, 3), "green").save(picture)
        opened = invoke("open", "edit_file", operation="open", path=str(path))
        draft = {"draft_id": [0, "draft_id"]}
        write = dict(invoke("write", "edit_file", operation="write", content="changed"), references=draft)
        commit = dict(invoke("commit", "edit_file", operation="commit"), references=draft)
        publish = invoke("publish", "publish_artifact", path=str(path))
        image = invoke("image", "view_image", path=str(picture))
        pull = dict(action="pull", offset=0, references={"artifact_id": [3, "artifact", "id"]})
        result = await self.submit(first, opened, write, commit, publish, image, pull)
        self.assertEqual(result[0]["text"], "first", result)
        self.assertEqual(path.read_text(), "changed")
        self.assertEqual(result[4]["artifact"]["media_type"], "image/png")
        self.assertEqual(base64.b64decode(result[5]["data"]), path.read_bytes())
        self.assertEqual(result[5]["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(result[3]["artifact"]["sha256"], result[5]["sha256"])
        own = invoke("own", "edit_file", operation="read", path=str(other / "source.txt"))
        foreign = invoke("foreign", "edit_file", operation="read", path=str(path))
        leak = dict(action="pull", artifact_id=result[3]["artifact"]["id"], offset=0)
        owned, blocked, missing = await self.submit(second, own, foreign, leak)
        self.assertEqual(owned["text"], "second")
        self.assertTrue(blocked.get("isError") or blocked.get("error"), blocked)
        self.assertEqual(missing["error"], "NOT_FOUND")
        restored = await self.action(first, "configure", changes={"permission": None, "review": None},
                                     expected_revision=configured["revision"])
        self.assertEqual(restored["options"], settings["options"])
        self.assertFalse(list(self.b.root.rglob("source.txt")))

    async def test_published_files_are_discoverable_and_downloadable_through_the_project_client(self):
        import httpx
        from oea import PlatformClient
        from oea.web.app import create_app

        link, folder = await self.open_project("example")
        await self.enable_writes(link)
        path = folder / "report.txt"
        path.write_text("Project result", encoding="utf-8")
        published, = await self.submit(link, invoke("publish", "publish_artifact", path=path.name))
        artifact = published["artifact"]["id"]
        await self.action(link, "logout")
        session = await self.a.store.call(lambda db: db.execute(
            "SELECT local_session_id FROM remote_provider_links WHERE id=?", (link,)).fetchone()["local_session_id"])
        other = (await self.a.sessions.create("example"))["id"]
        url = "http://127.0.0.1:8899"
        app = create_app(host=self.a, client_url=url)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        client = await self.enterAsyncContext(PlatformClient(url, app.state.token, transport=httpx.ASGITransport(app=app)))
        current = await client.call("artifacts.list", {"session_id": session, "project_id": "example"})
        self.assertEqual([row["id"] for row in current["items"]], [artifact])
        self.assertEqual(current["items"][0]["provider_name"], "Codex")
        by_source = await client.call("artifacts.list", {"session_id": session, "project_id": "example", "query": "codex"})
        self.assertEqual(by_source["items"], current["items"])
        self.assertFalse((await client.call("artifacts.list", {"session_id": other, "project_id": "example"}))["items"])
        page = await client.call("artifacts.read", {"artifact_id": artifact, "project_id": "example"})
        self.assertEqual(page["text"], "Project result")
        self.assertEqual(page["artifact"]["provider_name"], "Codex")
        self.assertEqual(page["content_view"]["integrity"], "complete")
        self.assertEqual(page["content_view"]["observed_bytes"], path.stat().st_size)
        destination = self.root / "download.txt"
        receipt = await client.download_artifact(artifact, destination, project_id="example")
        self.assertEqual(destination.read_bytes(), path.read_bytes())
        self.assertEqual(receipt["sha256"], published["artifact"]["sha256"])
        with self.assertRaises(RuntimeFault):
            await client.download_artifact(artifact, self.root / "invalid.txt", project_id="unrelated")
        await self.a.store.call(lambda db: db.execute("""UPDATE artifacts SET capture_json=
            json_remove(capture_json,'$.truncated','$.observed_bytes') WHERE id=?""", (artifact,)), transaction=True)
        prior = await client.call("artifacts.get", {"artifact_id": artifact})
        self.assertEqual(prior["content_view"]["integrity"], "unknown")
        self.assertNotIn("capture_json", prior)
        self.assertEqual(prior["provider_name"], "Codex")

    async def test_project_catalog_routes_skills_and_business_tools_and_rechecks_each_grant(self):
        import uvicorn
        from mcp.server.fastmcp import FastMCP
        service = FastMCP("workspace-transport", json_response=True)
        calls = []

        @service.tool()
        async def echo(value: int) -> dict:
            calls.append(value)
            return {"value": value, "transport": "http"}

        listener = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(service.streamable_http_app(), log_level="warning",
                                               access_log=False, timeout_graceful_shutdown=2))
        serving = asyncio.create_task(server.serve(sockets=[listener]))

        async def stop():
            await self.a.mcp.aclose()
            server.should_exit = True
            await asyncio.wait_for(serving, 8)

        self.addAsyncCleanup(stop)
        await eventually(lambda: asyncio.sleep(0, result=server.started), bool)
        folder = self.root / "work"
        folder.mkdir()
        await self.a.projects.create("Work", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.a.sessions.create("p")
        script = self.root / "stdio.py"
        script.write_text(SERVER, encoding="utf-8")
        stdio = MCPServer(id="local", name="Project index", command=(sys.executable, "-B", str(script)), allowed_tools=("echo",))
        http = MCPServer(id="http", transport="streamable_http", url=f"http://127.0.0.1:{listener.getsockname()[1]}/mcp")
        for connection in (stdio, http):
            await self.a.mcp.save(connection)
            await self.a.mcp.discover(connection.id)
        plugin = self.root / "package"
        plugin.mkdir()
        manifest = {"$schema": PLUGIN_SCHEMA, "name": "web-tool", "extensions": {NAMESPACE: {"mcp_refs": ["http"]}}}
        (plugin / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        installed = await self.a.plugins.install(str(plugin), "install")
        for host, label, project in ((self.a, "Project", "p"), (self.b, "Other", None)):
            source = self.root / label
            source.mkdir()
            (source / "SKILL.md").write_text(label + " instructions", encoding="utf-8")
            (source / "reference.md").write_text(label + " reference", encoding="utf-8")
            await host.skills.register(SkillSource(id="review", path=source, project_id=project))
        await self.b.mcp.save(stdio)
        preview = await call(self.a, "peers.provider_workspace", project_id="p")
        self.assertIn(installed["id"], {item["id"] for item in preview["plugins"]})
        scope = dict(peer_id=self.bid, provider_id="codex", project_id="p", session_id=session["id"])
        selected = dict(write=True, plugins=[installed["id"]], mcp_servers=["local"], skills=["review"])

        async def create(**options):
            return await call(self.a, "peers.project_provider", **scope, workspace=selected | options,
                              idempotency_key=secrets.token_hex(16))

        with self.assertRaises(RuntimeFault) as denied:
            await create(network=False)
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        link = (await create(network=True))["id"]
        mandatory = (await create(network=True, required=["local"]))["id"]
        await self.enable_writes(link)
        catalog, body, reference = await self.submit(link, {"action": "catalog"},
            {"action": "skill", "skill_id": "review"}, {"action": "skill", "skill_id": "review", "path": "reference.md"})
        self.assertEqual((body["text"], reference["text"]), ("Project instructions", "Project reference"))
        self.assertNotIn(str(script), str(catalog))
        self.assertNotIn(http.url, str(catalog))
        tools = [item for item in catalog["items"] if item["kind"] == "mcp"]
        self.assertEqual([item["name"] for item in tools], ["echo", "echo"])
        self.assertNotEqual(tools[0]["id"], tools[1]["id"])
        actions = [invoke(str(i), item["id"], value=i) for i, item in enumerate(tools)]
        results = await self.submit(link, *actions)
        self.assertEqual([item["state"] for item in results], ["completed", "completed"])
        self.assertEqual([content(item["result"])["value"] for item in results], [0, 1])
        self.assertEqual(len(calls), 1)
        self.assertFalse(self.b.mcp.connections)
        await self.a.mcp.save(stdio.model_copy(update={"enabled": False}), expected_revision=1)
        updated, = await self.submit(link, {"action": "catalog"})
        remaining, = [item["id"] for item in updated["items"] if item["kind"] == "mcp"]
        self.assertEqual(remaining, tools[calls[0]]["id"])
        revoked = next(item["id"] for item in tools if item["id"] != remaining)
        blocked, ok = await self.submit(link, invoke("blocked", revoked, value=2), invoke("allowed", remaining, value=3))
        self.assertEqual(blocked["error"], "TOOL_UNAVAILABLE")
        self.assertEqual(content(ok["result"])["value"], 3)
        self.assertEqual(calls[-1], 3)
        # A native catalog can be immutable across restarts. A surviving service
        # must not acquire a new unqualified name that the thread never registered.
        await self.action(link, "logout")
        await self.action(link, "resume")
        token = await self.a.store.call(lambda db: db.execute(
            "SELECT remote_dir_token FROM remote_provider_links WHERE id=?", (link,)).fetchone()["remote_dir_token"])
        env = self.b.peers.projections.workers[token].workspace["environment"]
        from oea.plugins.providers.workspace import WorkspaceTools
        available = WorkspaceTools(env, None, preferred={"echo"}).tools
        self.assertIn("http__echo", available)
        self.assertNotIn("echo", available)
        self.assertNotIn("local__echo", available)
        with self.assertRaises(RuntimeFault) as missing:
            await self.submit(mandatory, {"action": "catalog"})
        self.assertEqual(missing.exception.details, {"workspace_component": "mcp_servers", "component_name": "Project index"})

    async def test_large_tool_catalog_uses_only_the_selected_binding_and_can_be_restored(self):
        from oea.web.mobile_iroh import REQUEST_LIMIT

        script = self.root / "catalog.py"
        script.write_text("""
import asyncio
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp import types

server = Server('example')
@server.list_tools()
async def listing():
    irregular = ["index.lookup", "index_lookup", "get_" + "sample_" * 10 + "one", "get_" + "sample_" * 10 + "two"]
    return [types.Tool(name=irregular[i] if i < len(irregular) else f"item_{i}", description="Project operation",
                       inputSchema={"type":"object","properties":{"value":{"type":"string",
                       "description":"Example parameter " * 660 + str(i)}},"required":["value"]})
            for i in range(60)]

@server.call_tool()
async def perform(name, arguments):
    text = types.TextContent(type="text", text=name + " " + arguments["value"])
    if name == "item_58":
        return types.CallToolResult(content=[text], isError=True, structuredContent={"accepted":False})
    return [text]

async def run():
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())
asyncio.run(run())
""", encoding="utf-8")
        folder = self.root / "work"
        folder.mkdir()
        await self.a.projects.create("Example", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.a.sessions.create("p")
        service = MCPServer(id="index", command=(sys.executable, "-I", "-B", str(script)))
        await self.a.mcp.save(service)
        await self.a.mcp.discover(service.id)
        link = (await call(self.a, "peers.project_provider", peer_id=self.bid, provider_id="codex",
                           project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                           workspace=dict(write=True, network=True, mcp_servers=["index"])))["id"]
        first, = self.b.peers.projections.workers.values()
        catalog = [item for item in first.workspace["environment"]["tools"] if "id" in item]
        self.assertEqual(len(catalog), 60)
        self.assertGreater(len(json.dumps(catalog).encode()), REQUEST_LIMIT)
        self.assertEqual(len({item["name"] for item in catalog}), 60)
        self.assertEqual(catalog[1]["name"], "index__index_lookup")
        for item in catalog:
            self.assertRegex(item["name"], r"^[A-Za-z0-9_-]{1,64}$")
        self.assertEqual(catalog[-1]["name"], "index__item_59")
        self.assertTrue(catalog[-1]["input_schema"]["properties"]["value"]["description"].endswith("59"))
        stored = await self.b.store.call(lambda db: db.execute(
            "SELECT workspace_json FROM hosted_provider_projections WHERE dir_token=?", (first.worker,)).fetchone())
        self.assertNotIn("Example parameter", stored["workspace_json"])
        await self.enable_writes(link)
        from oea.plugins.providers.workspace import WorkspaceTools
        await self.action(link, "send", text="start")
        projections = self.b.peers.projections
        async def invoke_bound(action, **params):
            return await projections.workspace_call(first, first.work_turn, dict(action=action, **params))
        tools = WorkspaceTools(first.workspace["environment"], invoke_bound)
        for item in [*catalog[:4], catalog[-1]]:
            result = await tools.mcp(item["name"], {"value": "project"}, item["name"])
            self.assertFalse(result["isError"])
            self.assertEqual(result["content"][0]["text"], item["upstream_name"] + " project")
        failed = await tools.mcp(catalog[-2]["name"], {"value": "declined"}, "review")
        self.assertEqual(failed, {"isError": True, "structuredContent": {"accepted": False},
                                 "content": [{"type": "text", "text": "item_58 declined"}]})
        await self.action(link, "stop")
        await self.action(link, "logout")
        await self.action(link, "resume")
        resumed, = self.b.peers.projections.workers.values()
        self.assertEqual(first.workspace["environment"]["tools"], resumed.workspace["environment"]["tools"])
        await self.action(link, "logout")
        await self.a.mcp.remove(service.id, 1)
        await self.action(link, "resume")
        restricted, = self.b.peers.projections.workers.values()
        self.assertFalse(any("id" in item for item in restricted.workspace["environment"]["tools"]))
        self.assertFalse(self.b.mcp.connections)

    async def test_revoking_a_pending_tool_withdraws_only_its_confirmation(self):
        from oea.mcp.upstream import alias

        folder = self.root / "project"
        folder.mkdir()
        await self.a.projects.create("Example", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.a.sessions.create("p")
        script = self.root / "service.py"
        script.write_text(SERVER, encoding="utf-8")
        services = [MCPServer(id=key, command=(sys.executable, "-B", str(script)), allowed_tools=("echo",))
                    for key in ("first", "second")]
        for service in services:
            await self.a.mcp.save(service)
            await self.a.mcp.discover(service.id)
        plugin = self.root / "package"
        plugin.mkdir()
        manifest = {"$schema": PLUGIN_SCHEMA, "name": "example-service", "extensions": {NAMESPACE: {"mcp_refs": ["first"]}}}
        (plugin / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        installed = await self.a.plugins.install(str(plugin), "install")
        link = (await call(self.a, "peers.project_provider", peer_id=self.bid, provider_id="codex",
                           project_id="p", session_id=session["id"], idempotency_key=secrets.token_hex(16),
                           workspace=dict(write=True, network=True, plugins=[installed["id"]], mcp_servers=["second"])))["id"]
        view = await self.action(link, "controls")
        await self.action(link, "configure", changes={"permission": "workspace-write"}, expected_revision=view["revision"])
        await self.action(link, "send", text="start")
        projections = self.b.peers.projections
        worker, = projections.workers.values()

        async def count(size):
            return await eventually(lambda: call(self.a, "inbox.list", kind="workspace", status="pending"),
                                    lambda page: len(page["items"]) == size)

        calls = []
        try:
            for i, service in enumerate(services):
                request = invoke(service.id, alias(service.id, "echo", 1), value=i)
                calls.append(asyncio.create_task(projections.workspace_call(worker, worker.work_turn, request)))
                await count(i + 1)
            await self.a.plugins.set_enabled(installed["id"], False, installed["revision"])
            with self.assertRaises(RuntimeFault) as denied:
                await asyncio.wait_for(calls[0], 5)
            self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
            await count(1)
            self.assertFalse(calls[1].done())
            await self.a.mcp.remove(services[1].id, 1)
            with self.assertRaises(RuntimeFault):
                await asyncio.wait_for(calls[1], 5)
            await count(0)
            processed = await call(self.a, "inbox.list", kind="workspace", status="processed")
            self.assertEqual([item["status"] for item in processed["items"]], ["cancelled", "cancelled"])
            self.assertIsNone(await self.a.store.call(lambda db: db.execute(
                "SELECT 1 FROM tool_intents WHERE consumer_id=? LIMIT 1", ("provider:" + link,)).fetchone()))
        finally:
            await self.action(link, "stop")
            await asyncio.gather(*calls, return_exceptions=True)

    async def test_stop_while_connecting_cannot_dispatch_mcp_or_close_another_link(self):
        folder = self.root / "project"
        folder.mkdir()
        await self.a.projects.create("Example", project_id="p", folder=folder,
                                     workspace=ProjectWorkspace(write_scope="project", network="allow"))
        session = await self.a.sessions.create("p")
        script = self.root / "service.py"
        script.write_text(SERVER, encoding="utf-8")
        await self.a.mcp.save(MCPServer(id="local", session_scope="shared", allowed_tools=("echo",),
                                        command=(sys.executable, "-B", str(script))))
        await self.a.mcp.discover("local")

        async def create():
            item = await call(self.a, "peers.project_provider", peer_id=self.bid, provider_id="codex",
                              project_id="p", session_id=session["id"],
                              workspace={"write": True, "network": True, "mcp_servers": ["local"]},
                              idempotency_key=secrets.token_hex(16))
            await self.enable_writes(item["id"])
            return item["id"]

        first, second = await create(), await create()
        catalog, = await self.submit(first, {"action": "catalog"})
        alias = next(row["id"] for row in catalog["items"] if row["kind"] == "mcp")
        self.assertEqual(content((await self.submit(second, invoke("warm", alias, value=1)))[0]["result"])["count"], 1)
        await self.action(first, "send", text="start")
        link = await self.a.store.call(lambda db: db.execute(
            "SELECT remote_dir_token FROM remote_provider_links WHERE id=?", (first,)).fetchone())
        projections = self.b.peers.projections
        worker = projections.workers[link["remote_dir_token"]]
        original = self.a.mcp.connection
        ready, release = asyncio.Event(), asyncio.Event()
        observed = []

        async def connecting(*args, **kwargs):
            client = await original(*args, **kwargs)
            observed.append(client)
            ready.set()
            await release.wait()
            return client

        with patch.object(self.a.mcp, "connection", connecting):
            calling = asyncio.create_task(projections.workspace_call(worker, worker.work_turn,
                                                                      invoke("pending", alias, value=2)))
            try:
                await asyncio.wait_for(ready.wait(), 15)
                with patch.object(observed[0].session, "call_tool", wraps=observed[0].session.call_tool) as dispatch:
                    await self.action(first, "stop")
                    release.set()
                    with self.assertRaises(RuntimeFault):
                        await asyncio.wait_for(calling, 10)
                    dispatch.assert_not_called()
            finally:
                release.set()
                await asyncio.gather(calling, return_exceptions=True)
        await self.action(first, "logout")
        self.assertTrue(observed[0].task.done())
        result, = await self.submit(second, invoke("again", alias, value=3))
        self.assertEqual(content(result["result"])["count"], 2)
