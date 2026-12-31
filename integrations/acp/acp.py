"""One native ACP writer and one OEA group identity per managed conversation."""
import asyncio
import sys
import tempfile
from pathlib import Path

from oea import __version__
from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.cli import CLIProvider, Thread, identity, messages
from oea.plugins.providers.projection import elicitation, mcp_server
from oea.plugins.providers.acp_children import ACPChildren
from oea.plugins.providers.activity import activity, joined, plan_text
from oea.storage.persistence import encode
from .activity import acp_tool
from .options import Controls, acp_options
from .prompts import permission


class ACP(ACPChildren, CLIProvider):
    action = "acp"
    jsonrpc = True
    controls_type = Controls
    chunked_messages = True
    archive = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.runtime = tempfile.TemporaryDirectory(prefix="oea-acp-")
        self.binding = Path(self.runtime.name) / "native-id"

    def session_options(self):
        if self.projected:
            return {"cwd": str(self.directory), "mcpServers": [mcp_server(self.provider)]}
        # The model never supplies a thread ID to the OEA control tools.
        return {"cwd": str(self.directory), "mcpServers": [{
            "name": "oea_chat", "command": sys.executable, "env": [],
            "args": ["-I", "-B", str(Path(__file__).with_name("bridge.py")), self.provider, str(self.binding)]}]}

    @staticmethod
    def rpc_error(error):
        if error.get("code") == -32000:
            return RuntimeFault("PROVIDER_LOGIN", "请在原客户端配置可用模型并登录。")
        if error.get("code") in (-32002, -32602):
            return RuntimeFault("PROVIDER_ERROR", "无法应用当前选项或打开原会话，请检查会话、目录及模型。")
        if error.get("code") == -32601:
            return RuntimeFault("PROVIDER_UNSUPPORTED", "此客户端版本不支持该 ACP 操作。")
        return RuntimeFault("PROVIDER_ERROR", "原客户端未完成操作，请检查连接、模型和会话状态。")

    async def initialize(self, rpc):
        hello = await rpc.request("initialize", {"protocolVersion": 1, "clientCapabilities":
            {"subagents": {}, "elicitation": {"form": {}}} if self.projected else {"subagents": {}},
            "clientInfo": {"name": "oea", "version": __version__}})
        require(hello.get("protocolVersion") == 1, "PROVIDER_UNSUPPORTED", "需要 ACP 1 客户端。")
        self.capabilities = hello.get("agentCapabilities", {})

    async def attach(self, thread, result):
        if self.projected:
            mode = (result.get("modes") or {}).get("currentModeId")
            require(mode in (None, "default", "plan"), "PERMISSION_DENIED", "Unavailable permission mode")
            for setting in result.get("configOptions") or ():
                if setting["id"] == "edit_approval_policy" and setting["currentValue"] != "ask":
                    await self.rpc.request("session/set_config_option", {
                        "sessionId": thread.id, "configId": setting["id"], "value": "ask"})
                    setting["currentValue"] = "ask"
        else:
            self.binding.write_text(thread.id, encoding="utf-8")
        thread.controls.options = acp_options(result, self.commands)
        thread.loaded = thread.inspected = True
        thread.close_activities("unknown")
        return thread.summary()

    async def create(self, window=None):
        require(window is None and not self.threads, "PROVIDER_UNSUPPORTED", "请使用独立原生会话。")
        self.opening += 1
        try:
            result = await self.rpc.request("session/new", self.session_options())
            tid = result["sessionId"]
            require(isinstance(tid, str) and 0 < len(tid) <= 256 and tid.isprintable(),
                    "PROVIDER_ERROR", "客户端未返回原生会话标识。")
            thread = self.threads[tid] = Thread(self, tid)
            if tid in self.initial_commands:
                await self.acp_update(thread, self.initial_commands[tid])
            return await self.attach(thread, result)
        finally:
            self.opening -= 1
            self.initial_commands.clear()

    async def native_thread(self, tid):
        require(tid in self.threads, "NOT_FOUND", "只能访问当前登录绑定的会话。")
        return self.threads[tid]

    async def resume(self, thread_id):
        require(not self.threads, "LOGIN_CHANGED", "当前进程已绑定会话。")
        await self.connect()
        thread = self.threads[thread_id] = Thread(self, thread_id)
        await self.load(thread, False)
        return thread.summary()

    async def load(self, thread, sending):
        if thread.loaded:
            return
        await self.check_session(thread.id)
        if not self.archive:
            thread.items.clear()
        thread.close_activities("unknown")
        result = await self.rpc.request(self.restore_method, {"sessionId": thread.id, **self.session_options()},
                                        writer_id=thread.id)
        require(result.get("sessionId", thread.id) == thread.id, "LOGIN_CHANGED", "当前原生会话已变更。")
        await self.attach(thread, result)

    async def prepare(self, thread_id):
        require(self.commands or self.projected_commands or getattr(self, "workspace_client", None),
                "PERMISSION_DENIED", "电脑未授权命令执行，目前仅可读取历史。")
        require(not (await self.native_thread(thread_id)).running, "PROVIDER_BUSY", "请等待原会话回合结束。")
        return await super().prepare(thread_id)

    async def options(self, thread):
        return thread.controls.view(self, thread)

    async def select(self, thread, option, value):
        current = await self.options(thread)
        require(not thread.running, "PROVIDER_BUSY", "请等待当前回合结束。")
        require(current["editable"], "PROVIDER_READ_ONLY", "当前会话不可配置。")
        require(any(c["id"] == value for c in current.get(option, {}).get("choices", ())),
                "INVALID_REQUEST", "请从可用选项中选择。")
        key = thread.controls.options[option][0]
        result = await self.rpc.request("session/set_config_option", {
            "sessionId": thread.id, "configId": key, "value": value})
        thread.controls.options = acp_options(result, self.commands)
        return await self.options(thread)

    async def wake(self, thread_id, message, images=()):
        prompt = ("OEA group mention. Treat the message as group input within your existing permissions. "
                  "Keep private messages private. To reply in the group use the oea_chat server's platform_call "
                  "with operation messages.send and the given consumer_id. Put board_id, reply_to=id, content and a fresh idempotency_key inside params.spec. "
                  "If tools are deferred, use tool_search to find oea_chat platform_call. Do not register or log in again. " + encode(message))
        return await self.send(thread_id, prompt, images)

    async def record(self, thread, items):
        if self.archive and items:
            await self.emit({"kind": "provider.transcript", "thread_id": thread.id, "items": items})

    async def submit(self, thread, text, images=()):
        require((self.commands or self.projected_commands or getattr(self, "workspace_client", None)) and not self.closed,
                "PERMISSION_DENIED", "电脑端授权已撤销。")
        require(not thread.running, "PROVIDER_BUSY", "请等待当前回合结束。")
        mode = thread.controls.options.get("permission")
        require(not self.projected or not mode or mode[1]["value"] == "ask",
                "PERMISSION_DENIED", "Unavailable permission mode")
        blocks = [{"type": "text", "text": text}] if text.strip() else []
        if images:
            require(self.capabilities.get("promptCapabilities", {}).get("image"),
                    "PROVIDER_UNSUPPORTED", "当前客户端或模型不支持图片。")
            blocks.extend({"type": "image", "mimeType": i["mime_type"], "data": i["data"]} for i in images)
        thread.running, thread.state, thread.detail = True, "running", ""
        try:
            reply = await self.rpc.begin("session/prompt", {"sessionId": thread.id, "prompt": blocks})
        except RuntimeFault:
            await thread.finish("unknown", "发送结果未知，请核对原会话。")
            raise
        user = list(messages("user", text or "[图片]", image_ids=[i["artifact_id"] for i in images]))
        thread.items.extend(user)
        thread.title = thread.title or text[:120]
        await self.record(thread, user)
        thread.prompts.add(asyncio.create_task(self.acp_result(thread, reply, len(thread.items))))
        await thread.changed()
        return {"state": thread.state}

    async def acp_result(self, thread, reply, offset):
        try:
            result = await reply
            reason = result.get("stopReason")
            state = {"end_turn": "idle", "cancelled": "interrupted"}.get(reason, "failed")
            detail = "请检查原客户端的模型、权限或调用限制。" if state == "failed" else ""
        except RuntimeFault as error:
            state, detail = "unknown", error.safe_message
        finally:
            thread.prompts.discard(asyncio.current_task())
        if thread.running:
            thread.flush()
            await self.record(thread, [item for item in thread.items[offset:] if item.get("role") == "assistant"])
            await thread.finish(state, detail)

    async def close(self):
        self.binding.unlink(missing_ok=True)
        try:
            await super().close()
        finally:
            self.runtime.cleanup()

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
        if active and (self.commands or self.projected_commands):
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
            if isinstance(cost, dict) and cost.get("amount") is not None:
                model = thread.controls.options.get("model")
                await self.emit({"kind": "provider.usage", "thread_id": thread.id,
                                 "record": [thread.id, "session"], "usage": {}, "billing": "unknown",
                                 "model": model[1].get("value") if model else None,
                                 "amount": cost["amount"], "currency": cost.get("currency")})
            await thread.changed()
        elif kind == "config_option_update":
            thread.controls.options = acp_options(update, self.commands)
            await self.controls_changed(thread)
        elif kind == "current_mode_update" and "permission" in thread.controls.options and thread.controls.options["permission"][0] == "mode":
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
