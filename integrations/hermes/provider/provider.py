"""Hermes Agent ACP with exact workspace validation before session/load."""
import asyncio
import ctypes
import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path, PurePosixPath, PureWindowsPath

import httpx

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.acp_workspace import ACPWorkspace, ACPWorkspaceProvider
from oea.plugins.providers.group_reply import DECLARATION, prompt as group_prompt
from oea.plugins.providers.transport import Connection
from oea.plugins.providers.workspace import WorkspaceTools, project_instructions
from .adapter.acp import ACP
from .terminal import ProjectScripts, terminal_provider


BUILD = "1.0.6"
PACKAGE = "NousResearch.HermesBundled_2026.8587.2368.0_x64__e60prshbsznhj"
# Official v1.1.1 source, which publishes Python package metadata 1.0.6.
SDK_MODULES = ("run_agent.py", "tools/registry.py", "agent/system_prompt.py", "agent/tool_executor.py",
               "agent/turn_tool_validation.py", "hermes_cli/main.py", "agent/subagent_lifecycle.py",
               "agent/subagents/spawn.py", "agent/subagents/child_run.py", "agent/subagents/toolsets.py",
               "agent/subagents/sessions.py", "agent/subagents/progress.py", "tools/memory_tool.py",
               "tools/memory_tool_store.py", "agent/agent_init.py")
SDK_DIGEST = "2d485adba21d4ec07674c51b3602c4a5a536bac1b0e2def62412b47943f74880"


class HermesConnection(Connection):
    """Only wake() marks the next prompt as eligible for a group reply."""
    mention = False

    async def begin(self, method, params, **kwargs):
        if method == "session/prompt" and self.mention:
            params = dict(params, mention=True)
        return await super().begin(method, params, **kwargs)


def verify_process(pid, executable, version):
    """Bind the process to the tested package or source installation before credential delivery."""
    require(version.get("build") == BUILD, "PROVIDER_UNSUPPORTED", "Hermes SDK version changed")
    if os.name != "nt":
        binary = executable.resolve(strict=True)
        source = binary.parents[2]
        require(binary.parent.name == "bin" and binary.parent.parent.name == "venv"
                and Path(f"/proc/{pid}/exe").samefile(binary.with_name("python"))
                and Path(version["source"]).resolve() == source / "run_agent.py",
                "PROVIDER_UNSUPPORTED", "Expected the installed Hermes virtual environment")
        digest = hashlib.sha256()
        for module in SDK_MODULES:
            digest.update((source / module).read_bytes())
        require(digest.hexdigest() == SDK_DIGEST, "PROVIDER_UNSUPPORTED", "The Hermes source build changed")
        return
    api = ctypes.WinDLL("kernel32")
    api.OpenProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(api.OpenProcess(0x1000, False, pid))
    require(process, "PROVIDER_UNSUPPORTED", "Cannot identify the Hermes process")
    try:
        size = ctypes.c_uint32(256)
        name = ctypes.create_unicode_buffer(size.value)
        require(api.GetPackageFullName(process, ctypes.byref(size), name) == 0 and name.value == PACKAGE,
                "PROVIDER_UNSUPPORTED", "The Hermes desktop package is not supported")
    finally:
        api.CloseHandle(process)


async def model_access():
    """The endpoint, credential and initial model come only from the program owner."""
    key, model = os.getenv("OPENAI_API_KEY"), os.getenv("HERMES_MODEL")
    require(key and model, "LOGIN_CHANGED", "Configure the Hermes model and API key on the running computer")
    endpoint = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    try:
        url = httpx.URL(endpoint)
        require(not url.userinfo and not url.query and not url.fragment and url.host and
                (url.scheme == "https" or url.scheme == "http" and url.host in {"127.0.0.1", "::1"}),
                "PROVIDER_UNSUPPORTED", "Invalid Hermes model endpoint")
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
            response = await client.get(endpoint + "/models", headers={"Authorization": "Bearer " + key})
            response.raise_for_status()
            entries = response.json()["data"]
            ids = [entry["id"] for entry in entries]
            efforts = {}
            for entry in entries:
                if entry.get("supports_reasoning") is False:
                    efforts[entry["id"]] = []
                elif isinstance(entry.get("reasoning_efforts"), list):
                    efforts[entry["id"]] = entry["reasoning_efforts"]
            vision = [entry["id"] for entry in entries if entry.get("supports_vision") is True
                      or "image" in (entry.get("input_modalities") or (entry.get("architecture") or {}).get("input_modalities") or [])]
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, TypeError, ValueError):
        raise RuntimeFault("LOGIN_CHANGED", "Unable to verify Hermes API access") from None
    require(model in ids and all(isinstance(item, str) and item for item in ids),
            "PROVIDER_UNSUPPORTED", "The selected Hermes model is unavailable")
    return {"model": model, "models": ids, "vision": vision, "efforts": efforts, "endpoint": endpoint, "key": key}


def web_names(environment):
    """Reserve native names only for selected services with Hermes' input shape."""
    if environment["network"] != "allow" or not environment["write"]:
        return set()
    names = set()
    for tool in environment["tools"]:
        name = tool.get("upstream_name")
        if not tool.get("id") or name not in ("web_search", "web_extract"):
            continue
        schema = tool["input_schema"]
        fields = schema.get("properties") or {}
        key, limit = ("query", "limit") if name == "web_search" else ("urls", "char_limit")
        if (schema.get("type") != "object" or not isinstance(fields, dict)
                or schema.get("required") != [key] or fields.keys() - {key, limit}):
            continue
        value = fields.get(key)
        if not isinstance(value, dict) or limit in fields and (
                not isinstance(fields[limit], dict) or fields[limit].get("type") != "integer"):
            continue
        if key == "query" and value.get("type") == "string":
            names.add(name)
        elif (key == "urls" and value.get("type") == "array" and isinstance(value.get("items"), dict)
              and value["items"].get("type") == "string"):
            names.add(name)
    return names


def isolated_profile(directory, *, web=False):
    """Keep the native memory store inside this one projection's private profile."""
    plugin = directory / "plugins" / "oea-project"
    plugin.mkdir(parents=True, exist_ok=True)
    require(not (directory / ".env").exists() and all(p == plugin for p in plugin.parent.iterdir()),
            "PROVIDER_UNSUPPORTED", "Unexpected launch settings or extensions in the session profile")
    shutil.copyfile(Path(__file__).with_name("engine.py"), plugin / "__init__.py")
    (plugin / "plugin.yaml").write_text("name: oea-project\nversion: 1.0.0\ndescription: Project runner\n",
                                        encoding="utf-8")
    config = {"security": {"allow_lazy_installs": False},
              "plugins": {"enabled": ["oea-project"]}, "tools": {"tool_search": {"enabled": "off"}},
              "memory": {"memory_enabled": True, "user_profile_enabled": False},
              "delegation": {"worktree_isolation": False, "max_spawn_depth": 1, "orchestrator_enabled": False},
              "auxiliary": {"title_generation": {"enabled": False}}, "agent": {"environment_probe": False}}
    if web:
        # Only this bundled extension runs in the isolated worker. No project
        # plugin code, personal profile or default web backend is enabled.
        config["plugins"]["entries"] = {"oea-project": {"granted_capabilities": ["tools.override"]}}
    (directory / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "LANG"}}
    env.update({k: str(directory) for k in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP",
                                            "HERMES_HOME")})
    return dict(env, HERMES_TELEMETRY_ENABLED="false", HERMES_DISABLE_LAZY_INSTALLS="1",
                PYTHONDONTWRITEBYTECODE="1")


class HermesWorkspace(ACPWorkspace):
    """The ACP edit picker is scoped to edits. It cannot grant shell access."""

    def __init__(self, callback, environment, *, write, confirm):
        super().__init__(callback, environment, write=write, confirm=confirm)
        self.write_grant = self.write

    def update(self, thread, response):
        require(response.get("sessionId", thread.id) == thread.id, "LOGIN_CHANGED", "Hermes session changed")
        super().update(thread, response)
        options = self.options[thread.id]
        for field in options.values():
            field["effect"] = "next_turn"
        for raw in response.get("configOptions") or ():
            key = raw["id"]
            if key in options and "inherited" in raw:
                options[key]["inherited"] = raw["inherited"]
                options[key]["editable"] &= len(options[key]["choices"]) > 1
            if key in ("permission", "review") and raw["type"] == "select":
                choices = [{"id": row["value"], "name": row["name"]} for row in raw["options"]]
                value = raw["currentValue"]
                if key == "permission":
                    allowed = {"read-only", "workspace-write"} if self.write_grant else {"read-only"}
                else:
                    allowed = {"ask", "never"} if self.write_grant or self.commands else {"ask"}
                require(value in allowed and {row["id"] for row in choices} == allowed,
                        "PERMISSION_DENIED", "Hermes session exceeds the project grant")
                if key == "permission":
                    self.write = value == "workspace-write"
                else:
                    self.confirm = value == "ask"
                options[key] = {"id": key, "name": raw["name"], "value": value, "choices": choices,
                                "effect": "immediate", "inherited": raw["inherited"],
                                "editable": len(choices) > 1 and not thread.read_only}
                continue
            if key != "edit_approval_policy" or raw["type"] != "select":
                continue
            value = raw["currentValue"]
            choices = [{"id": row["value"], "name": row["name"]} for row in raw["options"]
                       if row["value"] in {"ask", "workspace_session", "session"}]
            require(value in {row["id"] for row in choices},
                    "PROVIDER_UNSUPPORTED", "Unsupported Hermes edit review mode")
            initial = self.defaults.setdefault((thread.id, key), value)
            options[key] = {"id": key, "name": raw["name"], "value": value, "choices": choices,
                            "effect": "immediate", "inherited": initial == value,
                            "editable": self.write and not thread.read_only}


class Provider(ACPWorkspaceProvider, ACP):
    native_id_field = "session_id"
    restore_method = "session/load"
    workspace_type = HermesWorkspace
    project_tools = None

    def project_terminal(self, environment, invocation):
        """For a native tool worker with a bound project callback and invocation ID."""
        require(self.projected, "PERMISSION_DENIED", "An active project binding is required")
        return terminal_provider(ProjectScripts(environment, self.workspace_call, invocation))

    async def verify_workspace(self, environment):
        binary = "hermes.exe" if os.name == "nt" else "hermes"
        require(len(self.executable) == 1 and Path(self.executable[0]).name.lower() == binary
                and Path(self.executable[0]).is_absolute() and environment.get("os") in {"Windows", "Linux"}
                and environment.get("network") in {"allow", "deny"},
                "PROVIDER_UNSUPPORTED", "A supported Hermes installation is required")
        online = environment["network"] == "allow"
        require(not online or environment["commands"] or any(t.get("id") for t in environment["tools"]),
                "PROVIDER_UNSUPPORTED", "No network-capable project tools")
        preferred = web_names(environment)
        self.project_tools = WorkspaceTools({"tools": [*environment["tools"], DECLARATION]},
                                            self.workspace_call, preferred=preferred)
        overrides = sorted(preferred.intersection(self.project_tools.tools))
        home = self.directory / "profile"
        launch = isolated_profile(home, web=bool(overrides))
        self.rpc = HermesConnection(self.receive, self.disconnected, self.rpc_error, jsonrpc=True)
        await self.rpc.open(home, [*self.executable, "oea-project"], env=launch)
        version = await self.rpc.request("version", {})
        verify_process(self.rpc.process.pid, Path(self.executable[0]), version)
        access = await model_access()
        self.default_model = access["model"]
        context = await self.project_context(environment)
        result = await self.rpc.request("bind", dict(access, build=BUILD, state=str(self.directory),
                                                     write=environment["write"], commands=environment["commands"],
                                                     web=overrides,
                                                     context=context, tools=self.project_tools.declarations()))
        require(result.get("build") == BUILD and result["tools"] == list(self.project_tools.tools)
                and result.get("delegation") == "foreground",
                "PROVIDER_UNSUPPORTED", "Hermes tool registration changed")
        self.capabilities = {"promptCapabilities": {"image": True}, "loadSession": True}
        account = hashlib.sha256((access["endpoint"] + "\0" + access["key"]).encode()).hexdigest()
        return {"build": BUILD, "account": account, "write": environment["write"], "confirm": True,
                "routes": {"files": "project", "tools": "project", "instructions": "project",
                           "commands": "project" if environment["commands"] else "disabled",
                           "network": "project" if online else "disabled", "children": "project", "background": "disabled"}}

    async def project_context(self, environment):
        path = PureWindowsPath if environment["path_separator"] == "\\" else PurePosixPath
        root = path(environment["project_dir"])
        context = (f"Current working directory: {root}\nOperating system: {environment['os']}"
                   f"\nShell: {environment['shell'][0]}")
        rules = await project_instructions(environment, self.workspace_call)
        return context + (f"\n\nInstructions from {root / 'AGENTS.md'}:\n{rules}" if rules else "")

    async def connect(self):
        if self.project_tools is None:
            return await super().connect()
        # An SDK writer must never reconnect via the ordinary ACP gateway.
        require(self.rpc and not self.rpc.reader.done() and not self.closed, "PROVIDER_DISCONNECTED",
                "The bound Hermes process ended")

    def session_options(self):
        if self.project_tools is not None:
            return {"cwd": self.workspace_client.cwd, "mcpServers": []}
        return super().session_options()

    async def attach(self, thread, result):
        if self.project_tools is not None:
            self.workspace_client.defaults[thread.id, "model"] = self.default_model
        return await super().attach(thread, result)

    async def workspace_controls(self, thread_id):
        thread = self.workspace_thread(thread_id)
        if self.project_tools is not None and not thread.running:
            result = await self.rpc.request("session/options", {"sessionId": thread.id})
            self.workspace_client.update(thread, result)
        return self.workspace_client.controls(thread)

    async def workspace_configure(self, thread_id, changes):
        if self.project_tools is None:
            return await super().workspace_configure(thread_id, changes)
        thread = self.workspace_thread(thread_id)
        require(not thread.running and not thread.read_only, "PROVIDER_BUSY", "Session unavailable")
        # One native change, even for a model and its effort together. B's
        # existing action receipts are the only workspace approval channel.
        result = await self.rpc.request("session/configure", {"sessionId": thread.id, "changes": changes})
        self.workspace_client.update(thread, result)
        return self.workspace_client.controls(thread)

    async def wake(self, thread_id, message, images=()):
        if self.project_tools is None:
            return await super().wake(thread_id, message, images)
        self.rpc.mention = True
        try:
            return await self.send(thread_id, group_prompt(message), images)
        finally:
            self.rpc.mention = False

    async def receive(self, packet):
        if self.project_tools is not None and packet["method"] in {"workspace", "usage"}:
            params = packet["params"]
            tid = params["sessionId"]
            thread = self.threads.get(tid)
            if packet["method"] == "usage":
                if thread and params.get("turn"):
                    await self.emit({"kind": "provider.usage", "thread_id": tid, "record": [tid, params["turn"]],
                                     "model": params["model"], "billing": "api",
                                     "usage": {"input_tokens": params["input"], "output_tokens": params["output"]}})
                return
            async def reply():
                try:
                    require(thread and thread.running and not thread.stopping, "PERMISSION_DENIED", "Inactive session")
                    value = await self.project_tools.call(params["name"], params["arguments"], packet["id"])
                except RuntimeFault as fault:
                    value = {"isError": True, "error": {"code": fault.code, "message": fault.safe_message}}
                await self.rpc.write({"id": packet["id"], "result": value})
            task = asyncio.create_task(reply())
            self.workspace_tasks.add(task)
            task.add_done_callback(self.workspace_tasks.discard)
            return
        await super().receive(packet)

    async def select(self, thread, option, value):
        view = await super().select(thread, option, value)
        require(view.get(option, {}).get("value") == value, "REVISION_CONFLICT", "Hermes 未确认此会话的设置变更。")
        return view

    def empty_session(self, tid):
        # ACP list deliberately excludes empty chats. Read only this row, never move a different workspace.
        default = Path(os.environ["LOCALAPPDATA"]) / "hermes" if os.name == "nt" else Path.home() / ".hermes"
        db = Path(os.environ.get("HERMES_HOME", default)) / "state.db"
        if not db.is_file():
            return None
        try:
            with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
                row = conn.execute("SELECT cwd FROM sessions WHERE id=? AND source='acp' AND message_count=0",
                                   (tid,)).fetchone()
        except sqlite3.Error:
            raise RuntimeFault("PROVIDER_UNAVAILABLE", "无法核对 Hermes 空会话的工作目录。") from None
        return row[0] if row else None

    async def check_session(self, tid):
        if self.project_tools is not None:
            # The SDK process checks the exact native row and pinned selection in session/load.
            return
        require(self.capabilities.get("loadSession") and "list" in self.capabilities.get("sessionCapabilities", {}),
                "PROVIDER_UNSUPPORTED", "请安装支持 ACP 历史读取的 Hermes Agent。")
        workspace = self.workspace_client
        params = {"cwd": workspace.cwd if workspace else str(self.directory)}
        while True:
            result = await self.rpc.request("session/list", params)
            match = next((r for r in result["sessions"] if r["sessionId"] == tid), None)
            if match:
                cwd = match.get("cwd")
                break
            cursor = result.get("nextCursor")
            if not cursor or cursor == params.get("cursor"):
                cwd = None if workspace else self.empty_session(tid)
                break
            params["cursor"] = cursor
        if workspace:
            require(cwd and workspace.path(cwd).is_absolute() and workspace.path(cwd) == workspace.path(workspace.cwd),
                    "NOT_FOUND", "Hermes 原会话的项目目录无法核对。")
            return
        require(cwd and Path(cwd).is_absolute() and Path(cwd).resolve() == self.directory.resolve(),
                "NOT_FOUND", "Hermes 原会话不存在或已移到其他工作目录。")
