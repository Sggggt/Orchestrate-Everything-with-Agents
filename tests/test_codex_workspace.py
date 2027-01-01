"""Exec Server must use the project's shell and paths across operating systems."""

import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from oea.budgets.metering import account_key
from oea.contracts.errors import RuntimeFault
from oea.plugins.providers.catalog import BUNDLED_ROOTS
from test_optional_agent_plugins import load_entry


class CodexWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_changed_login_metadata_requires_a_new_native_probe(self):
        module = load_entry(BUNDLED_ROOTS["codex"] / "adapter/profile.py", "test_codex_login_watch")
        response = {"account": {"type": "chatgpt"}, "userId": "member",
                    "workspaceRouting": {"chatgptAccountId": "workspace"}, "requiresOpenaiAuth": True}
        client = SimpleNamespace(owner_home="owner", model_provider="openai", source_identity=module.login_identity(response),
                                 login_revisions={"owner": 1})
        with patch.object(module, "login_revision", side_effect=[1, 2, 2, 3]), \
                patch.object(module, "source_login", AsyncMock(return_value=response)) as probe:
            await module.confirm_login(client)
            probe.assert_not_called()
            await module.confirm_login(client)
            await module.confirm_login(client)
            probe.assert_awaited_once_with(client, "openai", "owner")
            response["userId"] = "someone-else"
            with self.assertRaises(RuntimeFault) as changed:
                await module.confirm_login(client)
            self.assertEqual(changed.exception.code, "LOGIN_CHANGED")

    async def test_native_login_events_and_limits_remain_with_the_verified_subscription(self):
        package = load_entry(BUNDLED_ROOTS["codex"] / "provider.py", "test_codex_account")
        emitted = []
        response = {"account": {"type": "chatgpt"}, "userId": "member",
                    "workspaceRouting": {"chatgptAccountId": "personal"}, "requiresOpenaiAuth": True}
        requests = []

        async def request(method, params):
            requests.append((method, params))
            if method == "account/read":
                return response
            if method == "account/rateLimits/read":
                return {"rateLimits": {"limitId": "default"}, "rateLimitsByLimitId": {
                    "default": {"primary": {"usedPercent": 7}}, "extra": {"secondary": {"usedPercent": 10}}}}
            self.fail(method)

        async def emit(event):
            emitted.append(event)

        client = package.Provider(project="p", provider="codex", directory=None, emit=emit, executable=())
        client.executor = object()
        client.rpc = SimpleNamespace(request=request)
        client.source_identity = package.login_identity(response)
        await client.read_login(client.rpc)
        self.assertEqual(requests[0], ("account/read", {"refreshToken": False}))
        self.assertEqual([event["limits"]["limitId"] for event in emitted], ["default", "extra"])
        self.assertEqual({event["account"] for event in emitted}, {account_key("codex", response)})
        self.assertNotIn("member", str(emitted))
        self.assertNotIn("personal", str(emitted))
        emitted.clear()
        response["workspaceRouting"] = {"chatgptAccountId": "other"}
        await client.receive({"method": "account/updated", "params": {"authMode": "chatgpt"}})
        await client.refresh
        self.assertNotEqual(client.login, client.account)
        await client.report_limits({"rateLimits": {"limitId": "other"}})
        self.assertEqual(emitted, [{"kind": "provider.usage", "account": ""}])
        response["account"] = {"type": "apiKey"}
        with self.assertRaisesRegex(RuntimeFault, "changed"):
            await client.read_login(client.rpc)
        self.assertEqual(sum(method == "account/rateLimits/read" for method, _ in requests), 1)

    async def test_project_mcp_is_private_and_bound_to_the_calling_turn(self):
        package = load_entry(BUNDLED_ROOTS["codex"] / "provider.py", "test_codex_mcp")
        thread = SimpleNamespace(running=True, stopping=False, turn="active")
        result = {"content": [{"type": "text", "text": "Missing item"}], "isError": True}
        callback = AsyncMock(return_value={"state": "completed", "result": result})
        client = SimpleNamespace(threads={"parent": thread}, closed=False, workspace_call=callback,
                                 delegation=SimpleNamespace(allows=AsyncMock(return_value=False)))
        tools = [{"name": "inventory__find", "id": "bound", "service": "inventory", "upstream_name": "find",
                  "description": "Find an item.", "input_schema": {"type": "object"}}]
        server = package.ProjectMCP(package.ExecServer(client, {"path_separator": "/", "tools": tools}))
        config, env = {}, {}
        await server.open(config, env)
        try:
            service = config["mcp_servers"]["inventory"]
            url = service["url"]
            token = env[service["bearer_token_env_var"]]
            self.assertNotIn(token, str(config))
            headers = {"Accept": "application/json, text/event-stream"}
            meta = {"threadId": "parent", "callId": "call",
                    "x-codex-turn-metadata": {"thread_id": "parent", "turn_id": "earlier"}}
            request = {"id": 1, "jsonrpc": "2.0", "method": "tools/call",
                       "params": {"name": "find", "arguments": {}, "_meta": meta}}
            async with httpx.AsyncClient(trust_env=False) as http:
                async def post(**extra):
                    return await http.post(url, headers={**headers, **extra}, json=request)
                self.assertEqual((await post()).status_code, 403)
                headers["Authorization"] = "Bearer " + token
                self.assertEqual((await post(Origin="https://localhost")).status_code, 403)
                self.assertTrue((await post()).json()["result"]["isError"])
                meta["x-codex-turn-metadata"]["turn_id"] = "active"
                meta["threadId"] = "child"
                self.assertTrue((await post()).json()["result"]["isError"])
                client.delegation.allows.assert_not_awaited()
                meta["x-codex-turn-metadata"]["thread_id"] = "child"
                self.assertTrue((await post()).json()["result"]["isError"])
                client.delegation.allows.assert_awaited_once_with("child", "active")
                callback.assert_not_awaited()
                client.delegation.allows.return_value = True
                self.assertEqual((await post()).json()["result"], result)
                callback.assert_awaited_once()
                self.assertEqual(callback.await_args.kwargs["tool"], "bound")
        finally:
            await server.close()
        async with httpx.AsyncClient(trust_env=False) as http:
            with self.assertRaises(httpx.ConnectError):
                await http.post(url)

    async def test_native_command_uses_the_selected_environment(self):
        package = load_entry(BUNDLED_ROOTS["codex"] / "provider.py", "test_codex_project")
        reply = {"command_session_id": "session", "state": "exited", "exit_code": 0,
                 "stdout": "done", "stderr": "", "output_refs": []}
        endpoint = SimpleNamespace(threads={"main": object()}, workspace_call=AsyncMock(return_value=reply))
        server = package.ExecServer(endpoint, {"os": "Linux", "shell": ["/bin/sh", "-c"], "tools": [],
            "project_dir": "/project", "path_separator": "/", "temp_dir": "/tmp", "work_dir": "/work"})
        try:
            command = "printf '%s' 'a b' | tee report"
            prefix = "try { [Console]::OutputEncoding=[System.Text.Encoding]::UTF8 } catch {}\n"
            socket = SimpleNamespace(send=AsyncMock())
            await server.dispatch(socket, "process/start", {
                "processId": "process", "metadata": {"threadId": "main", "toolCallId": "action"},
                "cwd": "file:///project/a%20b", "argv": [r"X:\Shell\powershell.exe", "-Command", prefix + command]
            }, 1)
            await asyncio.gather(*server.tasks)
            self.assertEqual(server.info()["platformOs"], "linux")
            endpoint.workspace_call.assert_awaited_once_with("invoke", action_id="process:action",
                tool="exec_command", arguments={"command": command, "cwd": "/project/a b", "tty": False, "yield_time_ms": 0})
            output = await server.dispatch(socket, "process/read", {"processId": "process", "afterSeq": 0}, 2)
            self.assertTrue(output["closed"])
            self.assertEqual(output["exitCode"], 0)
            self.assertEqual(len(output["chunks"]), 1)
        finally:
            await server.close()

    async def test_stream_wait_cursor_byte_limit_and_bounded_replay(self):
        module = load_entry(BUNDLED_ROOTS["codex"] / "adapter/workspace.py", "test_codex_stream")
        output = module.ProcessOutput()
        pending = asyncio.create_task(output.read({"waitMs": 1000}))
        await asyncio.sleep(0)
        self.assertFalse(pending.done())
        for _ in range(17):
            output.publish("output", {"stream": "stdout", "data": b"x" * 65536})
        self.assertEqual(len((await pending)["chunks"]), 16)
        page = await output.read({"afterSeq": 1, "maxBytes": 1024})
        self.assertEqual([chunk["seq"] for chunk in page["chunks"]], [2])
        self.assertEqual(page["nextSeq"], 3)
        output.publish("exited", {"exitCode": 17})
        output.publish("closed", {})
        final = await output.read({"afterSeq": 17, "waitMs": 1000})
        self.assertTrue(final["closed"])
        self.assertEqual((final["chunks"], final["exitCode"]), ([], 17))

    def test_posix_shell_and_direct_argv_are_distinct_on_windows(self):
        package = load_entry(BUNDLED_ROOTS["codex"] / "provider.py", "test_codex_windows")
        server = package.ExecServer(SimpleNamespace(workspace_call=AsyncMock()), {"path_separator": "\\", "tools": []})
        self.assertEqual(server.launch(["/bin/sh", "-lc", "Get-Location"]), {"command": "Get-Location"})
        direct = ["python", "-c", "print('text')"]
        self.assertEqual(server.launch(direct), {"argv": direct})
        self.assertEqual(server.decode("file:///X:/project/a%20b"), r"X:\project\a b")
