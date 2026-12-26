"""Actual MCP stdio -> HTTP -> shared service integration, without a model call."""

import asyncio
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import uvicorn
import oea
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from oea.runtime.host import Host
from oea.contracts.errors import RuntimeFault
from oea.web.app import create_app


def value(result):
    return result.structuredContent or json.loads(next(item.text for item in result.content if item.type == "text"))


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_binding_uses_mcp_metadata_and_expires_on_disconnect(self):
        from oea.collaboration.chat_threads import routes
        folder = self.root / "project"
        folder.mkdir()
        await self.host.projects.create("Example", project_id="p", folder=folder)
        session = await self.host.sessions.create("p")
        scope = {"session_id": session["id"], "project_id": "p"}
        for provider, field in (("codex", "threadId"), ("antigravity", "antigravity.google/conversation_id")):
            self.parameters.env["OEA_CLIENT_PRODUCT"] = provider
            def active(db):
                return routes(db, "p", session["id"], provider)
            async with self.connected():
                result = await self.client.call_tool("platform_call", {"consumer_id": "conversation-" + provider,
                    "operation": "members.join", "params": scope}, meta={field: "native-" + provider})
                member = value(result)
                self.assertNotIn("thread_id", member)
                route, = await self.host.store.call(active)
                self.assertEqual((route["member_id"], route["thread_id"]), (member["id"], "native-" + provider))
                board = next(b["id"] for b in (await self.host.boards.list(**scope))["items"] if b["scope"] == "session")
                await self.host.registry.call("messages.send", {"spec": {"board_id": board, "content": "For this thread",
                    "external_mentions": [member["id"]], "notify_only": True, "idempotency_key": "ask-" + provider}},
                    user_initiated=True)
                for thread, expected in (("native-" + provider, True), ("unrelated", False)):
                    status = await self.client.call_tool("platform_call", {"consumer_id": "new-connection",
                        "operation": "host.status"}, meta={field: thread})
                    self.assertEqual("unread_mentions" in value(status), expected)
                logout = await self.client.call_tool("platform_call", {"consumer_id": "conversation-" + provider,
                    "operation": "external_agents.logout", "params": {}}, meta={field: "native-" + provider})
                self.assertTrue(value(logout)["logged_out"])
                self.assertEqual(await self.host.store.call(active), [])
                history = await self.host.providers.call("provider.threads", {**scope, "provider": provider})
                self.assertEqual([(row["id"], row["logged_in"]) for row in history["items"]],
                                 [("native-" + provider, False)])
                login = await self.client.call_tool("platform_call", {"consumer_id": "conversation-" + provider,
                    "operation": "external_agents.login", "params": {"registration_no": member["registration_no"]}},
                    meta={field: "native-" + provider})
                self.assertTrue(value(login)["is_current"])
                resumed, = await self.host.store.call(active)
                self.assertEqual(resumed["member_id"], member["id"])
                self.assertNotEqual(resumed["route"], route["route"])
            self.assertEqual(await self.host.store.call(active), [])

    async def test_external_chat_delivery_uses_shared_operations_and_original_consumer(self):
        await self.host.projects.create("Example", project_id="p")
        session = await self.host.sessions.create("p")
        params = {"session_id": session["id"], "project_id": "p"}
        board = next(item["id"] for item in (await self.host.boards.list(**params))["items"] if item["scope"] == "session")
        async with self.connected():
            a = value(await self.call("members.join", params))
            b = value(await self.call("members.join", params, consumer="conversation-b"))
            self.assertNotEqual(a["id"], b["id"])
            self.assertEqual(b["name"], "example-agent")
            sent = value(await self.call("messages.send", {"spec": {"board_id": board, "content": "Review this change", "external_mentions": [b["id"]], "idempotency_key": "to-peer"}}))
            self.assertEqual(sent["issues"], [])
            inbox = value(await self.call("members.inbox", params, consumer="conversation-b"))
            self.assertEqual(inbox["items"][0]["id"], sent["id"])
            self.assertEqual(value(await self.call("members.inbox", params))["items"], [])
            await self.call("members.mark_read", {**params, "position": inbox["next_position"]}, consumer="conversation-b")
            self.assertEqual(value(await self.call("members.inbox", params, consumer="conversation-b"))["items"], [])

    async def test_mentions_follow_the_current_login_without_changing_read_state(self):
        await self.host.projects.create("Example", project_id="p")
        session = await self.host.sessions.create("p")
        scope = {"session_id": session["id"], "project_id": "p"}
        board = next(b["id"] for b in (await self.host.boards.list(**scope))["items"] if b["scope"] == "session")
        async with self.connected():
            async def recipient(op="host.status", **params):
                result = await self.call(op, params, consumer="conversation-b")
                self.assertFalse(result.isError)
                return value(result)

            await self.call("members.join", scope)
            member = await recipient("members.join", **scope)
            self.assertNotIn("unread_mentions", member)
            sent = []
            for i in range(4):
                sent.append(value(await self.call("messages.send", {"spec": {
                    "board_id": board, "external_mentions": [member["id"]], "idempotency_key": str(i),
                    "content": "Private message body " + str(i)}})))
            self.assertNotIn("unread_mentions", value(await self.call("host.status", {})))
            self.assertNotIn("unread_mentions", value(await self.call("host.status", {}, consumer="unregistered")))
            summary = (await recipient())["unread_mentions"]
            self.assertEqual(summary, {"count": 4, "recent": [
                {**scope, "board_id": board, "sender": row["source"]["name"], "position": row["position"]}
                for row in reversed(sent[1:])]})
            self.assertEqual((await recipient("members.inbox", **scope))["unread_mentions"], summary)
            limit = self.host.results.inline_bytes
            self.host.results.inline_bytes = 200
            compact = await recipient("messages.list", project_id="p", board_id=board)
            self.assertIn("result_ref", compact)
            self.assertEqual(compact["unread_mentions"], summary)
            self.host.results.inline_bytes = limit
            reply = await recipient("messages.send", spec={"board_id": board, "content": "Acknowledged",
                "reply_to": sent[-1]["id"], "idempotency_key": "ack"})
            self.assertEqual(reply["unread_mentions"]["count"], 3)
            self.assertEqual((await recipient())["unread_mentions"]["recent"][0]["position"], sent[-2]["position"])
            marked = await recipient("members.mark_read", position=sent[-2]["position"], **scope)
            self.assertNotIn("unread_mentions", marked)
            self.assertNotIn("unread_mentions", await recipient())
            await self.call("messages.send", {"spec": {"board_id": board, "content": "Follow up",
                "external_mentions": [member["id"]], "idempotency_key": "next"}})
            self.assertIn("unread_mentions", await recipient())
            self.assertNotIn("unread_mentions", await recipient("members.leave", **scope))
            self.assertNotIn("unread_mentions", await recipient())

    async def test_application_management_schema_and_business_scope_share_the_control_boundary(self):
        from oea import AgentDefinition, ApplicationBinding
        from oea.contracts.applications import ApplicationRun, ConversationCreate
        await self.host.projects.create("Example", project_id="p")
        await self.host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p"))
        async with self.connected():
            guide = value(await self.client.call_tool("platform_guide", {"consumer_id": "conversation-a", "area": "applications", "action": "bind"}))
            self.assertIn("ApplicationBinding", guide["parameters_schema"]["$defs"])
            created = value(await self.call("applications.create", {"name": "Example"}))
            binding = value(await self.call("applications.bind", {"binding": ApplicationBinding(app_id=created["application"]["id"], project_id="p", agent_id="worker").model_dump(mode="json")}))
            conversation = await self.host.oap.create_conversation(created["application"]["id"], ConversationCreate(binding_id=binding["id"]), "conversation")
            run = await self.host.oap.submit(created["application"]["id"], conversation["id"], ApplicationRun(input="Application-owned input"), "work")
            denied = await self.call("runs.get", {"run_id": run.id})
            self.assertTrue(denied.isError)
            self.assertIn("PERMISSION_DENIED", "".join(item.text for item in denied.content if item.type == "text"))
            self.assertEqual(value(await self.call("sessions.list", {"project_id": "p"}))["items"], [])

    async def test_architecture_large_draft_reference_and_shared_revision(self):
        from oea.orchestration.architecture_templates import react
        await self.host.projects.create("Example", project_id="p")
        graph = react().model_dump(mode="json")
        graph["metadata"] = {"source_notes": "Generic source annotation. " * 1000}
        async with self.connected():
            created = value(await self.call("architectures.create", {"definition": {"id": "draft", "project_id": "p", "name": "Draft"}, "draft": graph}))
            self.assertIn("result_ref", created)
            selected = value(await self.call("results.read", {"result_ref": created["result_ref"], "project_id": "p", "json_pointer": "/revision"}))
            self.assertEqual(selected["value"], 1)
            validated = value(await self.call("architectures.validate", {"architecture_id": "draft", "project_id": "p", "expected_revision": 1}))
            self.assertTrue(validated["valid"])
            published = value(await self.call("architectures.publish", {"architecture_id": "draft", "project_id": "p", "expected_revision": 1}))
            self.assertEqual(published["version"], 1)
            immutable = value(await self.call("architectures.get", {"architecture_id": "draft", "project_id": "p", "version": 1}))
            exported = value(await self.call("architectures.export", {"architecture_id": "draft", "project_id": "p"}))
            saved = await self.host.architectures.get("draft", "p")
            await self.host.architectures.save("draft", "p", 1, {**saved["draft"], "max_steps": 300})
            stale = await self.call("results.read", {"result_ref": created["result_ref"], "project_id": "p", "json_pointer": "/revision"})
            self.assertTrue(stale.isError)
            self.assertIn("SOURCE_VERSION_CHANGED", "".join(item.text for item in stale.content if item.type == "text"))
            retained = value(await self.call("results.read", {"result_ref": immutable["result_ref"], "project_id": "p", "json_pointer": "/revision"}))
            self.assertEqual(retained["value"], 1)
            stale_export = await self.call("results.read", {"result_ref": exported["result_ref"], "project_id": "p", "json_pointer": "/source"})
            self.assertTrue(stale_export.isError)

    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-mcp-")
        self.root = Path(self.temporary.name)
        self.host = await Host(self.root / "state").__aenter__()
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.bind(("127.0.0.1", 0))
        port = self.socket.getsockname()[1]
        app = create_app(host=self.host, client_url="http://127.0.0.1:" + str(port))
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, proxy_headers=False, timeout_graceful_shutdown=2))
        self.serving = asyncio.create_task(self.server.serve(sockets=[self.socket]))
        async with asyncio.timeout(10):
            while not self.server.started:
                if self.serving.done():
                    await self.serving
                await asyncio.sleep(0.01)
        self.errlog = (self.root / "mcp-stderr.log").open("w", encoding="utf-8")
        environment = {"PYTHONPATH": str(Path(oea.__file__).resolve().parent.parent), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
                       "TEMP": os.environ["TEMP"], "TMP": os.environ["TMP"]}
        self.parameters = StdioServerParameters(command=sys.executable, args=["-B", "-m", "oea", "mcp", "--data-dir", str(self.host.root)], env=environment)

    @asynccontextmanager
    async def connected(self):
        # AnyIO cancel scopes must enter and exit in the same test task.
        async with AsyncExitStack() as stack:
            read, write = await stack.enter_async_context(stdio_client(self.parameters, errlog=self.errlog))
            self.client = await stack.enter_async_context(ClientSession(read, write, client_info=types.Implementation(name="example-agent", version="1")))
            await self.client.initialize()
            yield

    async def asyncTearDown(self):
        self.errlog.close()
        self.server.should_exit = True
        await asyncio.wait_for(self.serving, 10)
        await self.host.aclose()
        self.temporary.cleanup()

    async def call(self, operation, params, consumer="conversation-a"):
        return await self.client.call_tool("platform_call", {"consumer_id": consumer, "operation": operation, "params": params})

    async def test_exactly_two_tools_and_guide_uses_the_actual_operation_schema(self):
        async with self.connected():
            await self.check_discovery()

    async def test_both_native_plugin_manifests_connect_to_the_existing_host(self):
        from oea import __version__
        from oea.interfaces.clients import install_integration
        home = self.root / "plugin-home"
        data = home / "data"
        data.mkdir(parents=True)
        for name in ("client.json", "client-token"):
            (data / name).write_bytes((self.host.root / name).read_bytes())
        for client in ("codex", "antigravity"):
            with self.subTest(client=client):
                from unittest.mock import patch
                profile = self.root / "client-profile"
                with patch("pathlib.Path.home", return_value=profile), patch.dict(os.environ, {"OEA_HOME": str(home), "CODEX_HOME": str(profile / ".codex")}):
                    package = install_integration(client, data_dir=self.host.root)
                config_name = "mcp.json" if client == "codex" else "mcp_config.json"
                server = json.loads((Path(package["plugin_path"]) / config_name).read_text(encoding="utf-8"))["mcpServers"]["oea"]
                self.parameters.command = server["command"]
                if not Path(self.parameters.command).is_absolute():
                    self.parameters.command = shutil.which(self.parameters.command, path=server.get("env", {}).get("PATH"))
                    self.assertIsNotNone(self.parameters.command, "Declared MCP command must exist in its configured PATH")
                self.parameters.args = server["args"]
                self.parameters.env.update(server.get("env", {}), OEA_HOME=str(home))
                async with self.connected():
                    tools = await self.client.list_tools()
                    self.assertEqual({item.name for item in tools.tools}, {"platform_guide", "platform_call"})
                    status = value(await self.call("host.status", {}))
                    self.assertEqual(status["version"], __version__)
                    self.assertEqual(status["active_executions"], 0)

    async def test_invalid_fields_match_local_registry_through_stdio_and_http(self):
        cases = [("results.read", {"result_ref": "missing", "limit": 0}),
                 ("results.read", {"result_ref": "missing", "json_pointer": "/" * 513}),
                 ("runs.resume", {"run_id": "missing", "idempotency_key": "resume", "execution_limits": {"max_steps": 100001}})]
        async with self.connected():
            for operation, params in cases:
                with self.subTest(operation=operation, field=next(reversed(params))):
                    result = await self.call(operation, params)
                    self.assertTrue(result.isError)
                    text = "".join(item.text for item in result.content if item.type == "text")
                    transported = json.loads(text[text.index('{"error"'):])["error"]
                    with self.assertRaises(RuntimeFault) as caught:
                        await self.host.registry.call(operation, params)
                    self.assertEqual(transported["details"]["errors"], caught.exception.details["errors"])
                    self.assertEqual(transported["stage"], "operation.validate")

    async def test_default_mcp_home_connects_to_existing_host_without_a_directory_argument(self):
        # The isolated home supplies the same metadata as the explicitly selected host.
        home = self.root / "standard-home"
        data = home / "data"
        data.mkdir(parents=True)
        for name in ("client.json", "client-token"):
            (data / name).write_bytes((self.host.root / name).read_bytes())
        self.parameters.args = ["-B", "-m", "oea", "mcp"]
        self.parameters.env["OEA_HOME"] = str(home)
        async with self.connected():
            result = value(await self.call("host.status", {}))
            self.assertIn("version", result)
        self.assertFalse((data / "oea.sqlite").exists())

    async def test_external_mcp_can_remove_all_three_registrations_without_starting_business_tools(self):
        from oea import AgentDefinition, MCPServer, SkillSource
        await self.host.projects.create("Project", project_id="p")
        await self.host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p"))
        await self.host.mcp.save(MCPServer(id="service", command=("not-installed",)))
        source = self.root / "skill"
        source.mkdir()
        (source / "SKILL.md").write_text("Read original evidence.", encoding="utf-8")
        await self.host.skills.register(SkillSource(id="guide", path=source, project_id="p"))
        (source / "SKILL.md").unlink()
        source.rmdir()
        async with self.connected():
            for area, key, identity, scoped in (("agents", "agent_id", "worker", True), ("mcp", "server_id", "service", False), ("skills", "skill_id", "guide", True)):
                guide = await self.client.call_tool("platform_guide", {"consumer_id": "deletion", "area": area, "action": "remove"})
                self.assertFalse(guide.isError)
                params = {key: identity, "expected_revision": 1}
                if scoped:
                    params["project_id"] = "p"
                if area == "agents":
                    direct = await self.call("agents.remove", params, consumer="deletion")
                    self.assertTrue(direct.isError)
                    self.assertIn("AGENT_NOT_ARCHIVED", direct.content[0].text)
                    archived = value(await self.call("agents.set_archived", {**params, "archived": True}, consumer="deletion"))
                    self.assertTrue(archived["archived"])
                    params["expected_revision"] = archived["revision"]
                result = await self.call(area + ".remove", params, consumer="deletion")
                self.assertFalse(result.isError)
                active = value(await self.call(area + ".list", {"project_id": "p"} if scoped else {}, consumer="deletion"))["items"]
                if scoped:
                    self.assertEqual([row for row in active if row["definition"]["project_id"] == "p"], [])
                else:
                    self.assertEqual(active, [])
        self.assertEqual(self.host.mcp.connections, {})

    async def test_session_trash_uses_shared_discovery_and_requires_no_name(self):
        await self.host.projects.create("Project", project_id="p")
        session = await self.host.sessions.create("p", "Work")
        params = {"project_id": "p", "session_id": session["id"]}
        async with self.connected():
            for area, action in (("agents", "set_archived"), ("sessions", "delete")):
                guide = value(await self.client.call_tool("platform_guide", {
                    "consumer_id": "trash", "area": area, "action": action}))
                self.assertFalse(guide["read_only"])
                self.assertEqual(guide["parameters_schema"], self.host.registry.describe(area + "." + action)["parameters_schema"])
            self.assertTrue((await self.call("sessions.delete", params, consumer="trash")).isError)
            await self.call("sessions.set_archived", {**params, "archived": True}, consumer="trash")
            deleted = value(await self.call("sessions.delete", params, consumer="trash"))
            self.assertTrue(deleted["deleted"])
            self.assertEqual((await self.host.sessions.list("p", archived=True))["items"], [])

    async def check_discovery(self):
        catalog = await self.client.list_tools()
        self.assertEqual({tool.name for tool in catalog.tools}, {"platform_guide", "platform_call"})
        self.assertTrue(all("ctx" not in tool.inputSchema.get("properties", {}) for tool in catalog.tools))
        result = await self.client.call_tool("platform_guide", {"consumer_id": "conversation-a", "area": "runs", "action": "submit"})
        self.assertFalse(result.isError)
        guide = value(result)
        if "result_ref" in guide:
            selected = await self.call("results.read", {"result_ref": guide["result_ref"], "project_id": guide["project_id"], "json_pointer": "/name"})
            self.assertEqual(value(selected)["value"], "runs.submit")
        else:
            self.assertEqual(guide["name"], "runs.submit")
            self.assertEqual(guide["parameters_schema"], self.host.registry.describe("runs.submit")["parameters_schema"])
        unavailable = await self.call("resources.force_release", {})
        self.assertTrue(unavailable.isError)
        self.assertIn("METHOD_NOT_FOUND", "".join(item.text for item in unavailable.content if item.type == "text"))
        text = "".join(item.text for item in unavailable.content if item.type == "text")
        transported = json.loads(text[text.index('{"error"'):])["error"]
        with self.assertRaises(RuntimeFault) as local_error:
            await self.host.registry.call("resources.force_release", {})
        self.assertEqual(transported["diagnostic"], local_error.exception.as_dict()["diagnostic"])

    async def test_message_source_uses_the_connected_client_name(self):
        from oea import AgentDefinition
        await self.host.projects.create("Project", project_id="p")
        await self.host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p"))
        session = await self.host.sessions.create("p")
        instance = await self.host.instances.create(session["id"], "worker", name="one")
        async with self.connected():
            boards = value(await self.call("boards.list", {"project_id": "p", "session_id": session["id"]}))
            await self.call("members.join", {"project_id": "p", "session_id": session["id"]})
            message = value(await self.call("messages.send", {"spec": {"board_id": boards["items"][0]["id"], "mentions": [instance["id"]], "content": "Information", "idempotency_key": "message"}}))
        self.assertEqual(message["source"]["kind"], "external")
        self.assertEqual(message["source"]["name"], "example-agent")

    async def test_large_write_reply_is_read_by_reference_without_repeating_the_write(self):
        async with self.connected():
            await self.check_references()

    async def check_references(self):
        created = await self.call("projects.create", {"name": "Project", "project_id": "p"})
        self.assertFalse(created.isError)
        definition = {"id": "review", "name": "Review", "project_id": "p", "instructions": {"agent_md": "Bounded public guidance. " * 1800}}
        saved = await self.call("agents.save", {"definition": definition, "expected_revision": 0})
        self.assertFalse(saved.isError)
        reference = value(saved)
        self.assertIn("result_ref", reference)
        read = await self.call("results.read", {"result_ref": reference["result_ref"], "project_id": "p", "json_pointer": "/definition/id"})
        self.assertFalse(read.isError)
        self.assertEqual(value(read)["value"], "review")
        revision = await self.host.agents.get("review")
        self.assertEqual(revision["revision"], 1)
        denied = await self.call("results.read", {"result_ref": reference["result_ref"], "project_id": "p", "json_pointer": "/definition/id"}, consumer="conversation-b")
        self.assertTrue(denied.isError)
        denied = await self.call("results.read", {"result_ref": reference["result_ref"], "project_id": "other", "json_pointer": "/definition/id"})
        self.assertTrue(denied.isError)
        text = await self.call("results.read", {"result_ref": reference["result_ref"], "project_id": "p", "json_pointer": "/definition/instructions/agent_md", "limit": 128})
        self.assertIsNotNone(value(text)["next_offset"])
        changed = revision["definition"]
        changed["description"] = "A new configuration revision"
        await self.host.agents.save(changed, expected_revision=1)
        stale = await self.call("results.read", {"result_ref": reference["result_ref"], "project_id": "p", "json_pointer": "/definition/id"})
        self.assertTrue(stale.isError)
        self.assertIn("SOURCE_VERSION_CHANGED", "".join(item.text for item in stale.content if item.type == "text"))
        self.assertEqual((await self.host.agents.get("review"))["revision"], 2)
