"""Hermes terminal handles, ACP option readback and workspace ownership."""

import asyncio
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from oea import RuntimeFault
from scripts.build_agent_plugins import build_provider
from test_optional_agent_plugins import load_entry


def page(state, text="", offset=0, *, size=None, code=0):
    end = offset + len(text.encode())
    return {"state": state, "command_session_id": "session", "stdout": text, "stderr": "",
            "stdout_next_offset": end, "stderr_next_offset": 0, "process_stopped": state == "exited",
            "exit_code": code if state == "exited" else None,
            "output_refs": [{"stream": "stdout", "saved_bytes": size if size is not None else end},
                            {"stream": "stderr", "saved_bytes": 0}]}


class HermesWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        build_provider("hermes", root)
        with ZipFile(next(root.glob("provider-hermes-*.zip"))) as archive:
            archive.extractall(root / "installed")
        cls.plugin = load_entry(root / "installed" / "provider.py", "hermes_workspace")
        cls.engine = load_entry(root / "installed" / "engine.py", "hermes_engine")
        cls.terminal = cls.plugin.terminal

    def setUp(self):
        self.env = dict(project_dir="/project", work_dir="/work", temp_dir=None,
                        path_separator="/", shell=["/bin/sh", "-c"], commands=True, write=True)

    def test_sdk_profile_has_only_the_bound_extension_and_disables_automatic_installs(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "process"
        with patch.dict(os.environ, OPENAI_API_KEY="not-for-bootstrap", PYTHONPATH="unrelated",
                        HERMES_HOME="outside", HERMES_DISABLE_LAZY_INSTALLS="0"):
            launch = self.plugin.isolated_profile(directory)
        self.assertEqual(launch["HERMES_HOME"], str(directory))
        self.assertEqual(launch["HERMES_DISABLE_LAZY_INSTALLS"], "1")
        self.assertFalse({"OPENAI_API_KEY", "PYTHONPATH"} & launch.keys())
        settings = json.loads((directory / "config.yaml").read_text(encoding="utf-8"))
        self.assertEqual(settings["plugins"]["enabled"], ["oea-project"])
        self.assertFalse(settings["security"]["allow_lazy_installs"])
        self.assertFalse(settings["auxiliary"]["title_generation"]["enabled"])
        self.assertEqual([p.name for p in (directory / "plugins").iterdir()], ["oea-project"])

    def test_child_requires_exact_native_parent_model_and_leaf_tools(self):
        access = dict(model="example", provider="custom", api_mode="chat_completions",
                      base_url="https://model.invalid/v1", api_key="synthetic")
        parent = SimpleNamespace(session_id="main", **access)
        engine = SimpleNamespace(agent=parent, session="main", group="group", work_names={"edit_file"})
        handle = SimpleNamespace(parent_session_id="main", depth=1, role="leaf")
        original = dict(access, session_id="child", valid_tool_names=engine.work_names,
                        _delegate_parent_ref=lambda: parent, skip_context_files=True,
                        _memory_store=None, _memory_manager=None)

        def permitted(**changes):
            return self.engine.Engine.permits_child(engine, parent, SimpleNamespace(**(original | changes)), handle)

        self.assertTrue(permitted())
        for extra in ("terminal", "reply_to_group", self.engine.DELEGATE):
            with self.subTest(unexpected=extra):
                self.assertFalse(permitted(valid_tool_names=engine.work_names | {extra}))
                call = SimpleNamespace(function=SimpleNamespace(name=extra))
                with self.assertRaises(ValueError):
                    self.engine.check_calls(SimpleNamespace(tool_calls=[call]), engine.work_names)
        self.assertFalse(permitted(_delegate_parent_ref=lambda: SimpleNamespace(**access)))
        self.assertFalse(permitted(api_key="changed"))
        self.assertFalse(permitted(base_url="https://other.invalid/v1"))
        self.assertFalse(permitted(session_id="main"))
        self.assertFalse(permitted(session_id="group"))
        self.assertFalse(permitted(skip_context_files=False))
        handle.depth = 2
        self.assertFalse(permitted())

    async def test_incompatible_and_duplicate_web_tools_keep_their_service_bindings(self):
        def tool(server, name, key, spec):
            return dict(name=f"{server}__{name}", id="bound_" + server, upstream_name=name,
                        description=server, input_schema={"type": "object", "properties": {key: spec},
                                                          "required": [key]})

        text = {"type": "string"}
        search = tool("one", "web_search", "query", text)
        extract = tool("pages", "web_extract", "urls", {"type": "array", "items": text})
        env = dict(self.env, network="allow", tools=[search, extract])
        self.assertFalse(self.plugin.web_names(dict(env, network="deny")))
        self.assertFalse(self.plugin.web_names(dict(env, write=False)))
        env["tools"] = [search, tool("two", "web_search", "query", text),
                        tool("other", "web_extract", "url", text)]
        upstream = {"content": [{"type": "text", "text": "unavailable"}], "isError": True}
        call = AsyncMock(return_value={"state": "completed", "result": upstream, "error": None})
        tools = self.plugin.WorkspaceTools(env, call, preferred=self.plugin.web_names(env))
        self.assertEqual(set(tools.tools), {"one__web_search", "two__web_search", "other__web_extract"})
        for name in ("web_search", "web_extract"):
            with self.assertRaises(RuntimeFault):
                await tools.call(name, {}, "unavailable")
        call.assert_not_awaited()
        result = await tools.call("other__web_extract", {"url": "example"}, "selected")
        self.assertEqual(result, upstream)
        self.assertEqual(call.await_args.kwargs["tool"], "bound_other")

    async def test_mismatched_sdk_cannot_receive_credentials_or_discover_project_data(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        executable = directory / ("hermes.exe" if os.name == "nt" else "hermes")
        client = self.plugin.Provider(project="p", provider="hermes", directory=directory,
                                      emit=AsyncMock(), executable=(str(executable),))
        client.projected = True
        client.workspace_call = AsyncMock()
        self.addAsyncCleanup(client.close)
        rpc = AsyncMock()
        rpc.request.return_value = {"build": "other"}
        with patch.object(self.plugin, "HermesConnection", return_value=rpc), \
                patch.dict(os.environ, OPENAI_API_KEY="not-for-bootstrap"), self.assertRaises(RuntimeFault):
            await client.bind_workspace(dict(self.env, os="Linux", network="deny", tools=[]))
        rpc.request.assert_awaited_once_with("version", {})
        self.assertNotIn("OPENAI_API_KEY", rpc.open.await_args.kwargs["env"])
        self.assertNotIn("OEA_HERMES_SOURCE", rpc.open.await_args.kwargs["env"])
        client.workspace_call.assert_not_awaited()

    async def test_terminal_stream_uses_project_paths_and_byte_cursors(self):
        calls = []
        first = "行"
        output = first + "done"
        pages = iter([page("running", first), page("exited", "do", 3, size=7, code=2),
                      page("exited", "ne", 5, code=2)])

        async def invoke(action, **params):
            self.assertEqual(action, "invoke")
            calls.append(params)
            return next(pages)

        scripts = self.terminal.ProjectScripts(self.env, invoke, "step")
        request = SimpleNamespace(script="example", login=False, timeout=12, stdin="in")
        proc = await asyncio.to_thread(scripts.start, request)
        self.assertEqual(await asyncio.to_thread(proc.stdout.read), output)
        self.assertEqual(await asyncio.to_thread(proc.wait), 2)
        self.assertEqual([c["tool"] for c in calls], ["exec_command", "write_stdin", "write_stdin"])
        self.assertEqual(calls[0]["arguments"]["cwd"], "/project")
        self.assertEqual(calls[0]["arguments"]["argv"], ["/bin/bash", "-c", "example"])
        self.assertEqual(calls[1]["arguments"]["chars"], "in")
        self.assertTrue(calls[1]["arguments"]["close_stdin"])
        self.assertNotIn("chars", calls[2]["arguments"])
        self.assertEqual([c["arguments"]["stdout_offset"] for c in calls[1:]], [3, 5])
        self.assertEqual(len({c["action_id"] for c in calls}), 3)

    async def test_cancel_during_a_pending_read_waits_for_the_owned_command(self):
        entered, ended = asyncio.Event(), asyncio.Event()
        async def callback(action, *, tool, arguments, action_id):
            if tool == "exec_command":
                return page("running")
            self.assertEqual(arguments["command_session_id"], "session")
            if arguments.get("terminate"):
                ended.set()
            else:
                entered.set()
                await ended.wait()
            return page("exited", code=-1)

        scripts = self.terminal.ProjectScripts(self.env, callback, "cancel")
        proc = await asyncio.to_thread(scripts.launch, scripts.cwd, 10, None, command="example")
        await asyncio.wait_for(entered.wait(), 2)
        self.assertIsNone(proc.poll())
        await asyncio.to_thread(scripts.close)
        self.assertEqual(await asyncio.to_thread(proc.wait, 2), -1)
        with self.assertRaises(RuntimeFault):
            await asyncio.to_thread(scripts.launch, scripts.cwd, 10, None, command="again")

    async def test_unconfirmed_start_cannot_be_repeated_by_a_native_retry(self):
        callback = AsyncMock(side_effect=RuntimeFault("UNCERTAIN", "Unknown outcome"))
        scripts = self.terminal.ProjectScripts(self.env, callback, "action")
        for _ in range(2):
            with self.assertRaises(RuntimeFault):
                await asyncio.to_thread(scripts.launch, scripts.cwd, 3, None, command="test")
        self.assertEqual(callback.await_count, 1)

    async def test_windows_shell_has_no_local_or_bash_fallback(self):
        windows = dict(self.env, path_separator="\\", shell=["pwsh.exe", "-Command"],
                       work_dir="D:/work", project_dir="D:/workspace")
        callback = AsyncMock(return_value=page("exited", "ok"))
        scripts = self.terminal.ProjectScripts(windows, callback, "ps")
        shell = self.terminal.PowerShellTerminal(scripts, 10)
        self.assertEqual((await asyncio.to_thread(shell.execute, "Get-Location", cwd="sub"))["output"], "ok")
        self.assertEqual(callback.await_args.kwargs["arguments"]["cwd"], r"D:\workspace\sub")
        with self.assertRaises(RuntimeFault):
            scripts.start(SimpleNamespace(script="bash"))
        with self.assertRaises(RuntimeFault):
            self.terminal.ProjectScripts(dict(windows, shell=["bash.exe"]), callback, "other")
        with self.assertRaises(RuntimeFault):
            self.terminal.ProjectScripts(dict(windows, commands=False), callback, "denied")
        callback.assert_awaited_once()

    def test_setting_readback_requires_the_same_session_and_cannot_expand_the_grant(self):
        thread = SimpleNamespace(id="chat", read_only=False)
        view = self.plugin.HermesWorkspace(AsyncMock(), dict(self.env, write=False), write=True, confirm=True)
        with self.assertRaises(RuntimeFault) as wrong_session:
            view.update(thread, {"sessionId": "other", "configOptions": []})
        self.assertEqual(wrong_session.exception.code, "LOGIN_CHANGED")
        reply = {"sessionId": thread.id, "configOptions": [{
            "id": "permission", "type": "select", "currentValue": "workspace-write",
            "name": "Workspace permissions", "inherited": False,
            "options": [{"value": value, "name": value} for value in ("read-only", "workspace-write")]}]}
        with self.assertRaises(RuntimeFault) as escalation:
            view.update(thread, reply)
        self.assertEqual(escalation.exception.code, "PERMISSION_DENIED")
        self.assertFalse(view.write)

    async def test_native_edit_review_is_independent_of_command_approval_and_permission(self):
        thread = SimpleNamespace(id="chat", loaded=True, read_only=False, running=False)
        view = self.plugin.HermesWorkspace(AsyncMock(), self.env, write=True, confirm=True)
        def response(value):
            return {"configOptions": [{"id": "edit_approval_policy", "name": "Edits", "type": "select",
                                        "currentValue": value, "options": [
                                            {"name": name, "value": name} for name in ("ask", "workspace_session")]}]}
        rpc = SimpleNamespace(request=AsyncMock(side_effect=[response("workspace_session"), response("ask"),
                                                            response("ask")]))
        view.update(thread, response("ask"))
        changed = await view.configure(rpc, thread, {"edit_approval_policy": "workspace_session"})
        self.assertEqual((changed["write"], changed["confirm"]), (True, True))
        self.assertFalse(changed["options"][0]["inherited"])
        restored = await view.configure(rpc, thread, {"edit_approval_policy": None})
        self.assertTrue(restored["options"][0]["inherited"])
        self.assertEqual(rpc.request.await_args.args[1], dict(sessionId="chat", configId="edit_approval_policy", value="ask"))
        with self.assertRaises(RuntimeFault):
            await view.configure(rpc, thread, {"edit_approval_policy": "workspace_session"})
        with self.assertRaises(RuntimeFault):
            await view.configure(rpc, thread, {"permission": "write"})

    async def test_unverified_gateway_rejected_and_resume_never_resolves_project_paths_here(self):
        client = self.plugin.Provider(project="p", provider="hermes", directory=Path.cwd(),
                                      emit=AsyncMock(), executable=())
        self.addAsyncCleanup(client.close)
        client.projected = True
        with self.assertRaises(RuntimeFault) as failure:
            await client.bind_workspace(self.env)
        self.assertEqual(failure.exception.code, "PROVIDER_UNSUPPORTED")
        self.assertIsNone(client.rpc)
        client.workspace_client = self.plugin.HermesWorkspace(AsyncMock(), self.env, write=False, confirm=True)
        client.workspace_tasks = set()
        client.capabilities = {"loadSession": True, "sessionCapabilities": {"list": {}}}
        rows = [{"sessionId": "known", "cwd": "/project"}, {"sessionId": "wrong", "cwd": "/other"}]
        with patch.object(client, "rpc", SimpleNamespace(request=AsyncMock(return_value={"sessions": rows}))), \
                patch.object(client, "empty_session", side_effect=AssertionError), \
                patch.object(Path, "resolve", side_effect=AssertionError):
            await client.check_session("known")
            for name in ("wrong", "missing"):
                with self.assertRaises(RuntimeFault):
                    await client.check_session(name)
