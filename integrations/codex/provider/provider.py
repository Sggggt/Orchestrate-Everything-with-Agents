"""Codex App Server conversation plugin."""

import asyncio
import json
import os
import subprocess
from contextlib import AsyncExitStack, suppress
from pathlib import Path

from oea import __version__
from oea.budgets.metering import account_key, billing_type, fingerprint
from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.cli import CLIProvider, Thread, identity, messages
from oea.plugins.providers.group_reply import prompt as group_prompt
from oea.plugins.providers.workspace import required_skills
from .adapter.prompts import permission
from oea.storage.persistence import encode
from oea.security.secrets import redact_fields
from oea.security.files import atomic_write
from oea.plugins.providers.activity import activity, joined, plan_text
from .adapter.activity import CODEX_DELTAS, codex_activity, patch_files
from .adapter.children import ChildViews, Delegation
from .adapter.mcp import ProjectMCP
from .adapter.options import Controls, codex_models, codex_skills
from .adapter.workspace import ExecServer
from .adapter.profile import (DISABLED, ENABLED, confirm_login, isolated_environment, launch_profile,
                              login_identity, model_profile, verify_login_home)


def codex_message(item):
    if item["type"] == "userMessage":
        text = "".join(part["text"] for part in item["content"] if part["type"] == "text")
        has_images = any(part["type"] in ("image", "localImage") for part in item["content"])
        return "user", text or ("[图片]" if has_images else "")
    if item["type"] == "agentMessage":
        return "assistant", item["text"]
    return None, ""


class Provider(CLIProvider):
    native_id_field = "thread_id"
    controls_type = Controls
    action = "app-server"
    jsonrpc = False
    visible_message = staticmethod(codex_message)

    def __init__(self, **context):
        super().__init__(**context)
        self.child_views = ChildViews(self)
        self.delegation = Delegation(self)
        self.billing, self.account = "unknown", ""
        self.executor = None
        self.services = None
        self.settings = {}
        self.settings_event = asyncio.Event()
        self.overridden = {}
        self.owner_settings = None
        self.catalog_dirty = False
        self.account_revision = 0
        self.refresh = None
        self.login_reference = None
        self.login = None

    async def bind_workspace(self, environment):
        require(not self.rpc and self.projected, "PERMISSION_DENIED", "Bind before starting the client")
        home = self.directory / "profile"
        home.mkdir(mode=0o700, exist_ok=True)
        version = await asyncio.create_subprocess_exec(*self.executable, "--version", cwd=home,
            env=isolated_environment(home), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output, _ = await version.communicate()
        require(version.returncode == 0 and output.decode().strip() == self.workspace_build,
                "PROVIDER_CHANGED", "Codex version unavailable or changed")
        self.executor = ExecServer(self, environment)
        selection = self.directory / "selection.json"
        original = json.loads(selection.read_bytes()).get("dynamic", {}) if selection.is_file() else None
        self.services = ProjectMCP(self.executor, original=original)
        self.launch_environment, self.startup_arguments = await launch_profile(self, self.services)
        self.project_skills = await required_skills(environment, self.workspace_call)
        await self.connect()
        await self.executor.open(self.rpc)
        modes = (await self.rpc.request("collaborationMode/list", {}))["data"]
        self.executor.presets = {item["mode"]: item for item in modes if item["mode"] in {"default", "plan"}}
        actual = await self.rpc.request("experimentalFeature/list", {"names": list(ENABLED + DISABLED), "limit": 100})
        features = {item["name"]: item["enabled"] for item in actual["data"]}
        require(all(features.get(name) is True for name in ENABLED)
                and all(features.get(name) is False for name in DISABLED),
                "PROVIDER_UNSUPPORTED", "Codex could not isolate the project environment")
        remote = await self.rpc.request("environment/info", {"environmentId": "workspace"})
        require(self.executor.decode(remote["cwd"]) == str(self.executor.path(environment["project_dir"])),
                "PROVIDER_UNSUPPORTED", "Codex did not select the project environment")
        return {"build": output.decode().strip(), "account": fingerprint(self.profile_identity, self.source_identity),
                "write": False, "confirm": True, "reload": True,
                "routes": {"files": "project", "commands": "project", "tools": "project",
                           "instructions": "project", "network": "project" if environment["network"] == "allow" else "disabled",
                           "children": "project", "background": "project"}}

    async def workspace_reload(self, thread_id, environment):
        thread = await self.native_thread(thread_id)
        require(self.executor and thread.loaded and not thread.running and not thread.stopping,
                "PROVIDER_BUSY", "Wait for the current turn")
        if await required_skills(environment, self.workspace_call) != self.project_skills:
            return {"reloaded": False}
        candidate = ExecServer(self, environment)
        old = self.services
        replacement = ProjectMCP(candidate, original=old.original, previous=old)
        try:
            if (old.services or replacement.services) and not await replacement.reload(thread_id):
                return {"reloaded": False}
            self.executor.env, self.executor.project, self.executor.direct = environment, candidate.project, candidate.direct
            self.services = replacement
        finally:
            await (old if self.services is replacement else replacement).close()
        return {"reloaded": True}

    async def disconnected(self):
        self.delegation.clear()
        await super().disconnected()

    async def close(self):
        if self.refresh:
            self.refresh.cancel()
            await asyncio.gather(self.refresh, return_exceptions=True)
        async with AsyncExitStack() as cleanup:
            if self.login_reference and self.login_reference.is_symlink():
                cleanup.callback(self.login_reference.unlink, missing_ok=True)
            if self.executor:
                cleanup.push_async_callback(self.executor.close)
            if self.services:
                cleanup.push_async_callback(self.services.close)
            await super().close()

    async def follow_profile(self, thread, *, restoring=False):
        """Refresh only the owner defaults. Accepted turns retain their original selections."""
        profile, identity = model_profile(self.owner_home)
        require(identity == self.profile_identity and self.account == self.login,
                "LOGIN_CHANGED", "Codex profile changed")
        values = {"model": profile.get("model"), "effort": profile.get("model_reasoning_effort"),
                  "approvalPolicy": profile.get("approval_policy", "on-request")}
        if not restoring and (thread.running or thread.stopping or
                              not self.catalog_dirty and self.owner_settings == values):
            return
        if (self.catalog is None or self.catalog_dirty
                or self.owner_settings and self.owner_settings["model"] != values["model"]):
            self.catalog = await codex_models(self.rpc, provider=self.model_provider)
            if profile.get("model_providers") and values["model"]:
                # A named gateway's configured model need not be a bundled picker preset.
                self.catalog.setdefault(values["model"], {"displayName": values["model"]})
            self.catalog_dirty = False
        model = values["model"] or next((key for key, row in self.catalog.items() if row.get("isDefault")), None)
        require(model in self.catalog, "PROVIDER_CONFIG", "Select a default model offered by the Codex connection")
        defaults = self.executor.native_defaults
        defaults.update(model=model, effort=values["effort"], approvalPolicy=values["approvalPolicy"])
        changes = {"mode": None, "approval": None, **self.overridden}
        if restoring:
            changes.setdefault("permission", None)
        desired = self.executor.overrides(changes, {}, self.catalog)
        if restoring or any(self.settings.get(key) != value for key, value in desired.items()):
            await self.update_workspace(thread.id, desired)
        self.owner_settings = values

    async def workspace_controls(self, thread_id):
        require(self.executor and self.account == self.login, "LOGIN_CHANGED", "Codex login changed")
        thread = await self.native_thread(thread_id)
        require(thread.loaded and self.settings, "PROVIDER_UNSUPPORTED", "Native settings unavailable")
        await self.follow_profile(thread)
        require(self.settings["model"] in self.catalog, "PROVIDER_CHANGED", "The selected model is unavailable")
        result = self.executor.controls(self.settings, self.catalog, self.overridden)
        if thread.running or thread.stopping:
            for field in result["options"]:
                field["editable"] = False
        return result

    async def workspace_configure(self, thread_id, changes):
        await self.workspace_controls(thread_id)
        overrides = self.executor.overrides(changes, self.overridden, self.catalog)
        if not all(self.settings.get(key) == value for key, value in overrides.items()):
            await self.update_workspace(thread_id, overrides)
        self.overridden.update(changes)
        self.overridden = {key: value for key, value in self.overridden.items() if value is not None}
        self.save_selection(thread_id)
        return await self.workspace_controls(thread_id)

    def save_selection(self, thread_id):
        state = {"thread": thread_id, "defaults": self.executor.native_defaults, "overrides": self.overridden,
                 "dynamic": self.services.original}
        atomic_write(self.directory / "selection.json", encode(state).encode())

    async def update_workspace(self, thread_id, overrides):
        self.settings_event.clear()
        payload = dict(overrides)
        if "mode" in payload:
            payload["collaborationMode"] = {"mode": payload.pop("mode"), "settings": {
                "model": payload.pop("model"), "reasoning_effort": payload.pop("effort"),
                "developer_instructions": None}}
        await self.rpc.request("thread/settings/update", dict(threadId=thread_id,
            environments=self.executor.selection(), **payload))
        try:
            async with asyncio.timeout(10):
                await self.settings_event.wait()
        except TimeoutError:
            raise RuntimeFault("UNCERTAIN", "The native settings could not be confirmed") from None
        require(self.executor.matches(self.settings) and self.settings.get("modelProvider") == self.model_provider
                and all(self.settings.get(k) == v for k, v in overrides.items()),
                "REVISION_CONFLICT", "The native session applied different settings")

    async def children(self, thread_id, parent_id=None, cursor=None):
        return await self.child_views.children(thread_id, parent_id, cursor)

    async def child_history(self, thread_id, child_id, cursor=None):
        return await self.child_views.history(thread_id, child_id, cursor)

    @staticmethod
    def rpc_error(error):
        code = error.get("code")
        if code == -32603 and "failed to reload config" in error.get("message", ""):
            return RuntimeFault("PROVIDER_CONFIG", "Codex 无法读取设置。请检查当前客户端版本与配置是否兼容。")
        if isinstance(error.get("data"), dict) and error["data"].get("type") == "modelProviderMismatch":
            return RuntimeFault("PROVIDER_CHANGED", "请在电脑上切回这条对话原用的 Codex 模型供应商。")
        if code == -32601:
            return RuntimeFault("PROVIDER_UNSUPPORTED", "当前版本不支持此操作，请更新 Codex CLI。")
        return RuntimeFault("PROVIDER_ERROR", "请检查 Codex 登录状态和对话。")

    async def initialize(self, rpc):
        params = {"clientInfo": {"name": "oea_mobile", "version": __version__}}
        if self.executor:
            params["capabilities"] = {"experimentalApi": True}
        server = await rpc.request("initialize", params)
        await rpc.write({"method": "initialized", "params": {}})
        self.billing, self.account = "unknown", ""
        if self.executor:
            providers = await rpc.request("modelProvider/list", {})
            require(providers["defaultProviderId"] == self.model_provider,
                    "LOGIN_CHANGED", "The active Codex model provider changed")
            await self.read_login(rpc)
            require(self.login is not None, "LOGIN_CHANGED", "Codex login changed during startup")
        elif server.get("userAgent"):
            with suppress(RuntimeFault, TimeoutError):
                async with asyncio.timeout(3):
                    await self.read_login(rpc)

    async def read_login(self, rpc):
        revision = self.account_revision
        response = await rpc.request("account/read", {"refreshToken": False})
        if self.executor:
            if response.get("requiresOpenaiAuth") and not response.get("account"):
                raise RuntimeFault("PROVIDER_LOGIN", "请在程序电脑上用原账号登录 Codex 的 oea-workspace 专用目录。")
            require(login_identity(response) == self.source_identity,
                    "LOGIN_CHANGED", "The active Codex account changed")
        if revision != self.account_revision:
            return
        self.billing = billing_type((response.get("account") or {}).get("type"))
        if self.executor and response.get("requiresOpenaiAuth") is False:
            self.billing = "api"
        self.account = account_key("codex", response) if self.billing == "subscription" else ""
        if self.executor:
            self.login = self.account
        if self.billing == "subscription" and self.account:
            with suppress(RuntimeFault, TimeoutError):
                async with asyncio.timeout(2):
                    limits = await rpc.request("account/rateLimits/read", {})
                    if revision == self.account_revision:
                        await self.report_limits(limits)

    async def refresh_login(self):
        # The reader must stay available to receive account/read's reply.
        with suppress(RuntimeFault):
            await self.read_login(self.rpc)

    async def report_limits(self, params):
        if self.billing != "subscription" or not self.account:
            return
        buckets = params.get("rateLimitsByLimitId")
        if buckets:
            for name, limits in buckets.items():
                await self.emit({"kind": "provider.usage", "limits": dict(limits, limitId=name), "account": self.account})
        elif limits := params.get("rateLimits"):
            await self.emit({"kind": "provider.usage", "limits": limits, "account": self.account})

    async def native_thread(self, tid):
        """Validate an exact login before exposing a thread from a different CLI process."""
        if tid in self.threads:
            return self.threads[tid]
        await self.connect()
        self.check_codex(await self.rpc.request("thread/read", {"threadId": tid}), tid, metadata=True)
        return self.threads.setdefault(tid, Thread(self, tid))

    async def resume(self, thread_id, *, launch_mode=None):
        if not self.executor:
            return await super().resume(thread_id, launch_mode=launch_mode)
        thread = await self.native_thread(thread_id)
        await self.load(thread, True)
        return thread.summary()

    def codex_options(self, window=None):
        if self.executor:
            params = {"cwd": str(self.directory), "environments": self.executor.selection(),
                      "modelProvider": self.model_provider, "sandbox": "read-only"}
            if self.project_skills:
                params["developerInstructions"] = self.project_skills
            return params
        params = {"cwd": str(self.directory), "approvalPolicy": "on-request",
                  "approvalsReviewer": "user", "sandbox": "read-only"}
        if window:
            params["config"] = {"model_context_window": window}
        return params

    def child_directory(self, data):
        # Codex keeps a local session cwd when the project uses a foreign path
        # syntax. The independently checked environment identifies where tools run.
        if self.executor and self.executor.windows == (os.name == "nt"):
            return self.executor.path(data["cwd"]) == self.executor.path(self.executor.env["project_dir"])
        return Path(data["cwd"]) == self.directory

    def check_codex(self, result, expected_id=None, *, metadata=False, child=False):
        data = result["thread"]
        if self.executor:
            require(data.get("modelProvider") == self.model_provider, "LOGIN_CHANGED", "Codex model provider changed")
            unloaded = metadata and data.get("environments") is None and data["status"]["type"] == "notLoaded"
            require(self.account == self.login and (unloaded or self.executor.matches(data)), "PROVIDER_UNSUPPORTED",
                    "The selected execution environment changed")
        require(data.get("cwd") and (self.child_directory(data) if child else Path(data["cwd"]) == self.directory)
                and (not expected_id or data["id"] == expected_id),
                "PERMISSION_DENIED", "对话与项目目录不符。")
        return data

    async def create(self, window=None):
        params = self.codex_options(window)
        if self.executor:
            params["dynamicTools"] = self.executor.tools()
            params["runtimeWorkspaceRoots"] = []
            params["selectedCapabilityRoots"] = []
            params["allowProviderModelFallback"] = False
        result = await self.rpc.request("thread/start", params)
        tid = self.check_codex(result)["id"]
        thread = self.threads[tid] = Thread(self, tid)
        thread.controls.codex_defaults(result)
        thread.controls.window = window
        thread.loaded = True
        if self.executor:
            self.settings = self.executor.defaults(result)
            self.save_selection(tid)
        return thread.summary()

    async def options(self, thread):
        if self.catalog is None:
            self.catalog = await codex_models(self.rpc)
        if self.skills is None:
            self.skills = await codex_skills(self.rpc, self.directory)
        return thread.controls.view(self, thread)

    async def select(self, thread, option, value):
        current = await self.options(thread)
        require(not thread.running and not thread.stopping, "PROVIDER_BUSY", "请等待当前回合结束。")
        require(current["editable"], "PROVIDER_READ_ONLY", "此对话当前不可编辑。")
        control = thread.controls
        previous_usage = control.usage
        if option == "window":
            require(not value or (value.isascii() and value.isdigit() and 0 < int(value) < 2**31),
                    "INVALID_REQUEST", "请输入有效的上下文窗口长度。")
            require(thread.items or not thread.loaded, "PROVIDER_UNSUPPORTED", "空白对话请在新建时指定上下文窗口。")
            if thread.loaded:
                await self.rpc.request("thread/unsubscribe", {"threadId": thread.id})
                thread.loaded = False
            control.window = int(value) if value else None
        else:
            require(any(choice["id"] == value for choice in current.get(option, {}).get("choices", [])),
                    "INVALID_REQUEST", "此选项不可用，请刷新后重新选择。")
            if option == "approval":
                control.approval = value
            elif option == "model":
                control.model = value
                control.effort = self.catalog[value].get("defaultReasoningEffort")
            elif option == "effort":
                control.effort = value
            else:
                control.permission = value
        if option in ("model", "window") and control.usage is previous_usage:
            control.usage = {}
        return await self.options(thread)

    async def older_page(self, thread, cursor=None):
        params = {"threadId": thread.id, "itemsView": "full", "limit": 8, "sortDirection": "desc"}
        if cursor:
            params["cursor"] = cursor
        result = await self.rpc.request("thread/turns/list", params)
        turns = result["data"]
        require(not turns or any(turn.get("items") for turn in turns)
                or all(turn.get("itemsView") == "full" for turn in turns),
                "PROVIDER_UNSUPPORTED", "Codex 未能读取对话内容，请更新客户端后重试。")
        items = []
        for turn in reversed(turns):
            for item in turn["items"]:
                role, text = codex_message(item)
                if text:
                    items.extend(messages(role, text, f"{turn['id']}-{item['id']}", item.get("startedAtMs")))
                elif step := codex_activity(turn["id"], item, thread_id=thread.id):
                    if step["kind"] != "reasoning" or step["text"]:
                        items.append(step)
        if cursor is None:
            thread.items, thread.offset = items, 0
            status = turns[0]["status"] if turns else "completed"
            thread.state = {"inProgress": "running", "failed": "failed", "interrupted": "interrupted"}.get(status, "idle")
            # A second app-server reports an ongoing external turn as interrupted
            # until the original process writes its completion timestamp.
            thread.read_only = status == "interrupted" and turns[0].get("completedAt") is None
        else:
            thread.items[:0] = items
            thread.offset -= len(items)
        thread.older = result.get("nextCursor")
        return len(items)

    async def load(self, thread, sending):
        if thread.loaded:
            require(not sending or not thread.running or thread.turn, "PROVIDER_BUSY", "等待 Codex 确认当前回合。")
            return
        metadata = await self.rpc.request("thread/read", {"threadId": thread.id})
        data = self.check_codex(metadata, thread.id, metadata=True)
        if not thread.controls.model:
            thread.controls.codex_defaults(data)
        controlled = data["status"]["type"] == "active" or data.get("canAcceptDirectInput") is False
        if not sending:
            await self.older_page(thread)
            thread.inspected = True
        else:
            require(not controlled, "PROVIDER_EXTERNAL_CONTROL", "此对话由原窗口控制。")
            # A different app-server can have an active writer even when this
            # process reports notLoaded. Inspect once, without waiting for it.
            page = await self.rpc.request("thread/turns/list", {
                "threadId": thread.id, "limit": 1, "itemsView": "notLoaded", "sortDirection": "desc"})
            latest = page["data"][0] if page["data"] else {}
            require(latest.get("status") != "inProgress", "PROVIDER_EXTERNAL_CONTROL", "此对话由原窗口控制。")
            require(latest.get("status") != "interrupted" or latest.get("completedAt") is not None,
                    "PROVIDER_READ_ONLY", "无法确认原回合已经结束，请先核对原对话。")
            if not thread.inspected or thread.read_only:
                await self.older_page(thread)
                thread.inspected = True
        # Reading saved history never attaches a writer to another app's conversation.
        if thread.read_only or controlled or thread.state == "running":
            thread.read_only = True
            thread.detail = "当前对话只读，请在原窗口核对执行是否已结束。"
            require(not sending, "PROVIDER_EXTERNAL_CONTROL" if controlled or thread.state == "running"
                    else "PROVIDER_READ_ONLY", thread.detail)
            return
        thread.detail, thread.read_only = "", False
        if sending:
            options = self.codex_options(thread.controls.window)
            if self.executor:
                options.pop("environments")
                options["runtimeWorkspaceRoots"] = []
                options["developerInstructions"] = self.project_skills
            result = await self.rpc.request("thread/resume", {**options, "threadId": thread.id,
                                                              "excludeTurns": True}, writer_id=thread.id)
            if self.executor:
                # This client restores the default executor with the profile cwd.
                # Rebind the stored thread before accepting any input or tool work.
                restored = result["thread"]
                require(restored["id"] == thread.id and Path(restored["cwd"]) == self.directory
                        and restored["status"]["type"] == "idle" and restored.get("canAcceptDirectInput") is not False,
                        "PROVIDER_EXTERNAL_CONTROL", "The original writer is not available")
                saved = json.loads((self.directory / "selection.json").read_bytes())
                require(saved["thread"] == thread.id, "LOGIN_CHANGED", "Conversation changed")
                self.executor.native_defaults = saved["defaults"]
                self.overridden = saved["overrides"]
                await self.follow_profile(thread, restoring=True)
                result = await self.rpc.request("thread/read", {"threadId": thread.id})
            resumed = self.check_codex(result, thread.id)
            require(resumed["status"]["type"] != "active" and resumed.get("canAcceptDirectInput") is not False,
                    "PROVIDER_EXTERNAL_CONTROL", "此对话由原窗口控制。")
            thread.loaded = True

    async def wake(self, thread_id, message, images=()):
        if not self.executor:
            return await super().wake(thread_id, message, images)
        return await self.send(thread_id, group_prompt(message), images)

    async def submit(self, thread, text, images=()):
        require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
        require(not thread.stopping, "PROVIDER_BUSY", "正在停止，请等待当前回合结束。")
        if self.executor:
            verify_login_home(self.login_home)
            await self.follow_profile(thread)
            await confirm_login(self)
        blocks = [{"type": "text", "text": text}] if text.strip() else []
        blocks.extend({"type": "image", "url": f"data:{i['mime_type']};base64,{i['data']}"} for i in images)
        if text.strip() and self.skills and (skill := self.skills.get(text.split(maxsplit=1)[0])):
            blocks.append({"type": "skill", "name": skill["name"], "path": skill["path"]})
        # App Server can omit the user event or normalize its image URLs. Keep
        # the original OEA references on this writer, never on another thread.
        attached = []
        if images:
            attached = list(messages("user", text or "[图片]", image_ids=[i["artifact_id"] for i in images]))
            thread.items.extend(attached)
            thread.image_echoes = getattr(thread, "image_echoes", []) + [text or "[图片]"]
        steering = thread.running
        if not steering:
            thread.running, thread.state, thread.detail = True, "running", ""
            thread.usage_owner = self.billing, self.account
            if self.executor:
                thread.controls.model = self.settings["model"]
        try:
            if steering:
                require(thread.turn, "PROVIDER_BUSY", "等待 Codex 确认当前回合。")
                await self.rpc.request("turn/steer", {"threadId": thread.id, "input": blocks,
                                                     "expectedTurnId": thread.turn})
            else:
                if self.executor:
                    require(self.account == self.login, "LOGIN_CHANGED", "Codex login changed")
                    options = {"environments": self.executor.selection()}
                else:
                    options = thread.controls.turn_options(self.commands)
                if getattr(self, "managed_write", False):
                    options["sandboxPolicy"] = {"type": "workspaceWrite", "writableRoots": [str(self.directory)],
                                                "networkAccess": False, "excludeTmpdirEnvVar": True,
                                                "excludeSlashTmp": True}
                result = await self.rpc.request("turn/start", {"threadId": thread.id, "input": blocks, **options})
                if thread.running:
                    thread.turn = result["turn"]["id"]
        except RuntimeFault as error:
            if attached:
                for entry in attached:
                    if entry in thread.items:
                        thread.items.remove(entry)
                if (text or "[图片]") in thread.image_echoes:
                    thread.image_echoes.remove(text or "[图片]")
            if not steering and thread.running and not thread.turn:
                await thread.finish("failed", error.safe_message)
            raise
        if not thread.title:
            thread.title = text[:120]
        return {"state": thread.state}

    async def interrupt(self, thread):
        require(thread.running, "PROVIDER_INACTIVE", "没有可由手机停止的回合。")
        if not thread.stopping:
            thread.stopping = True
            try:
                require(thread.turn, "PROVIDER_BUSY", "等待 Codex 确认当前回合。")
                await self.delegation.interrupt(thread)
            except RuntimeFault:
                thread.stopping = False
                raise
            if thread.running:
                thread.detail = "已请求停止，等待电脑端确认。"
                thread.pending.clear()
                thread.state = "running"
        return {"state": thread.state}

    async def requested(self, thread, request, method, params):
        # An MCP elicitation may be correlated only to a thread, never to a different turn.
        mcp = method == "mcpServer/elicitation/request"
        turn = params.get("turnId")
        active = thread and thread.running and not thread.stopping and (
            turn is not None and turn == thread.turn or mcp and turn is None)
        if self.executor and thread is None and turn and method in ("item/tool/call", "item/commandExecution/requestApproval"):
            active = (params.get("tool") != "reply_to_group"
                      and await self.delegation.allows(params.get("threadId"), turn))
        if active and self.executor and method == "item/tool/call":
            await self.rpc.write({"id": request, "result": await self.executor.dynamic(params)})
            return
        if (active and self.executor and method == "item/commandExecution/requestApproval"
                and params.get("environmentId") == "workspace" and not params.get("additionalPermissions")
                and not params.get("networkApprovalContext") and self.account == self.login):
            # Only route this invocation to the project executor. It still checks the
            # current grant and requires its own durable decision before dispatch.
            await self.rpc.write({"id": request, "result": {"decision": "accept"}})
            return
        if active and thread:
            try:
                if mcp and isinstance(params.get("_meta"), dict):
                    params = params | {"_meta": redact_fields(params["_meta"])}
                choice = permission(request, method, params, thread.changes, self.commands)
            except (KeyError, TypeError, ValueError):
                choice = None
            # Grant only this invocation. A session grant would outlive a later sandbox downgrade.
            if (mcp and choice and self.commands and thread.controls.permission == "dangerFullAccess"
                    and params.get("mode", "form") in ("form", "openai/form", "openaiForm")
                    and isinstance(params.get("_meta"), dict)
                    and params["_meta"].get("codex_approval_kind") == "mcp_tool_call"
                    and not choice.questions and not params.get("url") and not params.get("elicitationId")):
                await self.rpc.write({"id": request, "result": choice.reply(True, False, {})})
                return
            if choice and len(encode(choice.view(""))) <= 65536:
                thread.pending[identity()] = choice
                thread.state = "waiting"
                await thread.changed()
                return
            thread.detail = "手机暂不支持此确认格式，已取消该请求。请在原客户端核对。"
            await thread.changed()
        if mcp:
            response = {"result": {"action": "cancel"}}
        else:
            response = {"error": {"code": -32601 if active else -32001,
                                  "message": "Unsupported mobile request" if active else "Inactive request"}}
        await self.rpc.write({"id": request, **response})

    async def report_usage(self, root, tid, model, usage):
        total = usage.get("total", {}).get("totalTokens")
        if total is not None:
            billing, account = getattr(self.threads.get(root), "usage_owner", (self.billing, self.account))
            await self.emit({"kind": "provider.usage", "thread_id": root, "record": [tid, total],
                             "usage": usage["last"], "model": model, "billing": billing, "account": account})

    async def receive(self, packet):
        method, params = packet["method"], packet.get("params") or {}
        thread = self.threads.get(params.get("threadId"))
        if "id" in packet:
            if self.executor and not thread and params.get("threadId") in self.delegation.children:
                self.executor.schedule(self.requested(None, packet["id"], method, params))
            else:
                await self.requested(thread, packet["id"], method, params)
        elif self.executor and thread and method == "thread/settings/updated":
            self.settings = params["threadSettings"]
            self.settings["mode"] = self.settings.pop("collaborationMode")["mode"]
            self.settings_event.set()
        elif self.executor and method == "model/list/changed" and params.get("modelProvider") == self.model_provider:
            self.catalog_dirty = True
        elif method == "account/updated":
            if self.executor and params.get("reason") == "workspaceRoutingReady":
                # The pinned server explicitly uses this only for the same authenticated owner.
                return
            self.account_revision += 1
            self.billing = billing_type(params.get("authMode") or (params.get("account") or {}).get("type"))
            self.account = account_key("codex", params) if self.billing == "subscription" and not self.executor else ""
            if self.executor:
                self.login = None
            await self.emit({"kind": "provider.usage", "account": self.account})
            if self.rpc and not self.closed and (self.executor or self.billing == "subscription" and not self.account):
                if self.refresh:
                    self.refresh.cancel()
                self.refresh = asyncio.create_task(self.refresh_login())
        elif method == "account/rateLimits/updated":
            await self.report_limits(params)
        elif method == "skills/changed":
            self.skills = None
            for current in list(self.threads.values()):
                if current.loaded or current.inspected:
                    await self.controls_changed(current)
        elif thread and method == "thread/tokenUsage/updated":
            usage = params["tokenUsage"]
            thread.controls.token_usage(usage["last"]["totalTokens"], usage.get("modelContextWindow"))
            await self.report_usage(thread.id, thread.id, thread.controls.model, usage)
            await thread.changed()
        elif thread and thread.running:
            await self.codex_update(thread, method, params)
        elif not thread:
            if self.executor:
                await self.delegation.event(method, params)
            await self.child_views.event(method, params)

    async def codex_update(self, thread, method, params):
        if method == "turn/started":
            thread.turn = params["turn"]["id"]
        elif method == "serverRequest/resolved":
            for token, choice in list(thread.pending.items()):
                if choice.request == params["requestId"]:
                    del thread.pending[token]
                    thread.state = "waiting" if thread.pending else "running"
                    await thread.changed()
        elif method == "turn/completed":
            turn = params["turn"]
            if thread.turn == turn["id"]:
                thread.image_echoes = []
                state = {"failed": "failed", "interrupted": "interrupted"}.get(turn["status"], "idle")
                detail = "Codex 执行失败，请检查电脑端登录状态和模型配置。" if state == "failed" else ""
                await self.delegation.complete(thread, state, detail)
        elif params.get("turnId") == thread.turn:
            if method == "item/agentMessage/delta":
                await thread.changed(params["delta"])
            elif method == "item/reasoning/summaryPartAdded" and params["summaryIndex"] > 0:
                step = activity(f"{thread.turn}-{params['itemId']}", "reasoning", "思考摘要")
                if step["id"] in thread.activities:
                    await thread.progress(step, "\n")
            elif method in CODEX_DELTAS:
                kind, title = CODEX_DELTAS[method]
                key = f"{thread.turn}-{params['itemId']}"
                step = activity(key, kind, title)
                old = thread.activities.get(step["id"])
                delta = params.get("delta") or params.get("message") or ""
                if delta:
                    if old and old["text"] and (kind == "tool" or kind == "command" and old["sequence"] == 1):
                        delta = "\n" + delta
                    await thread.progress(step, delta)
            elif method == "turn/plan/updated":
                text = joined(params.get("explanation"), plan_text(params["plan"]))
                await thread.progress(activity(thread.turn + ":plan", "plan", "任务进度", text))
            elif method == "item/fileChange/patchUpdated":
                files = thread.changes[params["itemId"]] = patch_files(params["changes"])
                await thread.progress(activity(f"{thread.turn}-{params['itemId']}", "file", "修改文件", files))
            elif method in ("item/started", "item/completed"):
                item = params["item"]
                final = method == "item/completed"
                if final and self.executor and item["type"] == "subAgentActivity":
                    self.delegation.activity(thread, item)
                if item["type"] == "fileChange":
                    if final:
                        thread.changes.pop(item["id"], None)
                    else:
                        thread.changes[item["id"]] = patch_files(item["changes"])
                step = codex_activity(thread.turn, item, final=final, thread_id=thread.id)
                if step:
                    old = thread.activities.get(step["id"])
                    if old and (not step["text"] or step["kind"] == "command" and not item.get("aggregatedOutput")):
                        step["text"] = old["text"]
                    if step["kind"] != "reasoning" or step["text"]:
                        await thread.progress(step)
                elif final:
                    role, text = codex_message(item)
                    if (role == "user" and text in getattr(thread, "image_echoes", ())
                            and any(part["type"] in ("image", "localImage") for part in item["content"])):
                        thread.image_echoes.remove(text)
                        return
                    if role == "assistant":
                        text = text or "".join(thread.live)
                        thread.live.clear()
                    if text:
                        thread.items.extend(messages(role, text, f"{thread.turn}-{item['id']}", item.get("startedAtMs")))
                        await thread.changed()
