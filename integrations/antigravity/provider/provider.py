"""Antigravity CLI through Agent Client Protocol."""

import asyncio
import json
from pathlib import Path
from urllib.parse import unquote

from oea import __version__
from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.cli import CLIProvider, Thread, identity, messages
from oea.plugins.providers.projection import elicitation, mcp_server
from oea.plugins.providers.acp_children import ACPChildren
from oea.plugins.providers.acp_workspace import ACPWorkspaceProvider
from oea.plugins.providers.group_reply import prompt as group_prompt
from oea.plugins.providers.model_channel import ModelChannel
from oea.plugins.providers.workspace import WorkspaceTools
from oea.security.files import atomic_write
from . import workspace
from .adapter import project_tools, subagents
from .adapter.prompts import permission
from oea.storage.persistence import encode
from oea.plugins.providers.activity import activity, joined, plan_text
from .adapter.activity import acp_tool
from .adapter.options import Controls, acp_options


def _matches_directory(raw, directory):
    """Match native paths and Antigravity ACP's URI-path cwd form on Windows."""
    if not isinstance(raw, str) or not raw:
        return False
    path_type = type(directory)
    if path_type(raw) == directory:
        return True
    if len(raw) >= 4 and raw[0] == "/" and raw[1].isascii() and raw[1].isalpha() and raw[2:4] == ":/":
        return path_type(unquote(raw[1:])) == directory
    return False


class Antigravity(ACPChildren, CLIProvider):
    native_id_field = "conversation_id"
    controls_type = Controls
    action = "acp"
    jsonrpc = True
    chunked_messages = True
    turbo = False

    def isolated_launch(self, mode):
        require(mode == "turbo", "PROVIDER_UNSUPPORTED", "未知的 Antigravity 启动选项。")
        require(self.commands and not self.projected, "PERMISSION_DENIED", "电脑未授权命令执行。")
        require(self.rpc is None and not self.threads, "INVALID_REQUEST", "Turbo 只能用于独立进程。")
        self.turbo = True
        self.startup_arguments = ("--dangerously-skip-permissions",)

    async def new(self, context_window=None, *, launch_mode=None):
        if launch_mode is not None:
            self.isolated_launch(launch_mode)
        return await super().new(context_window)

    async def resume(self, thread_id, *, launch_mode=None):
        if launch_mode is not None:
            self.isolated_launch(launch_mode)
            await self.check_directory(thread_id)
            self.threads[thread_id] = Thread(self, thread_id)
        return await self.resolve(thread_id)

    async def connect(self):
        require(not self.turbo or self.commands, "PERMISSION_DENIED", "电脑已撤销 Turbo 所需权限。")
        await super().connect()

    @staticmethod
    def rpc_error(error):
        code = error.get("code")
        if code == -32000:
            return RuntimeFault("PROVIDER_LOGIN", "请先在电脑上运行 agy 登录 Antigravity，然后重试。")
        if code == -32002:
            return RuntimeFault("NOT_FOUND", "找不到这条 Antigravity CLI 对话，请刷新列表。")
        if code == -32601:
            return RuntimeFault("PROVIDER_UNSUPPORTED", "当前版本不支持此操作，请更新 Antigravity CLI。")
        return RuntimeFault("PROVIDER_ERROR", "请检查 Antigravity 登录状态和对话。")

    async def initialize(self, rpc):
        params = {"clientInfo": {"name": "oea_mobile", "version": __version__}}
        params.update(protocolVersion=1, clientCapabilities={"subagents": {}, "elicitation": {"form": {}}} if self.projected else {"subagents": {}})
        hello = await rpc.request("initialize", params)
        require(hello.get("protocolVersion") == 1, "PROVIDER_UNSUPPORTED", "需要支持 ACP 1 的 Antigravity CLI。")
        self.capabilities = hello["agentCapabilities"]

    async def native_thread(self, tid):
        """Validate an exact login before exposing a thread from a different CLI process."""
        if tid in self.threads:
            return self.threads[tid]
        require(not self.turbo, "NOT_FOUND", "Turbo 进程仅允许访问原对话。")
        await self.check_directory(tid)
        return self.threads.setdefault(tid, Thread(self, tid))

    async def check_directory(self, tid):
        await self.connect()
        require("list" in self.capabilities.get("sessionCapabilities", {}),
                "PROVIDER_UNSUPPORTED", "当前版本无法核对 Antigravity 对话目录。")
        params = {"cwd": str(self.directory)}
        while True:
            result = await self.rpc.request("session/list", params)
            item = next((r for r in result["sessions"] if r["sessionId"] == tid), None)
            if item:
                break
            cursor = result.get("nextCursor")
            require(cursor and cursor != params.get("cursor"), "NOT_FOUND", "无法访问此 Antigravity CLI 对话。")
            params["cursor"] = cursor
        require(_matches_directory(item.get("cwd"), self.directory),
                "PERMISSION_DENIED", "对话与项目目录不符。")

    def session_options(self):
        return {"cwd": str(self.directory), "mcpServers": [mcp_server(self.provider)] if self.projected else []}

    async def create(self, window=None):
        require(window is None, "PROVIDER_UNSUPPORTED", "请使用客户端提供的上下文选项。")
        self.opening += 1
        try:
            result = await self.rpc.request("session/new", self.session_options())
            tid = result["sessionId"]
            commands = self.initial_commands.pop(tid, None)
        finally:
            self.opening -= 1
            if not self.opening:
                self.initial_commands.clear()
        thread = self.threads[tid] = Thread(self, tid)
        await self.acp_mode(thread, result)
        if commands:
            await self.acp_update(thread, commands)
        thread.loaded = True
        return thread.summary()

    async def acp_mode(self, thread, result):
        thread.controls.options = acp_options(result, self.commands)
        thread.controls.notice = ""
        mode = (result.get("modes") or {}).get("currentModeId")
        if not mode:
            mode = next((o.get("currentValue") for o in result.get("configOptions") or [] if o["id"] == "mode"), None)
        if self.projected and mode not in (None, "default", "plan", "auto", "accept-edits"):
            raise RuntimeFault("PERMISSION_DENIED", "Unavailable permission mode")
        if not self.commands and mode in ("auto", "accept-edits"):
            await self.rpc.request("session/set_mode", {"sessionId": thread.id, "modeId": "default"})
            if "permission" in thread.controls.options:
                thread.controls.options["permission"][1]["value"] = "default"
            thread.controls.notice = "电脑未授权命令执行，已将权限收窄为逐次确认。"

    async def options(self, thread):
        result = thread.controls.view(self, thread)
        if self.turbo:
            result["permission"] = {"value": "turbo", "choices": [{"id": "turbo", "name": "Turbo", "elevated": True}]}
            result["notice"] = "独立 Turbo 对话会跳过大部分工具审批。需要常规权限时请新建普通对话。"
        return result

    async def select(self, thread, option, value):
        require(not self.turbo or option != "permission", "PROVIDER_UNSUPPORTED", "Turbo 权限由启动时确定。")
        current = await self.options(thread)
        require(not thread.running and not thread.stopping, "PROVIDER_BUSY", "请等待当前回合结束。")
        require(current["editable"], "PROVIDER_READ_ONLY", "此对话当前不可编辑。")
        control = thread.controls
        previous_usage = control.usage
        require(any(choice["id"] == value for choice in current.get(option, {}).get("choices", [])),
                "INVALID_REQUEST", "此选项不可用，请刷新后重新选择。")
        config, selection = control.options[option]
        if config is None:
            await self.rpc.request("session/set_mode", {"sessionId": thread.id, "modeId": value})
            selection["value"] = value
        else:
            result = await self.rpc.request("session/set_config_option", {
                "sessionId": thread.id, "configId": config, "value": value})
            control.options = acp_options(result, self.commands)
        if option == "permission":
            control.notice = ""
        # ACP can report the new capacity before acknowledging the option change.
        if option in ("model", "window") and control.usage is previous_usage:
            control.usage = {}
        return await self.options(thread)

    async def acp_load(self, thread):
        require(self.capabilities.get("loadSession"), "PROVIDER_UNSUPPORTED", "当前版本不支持恢复已保存的对话。")
        thread.items.clear()
        thread.close_activities("unknown")
        thread.controls.commands = []
        result = await self.rpc.request("session/load", {"sessionId": thread.id, **self.session_options()},
                                       writer_id=thread.id)
        require(result.get("sessionId", thread.id) == thread.id, "LOGIN_CHANGED", "当前原生会话已变更。")
        await self.acp_mode(thread, result)
        thread.close_activities("unknown")
        thread.loaded = True

    async def load(self, thread, sending):
        if thread.loaded:
            return
        await self.acp_load(thread)

    async def submit(self, thread, text, images=()):
        require(not self.turbo or self.commands, "PERMISSION_DENIED", "电脑已撤销 Turbo 所需权限。")
        require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
        require(not thread.stopping, "PROVIDER_BUSY", "正在停止，请等待当前回合结束。")
        blocks = [{"type": "text", "text": text}] if text.strip() else []
        if images:
            require(self.capabilities.get("promptCapabilities", {}).get("image"), "PROVIDER_UNSUPPORTED",
                    "当前版本的 Antigravity 未声明图片输入支持，请更新 CLI。")
            blocks.extend({"type": "image", "mimeType": i["mime_type"], "data": i["data"]} for i in images)
        mode = thread.controls.options.get("permission")
        if mode:
            require(mode[1]["value"] in {v["id"] for v in mode[1]["choices"]}, "PERMISSION_DENIED",
                    "当前权限超出电脑授权，请先选择可用模式。")
        steering = thread.running
        if not steering:
            thread.running, thread.state, thread.detail = True, "running", ""
        try:
            thread.in_flight += 1
            reply = await self.rpc.begin("session/prompt", {"sessionId": thread.id, "prompt": blocks})
            thread.items.extend(messages("user", text or "[图片]", image_ids=[i["artifact_id"] for i in images]))
            task = asyncio.create_task(self.acp_result(thread, reply))
            thread.prompts.add(task)
        except RuntimeFault as error:
            thread.in_flight -= 1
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
                await self.rpc.write({"method": "session/cancel", "params": {"sessionId": thread.id}})
                for prompt in list(thread.pending.values()):
                    cancelled = {"action": "cancel"} if prompt.business_input else {"outcome": {"outcome": "cancelled"}}
                    await self.rpc.write({"id": prompt.request, "result": cancelled})
            except RuntimeFault:
                thread.stopping = False
                raise
            if thread.running:
                thread.detail = "已请求停止，等待电脑端确认。"
                thread.pending.clear()
                thread.state = "running"
        return {"state": thread.state}

    async def requested(self, thread, request, method, params):
        if method == "elicitation/create":
            return await elicitation(self, thread, request, params)
        active = (method == "session/request_permission" and thread and thread.running and not thread.stopping)
        if active and (not self.projected or self.projected_commands):
            try:
                if not params["toolCall"].get("title"):
                    tool = params["toolCall"]
                    step = thread.activities.get("activity:" + tool["toolCallId"])
                    if step and step["state"] == "running" and step["title"] != "调用工具":
                        params = params | {"toolCall": tool | {"title": step["title"]}}
                choice = permission(request, method, params, thread.changes, self.commands)
            except (KeyError, TypeError, ValueError):
                choice = None
            if choice and len(encode(choice.view(""))) <= 65536:
                thread.pending[identity()] = choice
                thread.state = "waiting"
                await thread.changed()
                return
            thread.detail = "手机暂不支持此确认格式，已取消该请求。请在原客户端核对。"
            await thread.changed()
        if method == "session/request_permission":
            response = {"result": {"outcome": {"outcome": "cancelled"}}}
        else:
            response = {"error": {"code": -32601 if active else -32001,
                                  "message": "Unsupported mobile request" if active else "Inactive request"}}
        await self.rpc.write({"id": request, **response})

    async def receive(self, packet):
        method, params = packet["method"], packet.get("params") or {}
        thread = self.threads.get(params.get("sessionId"))
        if "id" in packet:
            await self.requested(thread, packet["id"], method, params)
        elif method == "session/update" and await self.child_update(params["sessionId"], params["update"], acp_tool):
            return
        elif not thread and self.opening and method == "session/update" and (
                params["update"]["sessionUpdate"] == "available_commands_update"):
            # An ACP peer may send its command list in the same read as the new-session reply.
            self.initial_commands[params["sessionId"]] = params["update"]
        elif thread and method == "session/update":
            await self.acp_update(thread, params["update"])

    async def acp_update(self, thread, update):
        kind, content = update["sessionUpdate"], update.get("content") or {}
        replay = not thread.loaded and not thread.running
        if kind == "usage_update":
            thread.controls.token_usage(update["used"], update["size"])
            cost = update.get("cost")
            if not self.workspace_client and isinstance(cost, dict) and cost.get("amount") is not None:
                model = thread.controls.options.get("model")
                await self.emit({"kind": "provider.usage", "thread_id": thread.id,
                                 "record": [thread.id, "session"], "usage": {}, "billing": "unknown",
                                 "model": model[1].get("value") if model else None,
                                 "amount": cost["amount"], "currency": cost.get("currency")})
            await thread.changed()
        elif kind == "config_option_update":
            thread.controls.options = acp_options(update, self.commands)
            await self.controls_changed(thread)
        elif kind == "current_mode_update" and "permission" in thread.controls.options:
            thread.controls.options["permission"][1]["value"] = update["currentModeId"]
            await self.controls_changed(thread)
        elif kind == "available_commands_update":
            thread.controls.commands = [{"id": "/" + command["name"].lstrip("/"),
                "name": joined(command.get("description"), (command.get("input") or {}).get("hint"))[:256]}
                for command in update["availableCommands"]]
            await self.controls_changed(thread)
        elif kind == "session_info_update" and update.get("title"):
            thread.title = update["title"][:120]
        elif thread.running or replay:
            if kind != "agent_thought_chunk" and thread.thought:
                thought = thread.activities["activity:" + thread.thought]
                await thread.progress(thought | {"state": "completed"}, replay=replay)
                thread.thought = None
            if kind in ("tool_call", "tool_call_update"):
                key = update["toolCallId"]
                step = acp_tool(key, update, thread.activities.get("activity:" + key, {}))
                await thread.progress(step, replay=replay)
            elif kind == "plan":
                thread.plan = thread.plan or identity()
                await thread.progress(activity(thread.plan, "plan", "计划", plan_text(update["entries"])), replay=replay)
            elif kind == "agent_thought_chunk" and content.get("type") == "text" and content["text"]:
                # ACP's user-facing text only. Ignore provider metadata, raw model and binary blocks.
                thread.thought = thread.thought or identity()
                await thread.progress(activity(thread.thought, "reasoning", "思考摘要"),
                                      content["text"], replay=replay)
            elif kind in ("agent_message_chunk", "user_message_chunk") and content.get("type") == "text":
                text = content["text"]
                if thread.running:
                    if kind == "agent_message_chunk":
                        await thread.changed(text)
                else:
                    role = "assistant" if kind == "agent_message_chunk" else "user"
                    if role == "user":
                        thread.plan = None
                    if thread.items and thread.items[-1]["role"] == role:
                        text = thread.items.pop()["text"] + text
                    thread.items.extend(messages(role, text))

    async def acp_result(self, thread, reply):
        failure = None
        try:
            result = await reply
        except RuntimeFault as error:
            failure = error.safe_message
        finally:
            thread.prompts.discard(asyncio.current_task())
            thread.in_flight -= 1
        if not thread.running:
            return
        if thread.in_flight:
            if failure:
                thread.detail = failure
                await thread.changed()
        elif failure:
            if self.workspace_client:
                await self.reviews.finish("failed")
            await thread.finish("failed", failure)
        else:
            if self.workspace_client and result.get("usage"):
                # ACP reports totals for the current turn. Context occupation
                # from usage_update is not additional model input.
                model = thread.controls.options.get("model")
                usage = result["usage"]
                await self.emit({"kind": "provider.usage", "thread_id": thread.id, "record": self.turn_id,
                                 "billing": "api", "model": model[1]["value"] if model else None,
                                 "usage": {"input_tokens": usage.get("inputTokens"),
                                           "output_tokens": usage.get("outputTokens"),
                                           "cached_input_tokens": usage.get("cachedReadTokens"),
                                           "cache_write_tokens": usage.get("cachedWriteTokens")}})
            reason = result["stopReason"]
            if self.workspace_client:
                await self.reviews.finish(reason)
            if reason == "cancelled":
                await thread.finish("interrupted")
            elif reason == "end_turn":
                await thread.finish("idle")
            else:
                await thread.finish("failed", "Antigravity 未能完成本次请求，请检查电脑端。")


class Provider(ACPWorkspaceProvider, Antigravity):
    channel = None

    async def verify_workspace(self, environment):
        require((environment.get("os"), environment.get("path_separator")) in {("Windows", "\\"), ("Linux", "/")},
                "PROVIDER_UNSUPPORTED", "Expected a Windows or Linux project")
        self.launch_environment, account, self.definition, self.build = await workspace.prepare_client(
            self.executable, self.directory, getattr(self, "workspace_build", None))
        self.startup_arguments = ("--agent", workspace.AGENT, "--disable-telemetry",
                                  "--include-default-customizations=false")
        preferred = project_tools.web_names(environment)
        project = WorkspaceTools(environment, self.workspace_call, preferred=preferred)
        tools = project_tools.declarations(project.declarations())
        self.project_prompt = await workspace.project_prompt(environment, self.workspace_call, tools)
        self.project_tools = {item["name"] for item in tools}
        self.reviewer = self.definition.with_name(subagents.REVIEWER + ".md")
        atomic_write(self.reviewer, subagents.DEFINITION.encode())
        self.reviews = subagents.Reviews(self, environment)
        env = self.launch_environment
        self.channel = ModelChannel(env.pop("GOOGLE_GEMINI_BASE_URL"), auth_header="x-goog-api-key",
                                    api_key=env.pop("GEMINI_API_KEY"), allowed=subagents.allowed,
                                    transform=self.reviews.transform, inspect_response=self.reviews.inspect_response)
        env.update(GOOGLE_GEMINI_BASE_URL=await self.channel.start(), GEMINI_API_KEY=self.channel.token)
        self.options_file = self.directory / "project-options.json"
        self.permissions = json.loads(self.options_file.read_bytes()) if self.options_file.is_file() else {}
        self.writable = environment["write"]
        return {"build": self.build, "account": account, "preferred_tools": preferred,
                "write": self.writable and self.permissions.get("permission") == "workspace-write",
                "confirm": self.permissions.get("review") != "never",
                "routes": {"files": "project", "commands": "project" if environment["commands"] else "disabled",
                           "tools": "project", "instructions": "project",
                           "network": "project" if environment["network"] == "allow" else "disabled",
                           "children": "project", "background": "disabled"}}

    async def close(self):
        try:
            await super().close()
        finally:
            if self.channel:
                await self.channel.close()

    async def initialize(self, rpc):
        if not self.workspace_client:
            return await super().initialize(rpc)
        # Do not advertise editor file or terminal callbacks. All work goes
        # through the project MCP server and its active turn.
        hello = await rpc.request("initialize", {"protocolVersion": 1, "clientCapabilities": {},
                                                "clientInfo": {"name": "oea", "version": __version__}})
        self.capabilities = hello.get("agentCapabilities", {})
        native = self.capabilities.get("_meta", {}).get("antigravity", {})
        require(hello.get("protocolVersion") == 1 and hello.get("agentInfo", {}).get("version") == self.build
                and native.get("systemPrompt", {}).get("append") and self.capabilities.get("loadSession"),
                "PROVIDER_UNSUPPORTED", "Antigravity workspace capabilities changed")

    def session_options(self):
        if not self.workspace_client:
            return super().session_options()
        # A missing --agent definition makes the CLI fall back to its general
        # agent. Do not allow that fallback on session creation or reload.
        require(self.definition.is_file() and self.definition.read_bytes() == workspace.DEFINITION.encode()
                and self.reviewer.is_file() and self.reviewer.read_bytes() == subagents.DEFINITION.encode(),
                "PROVIDER_UNSUPPORTED", "The dedicated Antigravity agent is unavailable")
        bridge = mcp_server(self.provider, workspace=True)
        bridge["args"] = ["-I", "-B", str(Path(project_tools.__file__).resolve())]
        return {"cwd": str(self.directory), "mcpServers": [bridge],
                "_meta": {"antigravity": {"systemPrompt": {"append": self.project_prompt}}}}

    async def requested(self, thread, request, method, params):
        if not self.workspace_client:
            return await super().requested(thread, request, method, params)
        if method != "session/request_permission":
            await self.rpc.write({"id": request, "error": {"code": -32601, "message": "Unsupported request"}})
            return
        active = thread and thread.running and not thread.stopping and thread.id == params.get("sessionId")
        identity = params.get("toolCall", {}).get("toolCallId", "")
        active = active and self.reviews.permits(identity)
        group = getattr(self, "group_active", False) and active and ":" not in identity
        names = self.project_tools | {"reply_to_group"} if group else self.project_tools
        choice = workspace.permission(params, names) if active else None
        result = {"outcome": "selected", "optionId": choice} if choice else {"outcome": "cancelled"}
        await self.rpc.write({"id": request, "result": {"outcome": result}})

    async def create(self, window=None):
        result = await super().create(window)
        if self.workspace_client:
            tid = result["conversation_id"]
            defaults = {k: v for (session, k), v in self.workspace_client.defaults.items() if session == tid}
            self.permissions.update(thread=tid, defaults=defaults)
            atomic_write(self.options_file, encode(self.permissions).encode())
        return result

    async def resume(self, thread_id, *, launch_mode=None):
        if not self.workspace_client:
            return await super().resume(thread_id, launch_mode=launch_mode)
        require(not launch_mode and self.permissions.get("thread") == thread_id,
                "LOGIN_CHANGED", "Antigravity session changed")
        return await self.prepare(thread_id)

    async def acp_load(self, thread):
        if not self.workspace_client:
            return await super().acp_load(thread)
        require(self.permissions.get("thread") == thread.id, "LOGIN_CHANGED", "Antigravity session changed")
        self.workspace_client.defaults.update({(thread.id, k): v for k, v in self.permissions["defaults"].items()})
        await super().acp_load(thread)
        # Loading the conversation can reset model and effort.
        # A model change may itself replace the other native selections.
        saved = self.permissions.get("overrides", {})
        current = self.workspace_client.options[thread.id]
        pending = {k: v for k, v in saved.items() if current.get(k, {}).get("value") != v}
        if pending:
            try:
                await super().workspace_configure(thread.id, saved if "model" in pending else pending)
            except BaseException:
                thread.loaded = False
                raise

    async def workspace_controls(self, thread_id):
        view = await super().workspace_controls(thread_id)
        for name, values in (("permission", ("read-only", "workspace-write")), ("review", ("ask", "never"))):
            view["options"].append({"id": name, "name": "Workspace permissions" if name == "permission" else "Review",
                                    "choices": [{"id": v, "name": v} for v in values],
                                    "value": self.permissions.get(name, values[0]), "editable": self.writable,
                                    "inherited": name not in self.permissions, "effect": "immediate"})
        return view

    async def workspace_configure(self, thread_id, changes):
        selected = {k: v for k, v in changes.items() if k not in {"permission", "review"}}
        updated = dict(self.permissions)
        if len(selected) != len(changes):
            require(self.writable, "PERMISSION_DENIED", "The project is read-only")
            for key in changes.keys() - selected.keys():
                if changes[key] is None:
                    updated.pop(key, None)
                else:
                    updated[key] = changes[key]
        if selected:
            native = await super().workspace_configure(thread_id, selected)
            requested = updated.get("overrides", {}) | selected
            updated["overrides"] = {opt["id"]: opt["value"] for opt in native["options"]
                                    if requested.get(opt["id"]) == opt["value"]}
        atomic_write(self.options_file, encode(updated).encode())
        self.permissions = json.loads(self.options_file.read_bytes())
        self.workspace_client.write = self.writable and self.permissions.get("permission") == "workspace-write"
        self.workspace_client.confirm = self.permissions.get("review") != "never"
        return await self.workspace_controls(thread_id)

    async def send(self, thread_id, text, images=()):
        self.group_active = False
        return await super().send(thread_id, text, images)

    async def wake(self, thread_id, message, images=()):
        if not self.workspace_client:
            return await super().wake(thread_id, message, images)
        self.group_active = True
        return await super().send(thread_id, group_prompt(message), images)

    async def submit(self, thread, text, images=()):
        if self.workspace_client:
            require(not text.lstrip().startswith("/"), "PERMISSION_DENIED",
                    "Use the project conversation settings instead of CLI commands")
            self.turn_id = identity()
            self.reviews.begin(thread, self.turn_id)
        try:
            return await super().submit(thread, text, images)
        except BaseException:
            if self.workspace_client:
                await self.reviews.finish("failed")
            raise

    async def acp_mode(self, thread, result):
        if self.workspace_client:
            self.workspace_client.update(thread, result)
            await self.reviews.attach(thread.id)
        await super().acp_mode(thread, result)
