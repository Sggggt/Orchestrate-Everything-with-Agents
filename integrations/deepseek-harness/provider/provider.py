"""DeepSeek Harness desktop runtime and CLI, using ACP session/resume."""
import asyncio
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

import yaml

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.acp_workspace import ACPWorkspaceProvider
from oea.plugins.providers.group_reply import prompt as group_prompt
from oea.plugins.providers.options import selection
from oea.plugins.providers.projection import mcp_server
from oea.plugins.providers.workspace import project_instructions
from oea.security.files import atomic_write
from .adapter.acp import ACP


BUILD = "0.3.0-rc.4"
# Pin the actual composed ACP entry tree, including its default and disabled
# plugins. A changed preset needs another routing check, even at the same version.
ACP_TREE = "88bde3dbafb2cd7d1e2be3a6ae10d1d6c2283c22827cbb2189644cbdf213f18c"
SESSION_PLUGINS = frozenset("""
    timer llm deepseek-llm-api-extensions session session-log-deepseek session-title
    agent agent-default-model authorization deepseek-account deepseek-auth credentials
    subagent subagent-spawn-in-process tool-subagent tool-fs web
    session-persistence-jsonl session-data-persisted session-projection storage storage-json
    storage-domain sandbox-policy approval token-meter compaction-basic session-checkpoint-policy
    tool-result-pruner tools tool-registry-native system-prompt agent-loop
    acp-app-startup acp
""".split())
MODEL_ROUTES = {"deepseek-official": "llm-deepseek", "deepseek-account": "llm-deepseek-account"}
MODEL_FIELDS = {"id", "name", "description", "contextWindow", "maxTokens", "imagePixelBudget", "imageTargetBytes",
                "systemPromptUpdate", "toolUpdate", "inputModalities"}
UNSUPPORTED_MODEL = "请在 DeepSeek Harness 中选择可用的原生模型连接。"


def model_entries(data, names, *, preset=False):
    """Read only named configuration nodes. Never evaluate Cordis expressions or inserts."""
    loader = yaml.SafeLoader(data)
    try:
        document = loader.get_single_node()
        if document is None:
            return {}
        require(isinstance(document, yaml.SequenceNode), "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
        selected = {}
        for entry in document.value:
            if not isinstance(entry, yaml.MappingNode):
                continue
            name = next((v.value for k, v in entry.value if k.value == "id" and isinstance(v, yaml.ScalarNode)), None)
            if name not in names:
                continue
            require(name != "credentials", "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
            layer = loader.construct_object(entry, deep=True)
            config = layer.get("config")
            require(isinstance(config, dict) and not layer.get("disabled") and
                    (preset or not layer.keys() - {"id", "config", "disabled"}), "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
            selected.setdefault(name, {}).update(config)
        return selected
    except (yaml.YAMLError, RecursionError):
        raise RuntimeFault("PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL) from None
    finally:
        loader.dispose()


def model_profile(home, desktop, *, workspace):
    """Only the public selection and built-in model services can cross the profile boundary."""
    settings = {}
    for profile in ("desktop" if desktop else "tui", "acp"):
        path = home / "profiles" / profile / "cordis.patch.yml"
        if not path.is_file():
            continue
        require(path.resolve() == path, "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
        names = {"agent-default-model"}
        if workspace:
            names.update(("credentials", *MODEL_ROUTES.values()))
        if profile == "acp":
            names.add("acp")
        try:
            settings.update(model_entries(path.read_bytes(), names))
        except OSError:
            raise RuntimeFault("PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL) from None
    return settings


def model_selection(tree, settings):
    # The bundled ACP entry can lag behind the agent default. A user's explicit
    # ACP selection takes precedence; never replace it with a hard-coded alias.
    default = model_entries(tree, {"agent-default-model"}, preset=True).get("agent-default-model", {})
    route = {**default, **settings.get("agent-default-model", {}), **settings.get("acp", {})}
    require(all(isinstance(route.get(k), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,119}", route[k])
                for k in ("provider", "model")), "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
    return {k: route[k] for k in ("provider", "model")}


def check_model_config(service, config):
    """Accept only declarative settings of the selected built-in route."""
    specific = {"apiKeyEnv", "models"} if service == "llm-deepseek" else {"modelOverrides"}
    common = {"baseURL", "thinking", "reasoningEffort", "maxTokens", "defaultContextWindow"}
    require(config.keys() <= common | specific and config.get("apiKeyEnv", "DEEPSEEK_API_KEY") == "DEEPSEEK_API_KEY"
            and all(isinstance(config.get(k), (str, int, type(None))) for k in common),
            "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
    models, overrides = config.get("models") or [], config.get("modelOverrides") or {}
    require(isinstance(models, list) and isinstance(overrides, dict), "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
    for item in [*models, *overrides.values()]:
        require(isinstance(item, dict) and item.keys() <= MODEL_FIELDS, "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
        for key, value in item.items():
            if key == "inputModalities" and isinstance(value, list):
                require(all(isinstance(v, str) for v in value), "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
            else:
                require(isinstance(value, (str, int, type(None))), "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
    if config.get("baseURL"):
        try:
            url = urlsplit(config["baseURL"])
            require(not url.username and not url.password and not url.query and not url.fragment and url.hostname and
                    (url.scheme == "https" or url.scheme == "http" and url.hostname in ("127.0.0.1", "::1")),
                    "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
        except (ValueError, AttributeError):
            raise RuntimeFault("PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL) from None


def workspace_overlay(tree, sessions, home, desktop):
    """Keep the native session and tool layers without local execution backends."""
    require(hashlib.sha256(tree).hexdigest() == ACP_TREE, "PROVIDER_UNSUPPORTED", "Harness ACP preset changed")
    settings = model_profile(home, desktop, workspace=True)
    selection = model_selection(tree, settings)
    service = MODEL_ROUTES.get(selection["provider"])
    require(service, "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
    layers = [{"id": name, "disabled": True} for name in re.findall(r"^- id: (.+)$", tree.decode(), re.M)
              if name not in SESSION_PLUGINS and name != service]
    config = settings.get(service, {})
    if config:
        check_model_config(service, config)
        layers.append({"id": service, "config": config})
    layers.extend([
        {"id": "credentials", "config": {"dshHome": str(home)}},
        {"id": "agent-default-model", "config": selection},
        {"id": "session-persistence-jsonl", "config": {"root": str(sessions)}},
        {"id": "web", "config": {"searchProvider": "project", "fetchProvider": "project"}},
        {"id": "acp", "inject": ["acpAppStartup", "projectRuntime"], "config": selection},
    ])
    return layers


def web_bindings(environment):
    """Back each Harness Web operation with one unambiguous project service."""
    if environment["network"] != "allow":
        return {}
    bindings = {}
    for kind, keys in (("search", ("query", "queries")), ("fetch", ("url",))):
        matches = [tool for tool in environment["tools"]
                   if tool.get("id") and tool.get("upstream_name") == "web_" + kind]
        if len(matches) != 1 or matches[0].get("qualified"):
            continue
        tool, = matches
        schema = tool["input_schema"]
        for key in keys:
            field = schema.get("properties", {}).get(key)
            if not isinstance(field, dict) or set(schema.get("required", ())) - {key}:
                continue
            if key == "queries":
                field = field.get("items") if field.get("type") == "array" else None
            if isinstance(field, dict) and field.get("type") == "string":
                bindings[kind] = {"name": tool["name"], "key": key}
                break
    return bindings


def inspect_client(executable, home, env, *args):
    try:
        result = subprocess.run([*executable, *args], cwd=home, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeFault("PROVIDER_UNAVAILABLE", "Unable to inspect Harness") from None
    require(result.returncode == 0, "PROVIDER_UNSUPPORTED", "Unable to inspect Harness")
    return result.stdout


class Provider(ACPWorkspaceProvider, ACP):
    native_id_field = "session_id"
    archive = True
    restore_method = "session/resume"
    permission = "workspace-write"

    def __init__(self, **context):
        super().__init__(**context)
        self.desktop = not self.executable and os.name == "nt"
        if self.desktop:
            app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "DeepSeek Harness"
            exe = app / "DeepSeek Harness.exe"
            require(exe.is_file() and (app / "resources/app.asar").is_file(),
                    "PROVIDER_MISSING", "请安装 DeepSeek Harness 桌面版。")
            cli = app / "resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
            self.executable = [str(exe), "--expose-internals", str(cli)]
        elif not self.executable:
            binary = shutil.which("dsh")
            require(binary and Path(binary).is_absolute(), "PROVIDER_MISSING", "未找到 dsh。")
            self.executable = [binary]

    def set_overlay(self, layers):
        overlay = Path(self.runtime.name) / "profile.yml"
        overlay.write_text(json.dumps(layers, ensure_ascii=False), encoding="utf-8")
        self.startup_arguments = ("--patch", str(overlay))

    @staticmethod
    def native_home():
        home = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh")
        require(home.is_absolute(), "PROVIDER_UNSUPPORTED", UNSUPPORTED_MODEL)
        return home

    def clean_environment(self):
        home = Path(self.runtime.name)
        env = {k: os.environ[k] for k in os.environ if k.upper() in
               {"PATH", "SYSTEMROOT", "COMSPEC", "WINDIR", "LANG", "PATHEXT"}}
        env.update({k: str(home) for k in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP")})
        if self.desktop:
            env["ELECTRON_RUN_AS_NODE"] = "1"
        else:
            env.update(TMPDIR=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"))
        env.update(DSH_HOME=str(home / "profile"), DSH_PERMISSION_MODE="read-only")
        return env

    async def project_context(self, environment):
        path = PureWindowsPath if environment["path_separator"] == "\\" else PurePosixPath
        root = path(environment["project_dir"])
        require(root.is_absolute(), "PROVIDER_UNSUPPORTED", "Expected a project directory")
        context = f"Current working directory: {root}\nOperating system: {environment['os']}\nShell: {environment['shell'][0]}"
        rules = await project_instructions(environment, self.workspace_call)
        if rules:
            context += f"\n\nInstructions from {root / 'AGENTS.md'}:\n" + rules
        return context

    async def verify_workspace(self, environment):
        linux_cli = sys.platform == "linux" and len(self.executable) == 1 and Path(self.executable[0]).is_absolute()
        require((self.desktop or linux_cli) and environment.get("os") in {"Windows", "Linux"}
                and environment.get("network") in {"deny", "allow"},
                "PROVIDER_UNSUPPORTED", "This Harness preset requires a supported project environment")
        # Keep hosted search, local HTTP and background execution disabled.
        # The native Web tool layer can use only selected project services.
        online = environment["network"] == "allow"
        require(not online or environment["commands"] or any(t.get("id") for t in environment["tools"]),
                "PROVIDER_UNSUPPORTED", "Enable commands or a project service to use its network")
        # A clean profile excludes user plugins, commands and startup hooks.
        home = Path(self.runtime.name)
        env = self.clean_environment()

        version = await asyncio.to_thread(inspect_client, self.executable, home, env, "--version")
        require(version.decode().strip() == BUILD, "PROVIDER_UNSUPPORTED", "Unsupported Harness version")
        tree = await asyncio.to_thread(inspect_client, self.executable, home, env, "acp", "--dump-config")
        overlay = workspace_overlay(tree, self.directory / "sessions", self.native_home(), self.desktop)
        policy = {"workspaceRoot": environment["project_dir"],
                  "mode": "workspace-write" if environment["write"] else "read-only"}
        if linux_cli and environment["os"] == "Windows":
            # The pinned policy service uses the runtime OS for absolute
            # paths. Its Windows project root belongs to the execution host.
            overlay.append({"id": "sandbox-policy", "disabled": True})
            overlay.append({"insert": [{"id": "project-policy", "config": policy,
                                        "name": Path(__file__).with_name("policy.mjs").as_uri()}]})
        else:
            overlay.append({"id": "sandbox-policy", "config": policy})
        web = web_bindings(environment)
        if web:
            overlay.append({"id": "tool-web", "disabled": False,
                            "config": {"search": "search" in web, "fetch": "fetch" in web, "searchTimeoutMs": 60000}})
        rg = environment.get("programs", {}).get("rg") if environment["commands"] else None
        overlay.append({"insert": [{"id": "project-runtime", "name": Path(__file__).with_name("workspace.mjs").as_uri(),
                                    "config": {"project": environment["project_dir"], "rg": rg, "web": web,
                                               "windows": environment["path_separator"] == "\\"}}]})
        overlay.append({"id": "tool-fs", "config": {"readImage": False, "applyPatch": False,
                                                    "write": environment["write"], "edit": environment["write"]}})
        if rg:
            overlay.append({"id": "tool-fs-search", "disabled": False})
        context = await self.project_context(environment)
        # The system-prompt plugin interprets template variables in this field.
        require("}}" not in context.partition("{{")[2], "PROVIDER_UNSUPPORTED",
                "Harness cannot preserve literal template references")
        overlay.append({"id": "system-prompt", "config": {"personaSuffix": context}})
        self.set_overlay(overlay)
        self.launch_environment = env
        return {"build": BUILD, "write": environment["write"], "confirm": True,
                "routes": {"files": "project", "tools": "project", "instructions": "project",
                           "commands": "project" if environment["commands"] else "disabled",
                           "network": "project" if online else "disabled", "children": "project", "background": "disabled"}}

    async def create(self, window=None):
        result = await super().create(window)
        if self.workspace_client:
            # ACP resume reports the effective selection, including overrides.
            # Keep the original defaults beside this native session on A.
            tid = result["session_id"]
            values = {key: value for (session, key), value in self.workspace_client.defaults.items() if session == tid}
            atomic_write(self.directory / "defaults.json", json.dumps({"thread": tid, "values": values}).encode())
        return result

    async def resume(self, thread_id):
        if self.workspace_client:
            path = self.directory / "defaults.json"
            require(path.is_file(), "PROVIDER_UNSUPPORTED", "Original Harness defaults unavailable")
            saved = json.loads(path.read_bytes())
            require(saved["thread"] == thread_id, "LOGIN_CHANGED", "Harness session changed")
            self.workspace_client.defaults.update({(thread_id, key): value for key, value in saved["values"].items()})
        result = await super().resume(thread_id)
        if self.workspace_client:
            # ACP does not replay completed child notifications. Restore only
            # the public entries recorded for this exact, verified parent.
            for path in (self.directory / "children").glob("*.json"):
                entry = json.loads(path.read_bytes())
                if entry["parent_id"] == thread_id:
                    self.child_sessions[entry["id"]] = dict(entry, records={}, allowed=True)
                    self.threads[thread_id].items.append(entry["activity"])
        return result

    def session_options(self):
        if not self.workspace_client:
            return super().session_options()
        # Harness resolves ACP cwd locally. Only the project bridge may
        # disclose tools, including the reply for a bound group turn.
        return {"cwd": str(self.directory), "mcpServers": [mcp_server(self.provider, workspace=True)]}

    async def initialize(self, rpc):
        await super().initialize(rpc)
        if self.workspace_client:
            require(self.runtime_ready and {"close", "resume"} <= self.capabilities.get("sessionCapabilities", {}).keys(),
                    "PROVIDER_UNSUPPORTED", "Harness requires the project backend and session lifecycle controls")
        self.group_tools = False

    async def acp_result(self, thread, reply, offset):
        if not self.workspace_client:
            return await super().acp_result(thread, reply, offset)
        rpc = self.rpc

        async def settle():
            result = await reply
            if result.get("stopReason") == "cancelled":
                # In this build cancellation waits for the parent only. Close
                # drains the native descendant tree before we announce idle.
                try:
                    await rpc.request("session/close", {"sessionId": thread.id})
                finally:
                    thread.loaded = thread.inspected = False
                    self.group_tools = False
            return result

        await super().acp_result(thread, settle(), offset)

    async def disconnected(self):
        # A change of group scope replaces the native MCP client, not the
        # thread. Keep completed children's read-only navigation intact.
        saved = {key: child for key, child in self.child_sessions.items()
                 if child.get("state", {}).get("state") == "idle"} if self.workspace_client and not self.closed else {}
        await super().disconnected()
        self.child_sessions.update(saved)

    async def receive(self, packet):
        if not self.workspace_client or packet.get("method") != "_oea/harness":
            return await super().receive(packet)
        event = packet["params"]
        if event["type"] == "ready":
            self.runtime_ready = True
            return
        if event["type"] == "policy":
            self.native_policy = event
            return
        parent, child = event["parent"], event["id"]
        if parent not in self.threads or not self.threads[parent].running:
            return
        if event["type"] == "started":
            await self.child_update(parent, {"sessionUpdate": "subagent_update", "sessionId": child,
                                            "title": event["title"], "state": {"state": "running"}}, None)
        elif event["type"] == "ended" and self._root(child) == parent:
            reason = {"completed": "end_turn", "aborted": "cancelled"}.get(event["reason"], "error")
            # Harness can attach its last partial text to an aborted run.
            # Only a completed child delivered a final answer to the parent.
            if reason == "end_turn" and event["text"]:
                await self.child_update(child, {"sessionUpdate": "session_message", "messageId": child,
                                               "senderSessionId": child,
                                               "recipientSessionId": parent,
                                               "content": {"type": "text", "text": event["text"]}}, None)
            await self.child_update(parent, {"sessionUpdate": "subagent_update", "sessionId": child,
                                            "state": {"state": "idle", "stopReason": reason}}, None)
            entry = self.child_sessions[child]
            visible = {key: entry[key] for key in ("id", "parent_id", "title", "state", "items", "activity")}
            folder = self.directory / "children"
            folder.mkdir(exist_ok=True)
            path = folder / (hashlib.sha256(child.encode()).hexdigest() + ".json")
            atomic_write(path, json.dumps(visible, ensure_ascii=False).encode())

    async def workspace_controls(self, thread_id):
        view = await super().workspace_controls(thread_id)
        policy = self.native_policy
        require(policy and policy["id"] == thread_id and policy["project"] == self.workspace_client.cwd,
                "PROVIDER_UNSUPPORTED", "Native project policy unavailable")
        write = self.workspace_client.write
        modes = ("read-only", "workspace-write") if write else ("read-only",)
        for key, title, choices, editable in (
            ("permission", "Workspace permissions", modes, write),
            ("review", "Review", ("ask", "never"), write or self.workspace_client.commands),
        ):
            value = policy[key]
            require(value in choices, "PERMISSION_DENIED", "Unexpected native policy")
            view["options"].append({"id": key, "name": title, "value": value,
                                    "choices": [{"id": item, "name": item} for item in choices],
                                    "editable": editable and not self.threads[thread_id].running,
                                    "effect": "restart", "inherited": value == policy["defaults"][key]})
        view.update(write=policy["permission"] == "workspace-write", confirm=policy["review"] == "ask")
        return view

    async def workspace_configure(self, thread_id, changes):
        native = dict(changes)
        switch = {}
        fields = {item["id"]: item for item in (await self.workspace_controls(thread_id))["options"]}
        for key in ("permission", "review"):
            if key in native:
                field = fields[key]
                value = native.pop(key)
                if value is None:
                    value = self.native_policy["defaults"][key]
                require(field["editable"] and value in {item["id"] for item in field["choices"]},
                        "PERMISSION_DENIED", "Unavailable policy")
                if value != field["value"]:
                    switch[key] = value
        if native:
            await super().workspace_configure(thread_id, native)
        if switch:
            # ACP has no setting for these services. Apply the change once in
            # the native agent's initialization hook, then verify its projection.
            self.launch_environment["OEA_HARNESS_SWITCH"] = json.dumps(dict(switch, id=thread_id))
            try:
                # Settings are applied outside any group wake. The next
                # mention must rediscover its own bound reply tool.
                await self.reload_tools(thread_id, False, restart=True)
            finally:
                del self.launch_environment["OEA_HARNESS_SWITCH"]
        return await self.workspace_controls(thread_id)

    async def reload_tools(self, thread_id, group, *, restart=False):
        # Harness caches the stdio tool list for the lifetime of the ACP
        # session. Reopen only when moving between private and group turns.
        if not restart and group == self.group_tools:
            return
        thread = await self.native_thread(thread_id)
        require(thread.loaded and not thread.running and not thread.stopping,
                "PROVIDER_BUSY", "Wait for the current Harness turn to finish")
        await self.rpc.close()
        self.rpc = None
        thread.loaded = thread.inspected = False
        await self.connect()
        await self.load(thread, True)
        self.group_tools = group

    async def send(self, thread_id, text, images=()):
        if self.workspace_client:
            await self.reload_tools(thread_id, False)
        return await super().send(thread_id, text, images)

    async def wake(self, thread_id, message, images=()):
        if not self.workspace_client:
            return await super().wake(thread_id, message, images)
        await self.reload_tools(thread_id, True)
        return await super().send(thread_id, group_prompt(message), images)

    async def connect(self):
        # Environment is local to the isolated worker, never the OEA host.
        if self.workspace_client:
            if self.rpc and not self.rpc.reader.done():
                return await super().connect()
            self.runtime_ready = False
            self.native_policy = None
            # Forward only the native client's declared environment at launch.
            # Authentication and model discovery belong to Harness.
            clean = self.launch_environment
            self.launch_environment = {**clean, **{k: v for k, v in os.environ.items()
                                       if k in {"DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL"}}}
            try:
                return await super().connect()
            finally:
                self.launch_environment = clean
        if not self.startup_arguments and (self.desktop or len(self.executable) == 1):
            tree = await asyncio.to_thread(inspect_client, self.executable, Path(self.runtime.name),
                                           self.clean_environment(), "acp", "--dump-default-config")
            # Ordinary ACP sessions load their own profile and credential service.
            route = model_selection(tree, model_profile(self.native_home(), self.desktop, workspace=False))
            self.set_overlay([{"id": "acp", "config": route}])
        elif not self.startup_arguments:
            # A custom ACP launcher owns its model selection but still expects a patch list.
            self.set_overlay([])
        if self.desktop:
            os.environ["ELECTRON_RUN_AS_NODE"] = "1"
        if self.projected:
            self.permission = "workspace-write" if self.managed_write else "read-only"
        elif not self.commands:
            self.permission = "read-only"
        os.environ["DSH_PERMISSION_MODE"] = self.permission
        await super().connect()

    async def options(self, thread):
        view = await super().options(thread)
        modes = {"read-only": "只读"}
        if self.commands:
            modes["workspace-write"] = "工作区写入"
        view["permission"] = selection(self.permission, modes,
            {"workspace-write": "允许修改工作区。切换权限会在新的原生进程中恢复同一会话。"}, ("workspace-write",))
        return view

    async def select(self, thread, option, value):
        if option != "permission":
            return await super().select(thread, option, value)
        require(self.commands and value in ("read-only", "workspace-write"),
                "PERMISSION_DENIED", "当前会话不可切换到此权限。")
        require(thread.loaded, "PROVIDER_DISCONNECTED", "对话已断开，请核对原会话。")
        require(not thread.running, "PROVIDER_BUSY", "请等待当前回合结束。")
        if value != self.permission:
            # The sandbox preset is evaluated at process startup. Never fall back to session/new.
            await self.rpc.close()
            self.rpc = None
            thread.loaded = thread.inspected = False
            self.permission = value
            await self.connect()
            await self.load(thread, False)
        return await self.options(thread)

    async def check_session(self, tid):
        # Harness verifies the persisted header and sameDirectory before adopting the exact ID.
        require("resume" in self.capabilities.get("sessionCapabilities", {}),
                "PROVIDER_UNSUPPORTED", "请更新支持 ACP 会话恢复的 DeepSeek Harness。")
