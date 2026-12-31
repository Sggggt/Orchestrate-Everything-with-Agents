"""One Claude Code stream-json session per isolated provider worker."""

import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

from oea.budgets.metering import account_key, claude_billing
from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.activity import activity
from oea.plugins.providers.cli import CLIProvider, Thread, identity, messages
from oea.plugins.providers.group_reply import prompt as group_prompt
from oea.plugins.providers.options import selection
from oea.plugins.providers.prompts import Prompt
from oea.plugins.providers.transport import Connection, writer_conflict
from oea.stdio.process_tree import OwnedProcessTree
from .adapter.children import ProjectChildren
from .workspace import SessionSettings, WorkspaceServer, verify_access, verify_client


DENY = {"behavior": "deny", "message": "The requested operation was declined."}


def business_questions(data):
    fields = data.get("questions")
    require(isinstance(fields, list) and 0 < len(fields) <= 4, "INVALID_REQUEST", "Invalid question")
    questions = []
    for index, field in enumerate(fields):
        require(isinstance(field, dict) and isinstance(field.get("question"), str) and field["question"]
                and not field.get("secret") and isinstance(field.get("options"), list)
                and 1 <= len(field["options"]) <= 10, "INVALID_REQUEST", "Invalid question")
        choices = []
        for option in field["options"]:
            require(isinstance(option, dict) and isinstance(option.get("label"), str) and option["label"],
                    "INVALID_REQUEST", "Invalid answer")
            choices.append({"id": option["label"], "name": option["label"]})
        questions.append({"id": f"q{index}", "label": field["question"], "required": True,
                          "choices": choices, "multiple": bool(field.get("multiSelect")), "other": True, "secret": False})
    return questions


def projected_arguments(provider):
    from oea.plugins.providers.projection import mcp_server
    server = mcp_server("claude-code")
    name = server["name"]
    # Credentials and the private worker route never appear on the command line.
    environment = {item["name"]: "${" + item["name"] + "}" for item in server["env"]}
    config = {"mcpServers": {name: {"type": "stdio", "command": server["command"],
                                    "args": server["args"], "env": environment}}}
    tools = ["Read", "Glob", "Grep", "AskUserQuestion"]
    if provider.projected_commands:
        tools.extend(["Edit", "Write", "Bash"])
    return ["--setting-sources", "", "--permission-prompt-tool", "stdio",
            "--strict-mcp-config", "--mcp-config", json.dumps(config, separators=(",", ":")),
            "--tools", ",".join(tools), "--settings", json.dumps({"permissions": {"ask": tools}})]


class Stream(Connection):
    """Claude control envelopes and native events share one ordered pipe."""

    tree = None

    async def close(self, timeout=2):
        try:
            await super().close(timeout)
        finally:
            if self.tree:
                self.tree.close()

    async def control(self, subtype, *, writer_id=None, **options):
        key = identity()
        reply = self.pending[key] = asyncio.get_running_loop().create_future()
        try:
            await self.write({"type": "control_request", "request_id": key,
                              "request": {"subtype": subtype, **options}})
            result = await asyncio.wait_for(reply, 25)
            if result["subtype"] == "success":
                return result.get("response") or {}
            if writer_conflict(result.get("error"), writer_id):
                raise RuntimeFault("PROVIDER_EXTERNAL_CONTROL", "此对话由原窗口控制。")
            raise RuntimeFault("PROVIDER_ERROR", "Claude Code 拒绝了该操作。")
        except TimeoutError:
            raise RuntimeFault("PROVIDER_TIMEOUT", "Claude Code 未确认操作，请检查原对话。") from None
        finally:
            self.pending.pop(key, None)

    async def read(self):
        try:
            while line := await self.process.stdout.readline():
                packet = json.loads(line)
                if packet["type"] == "control_response":
                    result = packet["response"]
                    future = self.pending.get(result["request_id"])
                    if future and not future.done():
                        future.set_result(result)
                else:
                    await self.receive(packet)
        except (ValueError, KeyError, TypeError, OSError, RuntimeFault):
            self.transport.close()
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(RuntimeFault("PROVIDER_DISCONNECTED", "请更新 Claude Code 并检查登录。"))
            await self.disconnected()


class Provider(CLIProvider):
    native_id_field = "session_id"
    permission = "dontAsk"
    chunked_messages = True
    projected = False
    projected_commands = False
    workspace_server = None
    delegation = None

    async def bind_workspace(self, environment):
        require(self.projected and not self.rpc and not self.threads, "PERMISSION_DENIED", "Session already open")
        self.launch_environment, build, account = await verify_client(self.executable, self.directory)
        expected = getattr(self, "workspace_build", None)
        require(not expected or expected == build, "PROVIDER_UNSUPPORTED", "Unverified Claude Code build")
        self.settings = SessionSettings(self.directory, environment)
        self.workspace_server = WorkspaceServer(environment, self.workspace_call)
        self.workspace_tasks = {}
        self.workspace_init = await self.workspace_server.initialization()
        if expected and environment.get("os_version"):
            self.workspace_server.enable_search(self.launch_environment)
            self.delegation = ProjectChildren(self)
            await self.delegation.prepare()
        policy = self.settings.policy()
        return {"build": build, "account": account, "write": policy["write"], "confirm": policy["confirm"], "reload": True,
                "routes": {"files": "project", "commands": "project", "tools": "project",
                           "instructions": "project", "network": "project",
                           "children": "project" if self.delegation else "disabled", "background": "disabled"}}

    async def workspace_reload(self, thread_id, environment):
        thread = await self.native_thread(thread_id)
        require(thread.loaded and not thread.running and not thread.stopping and not self.workspace_tasks,
                "PROVIDER_BUSY", "Wait for the current turn")
        current = self.workspace_server
        # Child tool names, SDK aliases and required instructions were supplied at CLI initialization.
        if current.environment.get("required_skills") or environment.get("required_skills"):
            return {"reloaded": False}
        updated = WorkspaceServer(environment, self.workspace_call)
        if self.delegation and current.tools.keys() != updated.tools.keys():
            return {"reloaded": False}
        if current.search:
            updated.search = True
            for name, tool in updated.tools.items():
                if not updated.project.tools[name].get("id"):
                    tool["_meta"] = {"anthropic/alwaysLoad": True}
        # An unchanged SDK server name alone does not invalidate the CLI's tools/list cache.
        removed = await self.rpc.control("mcp_set_servers", servers={})
        if removed.get("errors"):
            return {"reloaded": False}
        self.workspace_server = updated
        return {"reloaded": await updated.reconnect(self.rpc)}

    async def children(self, thread_id, parent_id=None, cursor=None):
        await self.native_thread(thread_id)
        if not self.delegation:
            return {"thread_id": thread_id, "items": [], "cursor": None}
        return self.delegation.children(thread_id, parent_id, cursor)

    async def child_history(self, thread_id, child_id, cursor=None):
        await self.native_thread(thread_id)
        require(self.delegation, "NOT_FOUND", "No projected tasks")
        return self.delegation.history(thread_id, child_id, cursor)

    async def workspace_controls(self, thread_id):
        require(self.workspace_server, "PERMISSION_DENIED", "No bound work environment")
        await self.native_thread(thread_id)
        return self.settings.view(await self.settings.read())

    async def workspace_configure(self, thread_id, changes):
        require(self.workspace_server, "PERMISSION_DENIED", "No bound work environment")
        thread = await self.native_thread(thread_id)
        require(not thread.running, "PROVIDER_BUSY", "Wait for the current turn")
        return await self.settings.update(changes)

    async def new(self, context_window=None, *, launch_mode=None):
        require(not launch_mode, "PERMISSION_DENIED", "Choose the standard launch mode")
        require(not self.threads, "LOGIN_CHANGED", "该进程已有对话。")
        tid = str(uuid4())
        self.thread = self.threads[tid] = Thread(self, tid)
        await self.start("--session-id")
        return self.thread.summary()

    async def resume(self, thread_id):
        require(not self.threads, "LOGIN_CHANGED", "该进程已有对话。")
        self.thread = self.threads[thread_id] = Thread(self, thread_id)
        # Viewing the saved transcript must not start a new CLI turn.
        if self.workspace_server:
            await self.start("--resume")
            if self.delegation:
                self.delegation.restore(thread_id)
        return self.thread.summary()

    async def start(self, flag):
        self.billing, self.account, self.limits = "unknown", "", {}
        self.authorized = self.commands
        if self.workspace_server:
            await verify_access(self.launch_environment)
            if self.delegation:
                await self.delegation.start()
            self.permission = "default"
        elif self.projected:
            self.permission = "manual"
        elif not self.authorized:
            self.permission = "dontAsk"
        args = [*self.executable, "-p", "--verbose", "--input-format", "stream-json",
                "--output-format", "stream-json", "--include-partial-messages",
                flag, self.thread.id, "--permission-mode", self.permission]
        if self.workspace_server:
            args.extend(self.workspace_server.arguments(children=bool(self.delegation)))
        elif self.projected:
            args.extend(projected_arguments(self))
        elif not self.commands:
            args.extend(["--safe-mode", "--setting-sources", "", "--strict-mcp-config", "--tools", "Read,Glob,Grep"])
        self.rpc = Stream(self.receive, self.disconnected, None)
        await self.rpc.open(self.directory, args, env=self.launch_environment if self.workspace_server else None)
        try:
            if self.delegation and os.name == "nt":
                # An IDE discovery helper may otherwise outlive the CLI and
                # retain the private working directory after sign-out.
                try:
                    self.rpc.tree = OwnedProcessTree(self.rpc.process)
                except OSError:
                    raise RuntimeFault("PROVIDER_UNAVAILABLE", "Cannot manage the Claude Code helper processes") from None
            hello = await self.rpc.control("initialize", writer_id=self.thread.id if flag == "--resume" else None,
                                           **(self.workspace_init if self.workspace_server else {}))
            if self.workspace_server:
                account = hello.get("account") or {}
                require(account.get("apiKeySource") == "ANTHROPIC_API_KEY" and account.get("tokenSource") == "none",
                        "LOGIN_CHANGED", "Claude Code did not use the selected API key")
                if self.delegation:
                    require([agent["name"] for agent in hello.get("agents", [])] == ["project"],
                            "PROVIDER_UNSUPPORTED", "Unexpected native agent catalog")
                await self.settings.attach(self.rpc, hello.get("models", []),
                                           self.launch_environment.get("ANTHROPIC_MODEL"), resume=flag == "--resume")
        except (RuntimeFault, asyncio.CancelledError):
            await self.rpc.close()
            self.rpc = None
            raise
        self.identify(hello.get("account") or {})
        self.catalog = {m["value"]: m["displayName"] for m in hello.get("models", [])}
        self.model = "default"
        self.thread.loaded = True

    async def disconnected(self):
        if not self.closed:
            if self.delegation:
                self.delegation.finish()
            self.thread.loaded = False
            self.thread.read_only = True
            await self.thread.finish("unknown", "Claude Code 已断开，请在电脑端核对原会话。")

    async def native_thread(self, tid):
        require(tid in self.threads, "NOT_FOUND", "仅能访问此插件新建的 Claude Code 对话。")
        return self.threads[tid]

    async def history(self, thread_id, cursor=None):
        return await (await self.native_thread(thread_id)).history(cursor)

    async def prepare(self, thread_id):
        thread = await self.native_thread(thread_id)
        if not self.rpc:
            await self.start("--resume")
        require(thread.loaded, "PROVIDER_DISCONNECTED", "Claude Code 连接已中断，请核对原对话。")
        require(not thread.running, "PROVIDER_BUSY", "请等待 Claude Code 回合结束。")
        require(not self.authorized or self.commands, "PERMISSION_DENIED", "电脑端权限已变化，请新建对话。")
        return thread.summary()

    async def controls(self, thread_id):
        thread = await self.native_thread(thread_id)
        allowed = self.commands and (not self.rpc or self.authorized)
        editable = allowed if not self.rpc else thread.loaded and (not self.authorized or self.commands)
        view = {"editable": editable and not thread.running, "commands": [],
                "notice": "未获许可的工具请求会被拒绝。" if allowed else "仅开放只读工具。"}
        if allowed:
            view["permission"] = selection(self.permission,
                {"dontAsk": "仅已授权工具", "plan": "计划模式", "acceptEdits": "允许编辑"},
                {"acceptEdits": "允许 Claude Code 自动接受文件编辑。"}, ("acceptEdits",))
        if self.catalog:
            view["model"] = selection(self.model, self.catalog)
        return view

    async def configure(self, thread_id, option, value):
        require(not self.projected, "PERMISSION_DENIED", "The running computer controls this session")
        if option == "permission":
            view = await self.controls(thread_id)
            require(view["editable"] and any(v["id"] == value for v in view.get("permission", {}).get("choices", [])),
                    "PERMISSION_DENIED", "当前会话不可切换到此权限。")
            if self.rpc:
                await self.rpc.control("set_permission_mode", mode=value)
            self.permission = value
            return await self.controls(thread_id)
        await self.prepare(thread_id)
        require(option == "model" and value in self.catalog, "INVALID_REQUEST", "请选择可用模型。")
        await self.rpc.control("set_model", model=value)
        self.model = value
        return await self.controls(thread_id)

    async def send(self, thread_id, text, images=()):
        if self.workspace_server:
            await self.workspace_server.group_access(self.rpc, False)
        return await super().send(thread_id, text, images)

    async def wake(self, thread_id, message, images=()):
        if not self.workspace_server:
            return await super().wake(thread_id, message, images)
        await self.workspace_server.group_access(self.rpc, True)
        return await super().send(thread_id, group_prompt(message), images)

    async def submit(self, thread, text, images=()):
        await self.prepare(thread.id)
        blocks = [{"type": "image", "source": {"type": "base64", "media_type": i["mime_type"],
                                               "data": i["data"]}} for i in images]
        if text.strip():
            blocks.append({"type": "text", "text": text})
        thread.running, thread.state, thread.detail = True, "running", ""
        self.responses = {}
        self.usage_turn = identity()
        await self.record(messages("user", text or "[图片]", image_ids=[i["artifact_id"] for i in images]))
        thread.title = thread.title or text[:120] or "图片"
        try:
            await self.rpc.write({"type": "user", "session_id": thread.id, "parent_tool_use_id": None,
                                  "message": {"role": "user", "content": blocks}})
        except RuntimeFault:
            await thread.finish("unknown", "发送未确认，请核对原会话。")
            raise
        return {"state": thread.state}

    async def record(self, messages):
        items = list(messages)
        self.thread.items.extend(items)
        await self.emit({"kind": "provider.transcript", "thread_id": self.thread.id, "items": items})

    async def stop(self, thread_id):
        thread = await self.native_thread(thread_id)
        require(thread.running, "PROVIDER_INACTIVE", "当前没有活动回合。")
        thread.stopping = True
        try:
            await self.rpc.control("interrupt")
        except RuntimeFault:
            thread.stopping = False
            raise
        return {"state": thread.state}

    async def close(self):
        self.closed = True
        if self.workspace_server:
            tasks = tuple(self.workspace_tasks.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        if self.rpc:
            await self.rpc.close()
        if self.delegation and self.delegation.channel:
            await self.delegation.channel.close()

    async def respond(self, request, result):
        await self.rpc.write({"type": "control_response", "response": {
            "request_id": request, "subtype": "success", "response": result}})

    async def workspace_response(self, request, body):
        try:
            try:
                response = await self.workspace_server.handle(self.thread, body)
            except (RuntimeFault, ValueError, KeyError, TypeError):
                await self.rpc.write({"type": "control_response", "response": {
                    "request_id": request, "subtype": "error", "error": "Invalid project request"}})
            else:
                await self.respond(request, response)
        finally:
            self.workspace_tasks.pop(request, None)

    async def requested(self, packet):
        thread = self.thread
        request, body = packet["request_id"], packet["request"]
        if self.workspace_server and body.get("subtype") == "mcp_message":
            if request not in self.workspace_tasks:
                self.workspace_tasks[request] = asyncio.create_task(self.workspace_response(request, body))
            return
        if body.get("subtype") != "can_use_tool":
            await self.rpc.write({"type": "control_response", "response": {
                "request_id": request, "subtype": "error", "error": "Unsupported request"}})
            return
        tool, data = body.get("tool_name"), body.get("input")
        if not thread.running or thread.stopping or not isinstance(data, dict):
            return await self.respond(request, DENY)
        if any(p.request == request for p in thread.pending.values()):
            return
        yes = {"behavior": "allow", "updatedInput": data}
        if self.workspace_server:
            if self.delegation and tool == "Agent":
                return await self.respond(request, yes if self.delegation.permit(body) else DENY)
            if body.get("agent_id") and not (self.delegation and body["agent_id"] in self.delegation.active
                                              and tool in self.delegation.tools):
                return await self.respond(request, DENY)
            return await self.respond(request, yes if self.workspace_server.permits(tool) else DENY)
        if tool == "AskUserQuestion":
            try:
                questions = business_questions(data)
            except RuntimeFault:
                return await self.respond(request, DENY)
            prompt = Prompt(request, questions[0]["label"], yes, DENY, questions=questions, business_input=True)
        elif self.projected and tool in {"mcp__oea_chat__platform_call", "mcp__oea_chat__platform_guide"}:
            # The projected MCP server independently checks the bound group and operation.
            return await self.respond(request, yes)
        else:
            permitted = self.projected_commands if self.projected else self.commands
            if tool in {"Read", "Grep", "Glob", "Write", "Edit"}:
                path = data.get("file_path") or data.get("path") or "."
                if not isinstance(path, str) or not (self.directory / path).resolve().is_relative_to(self.directory):
                    return await self.respond(request, DENY)
                if tool in {"Read", "Grep", "Glob"} or permitted and self.managed_write:
                    return await self.respond(request, yes)
                description = f"修改文件 · {path}"
            elif tool == "Bash" and isinstance(data.get("command"), str):
                description = "执行命令 · " + data["command"]
            else:
                return await self.respond(request, DENY)
            if not permitted:
                return await self.respond(request, DENY)
            prompt = Prompt(request, description, yes, DENY)
        thread.pending[identity()] = prompt
        thread.state = "waiting"
        await thread.changed()

    async def approve(self, thread_id, request_id, allow, session, answers):
        thread = await self.native_thread(thread_id)
        require(thread.running and not thread.stopping and request_id in thread.pending,
                "NOT_FOUND", "确认请求已结束。")
        prompt = thread.pending[request_id]
        reply = prompt.reply(allow, session, answers)
        if prompt.business_input and allow:
            response = {q["label"]: ", ".join(reply["answers"][q["id"]]["answers"]) for q in prompt.questions}
            reply = {"behavior": "allow", "updatedInput": dict(reply["updatedInput"], answers=response)}
        del thread.pending[request_id]
        thread.state = "waiting" if thread.pending else "running"
        await self.respond(prompt.request, reply)
        await thread.changed()
        return {"state": thread.state}

    def identify(self, data):
        account = account_key("claude-code", data)
        billing = claude_billing(data)
        if (account and account != self.account) or (billing != "unknown" and billing != self.billing) or (
                self.billing == "api" and data.get("apiKeySource") == "none"):
            self.account, self.billing, self.limits = account, billing, {}

    async def receive(self, packet):
        thread = self.thread
        kind = packet["type"]
        if kind == "rate_limit_event":
            info = packet.get("rate_limit_info") or {}
            period = {"five_hour": 300, "seven_day": 10080}.get(info.get("rateLimitType"))
            used = info.get("utilization")
            if period and isinstance(used, (int, float)):
                self.identify(info)
                if self.billing == "unknown":
                    self.billing = "subscription"
                if self.billing != "subscription":
                    return
                self.limits[str(period)] = {"usedPercent": used * 100, "windowDurationMins": period,
                                           "resetsAt": info.get("resetsAt")}
                await self.emit({"kind": "provider.usage", "limits": self.limits, "account": self.account})
            return
        if kind in {"control_request", "control_cancel_request"}:
            require(packet.get("session_id", thread.id) == thread.id, "LOGIN_CHANGED", "会话身份已更换。")
            if kind == "control_request":
                return await self.requested(packet)
            if self.workspace_server and (task := self.workspace_tasks.get(packet["request_id"])):
                task.cancel()
                return
            for token, prompt in tuple(thread.pending.items()):
                if prompt.request == packet["request_id"]:
                    del thread.pending[token]
                    thread.state = "waiting" if thread.pending else "running"
                    await thread.changed()
            return
        if self.delegation and (kind == "user" or packet.get("parent_tool_use_id") or
                                kind == "system" and packet.get("subtype") in {
                                    "task_started", "task_notification", "compact_boundary"}):
            require(packet.get("session_id") == thread.id, "LOGIN_CHANGED", "Claude Code session changed")
            if thread.running and not packet.get("parent_tool_use_id"):
                await self.delegation.event(thread, packet)
            return
        if kind not in {"assistant", "result", "stream_event"} and not (kind == "system" and packet.get("subtype") == "init"):
            return
        require(packet.get("session_id") == thread.id, "LOGIN_CHANGED", "Claude Code 会话身份已更换。")
        if not thread.running:
            return
        if kind == "system":
            self.identify(packet)
            if self.workspace_server and packet.get("model"):
                self.model = packet["model"]
        if kind == "stream_event":
            delta = packet["event"].get("delta", {})
            if delta.get("type") == "text_delta":
                await thread.changed(delta["text"])
        elif kind == "assistant":
            message = packet["message"]
            if message.get("id") and not packet.get("parent_tool_use_id"):
                self.responses[message["id"]] = message.get("model", self.model)
            # Replace partial deltas with the final, public text once per message.
            thread.live.clear()
            for part in packet["message"]["content"]:
                if part["type"] == "text":
                    await self.record(messages("assistant", part["text"]))
                elif part["type"] == "tool_use":
                    await thread.progress(activity(part["id"], "tool", part["name"], state="requested"))
            await thread.changed()
        elif kind == "result":
            if self.delegation:
                self.delegation.finish()
            # Streaming results cover this turn. modelUsage and total_cost_usd include
            # previous turns and restored history. Per-step output can be a placeholder.
            if packet.get("usage"):
                models = set(self.responses.values())
                model = next(iter(models)) if len(models) == 1 else self.model if not models else ""
                await self.emit({"kind": "provider.usage", "thread_id": thread.id,
                                 "record": packet.get("uuid") or self.usage_turn, "covered": list(self.responses),
                                 "model": model, "usage": packet["usage"],
                                 "billing": self.billing, "account": self.account})
            if packet.get("is_error") or packet.get("subtype") != "success":
                await thread.finish("interrupted" if thread.stopping else "failed",
                                    "请检查 Claude Code 登录、模型与权限。")
            else:
                await thread.finish("idle")
