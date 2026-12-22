"""One Claude Code stream-json session per isolated provider worker."""

import asyncio
import json
from uuid import uuid4

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.activity import activity
from oea.plugins.providers.cli import CLIProvider, Thread, identity, messages
from oea.plugins.providers.options import selection
from oea.plugins.providers.transport import Connection


class Stream(Connection):
    """Claude control envelopes and native events share one ordered pipe."""

    async def control(self, subtype, **options):
        key = identity()
        reply = self.pending[key] = asyncio.get_running_loop().create_future()
        try:
            await self.write({"type": "control_request", "request_id": key,
                              "request": {"subtype": subtype, **options}})
            return await asyncio.wait_for(reply, 25)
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
                        if result["subtype"] == "success":
                            future.set_result(result.get("response") or {})
                        else:
                            future.set_exception(RuntimeFault("PROVIDER_ERROR", "Claude Code 拒绝了该操作。"))
                elif packet["type"] == "control_request":
                    await self.write({"type": "control_response", "response": {
                        "request_id": packet["request_id"], "subtype": "error", "error": "Unsupported request"}})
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

    async def new(self, context_window=None, *, launch_mode=None):
        require(not self.threads, "PROVIDER_BUSY", "该进程已有对话。")
        tid = str(uuid4())
        self.thread = self.threads[tid] = Thread(self, tid)
        await self.start("--session-id")
        return self.thread.summary()

    async def resume(self, thread_id):
        require(not self.threads, "PROVIDER_BUSY", "该进程已有对话。")
        self.thread = self.threads[thread_id] = Thread(self, thread_id)
        # Viewing the saved transcript must not start a new CLI turn.
        return self.thread.summary()

    async def start(self, flag):
        self.authorized = self.commands
        if not self.authorized:
            self.permission = "dontAsk"
        args = [*self.executable, "-p", "--verbose", "--input-format", "stream-json",
                "--output-format", "stream-json", "--include-partial-messages",
                flag, self.thread.id, "--permission-mode", self.permission]
        if not self.commands:
            args.extend(["--restricted", "--strict-mcp-config", "--tools", "Read,Glob,Grep"])
        self.rpc = Stream(self.receive, self.disconnected, None)
        await self.rpc.open(self.directory, args)
        hello = await self.rpc.control("initialize")
        self.catalog = {m["value"]: m["displayName"] for m in hello.get("models", [])}
        self.model = "default"
        self.thread.loaded = True

    async def disconnected(self):
        if not self.closed:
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
        require(thread.loaded and not thread.running, "PROVIDER_BUSY", "请等待 Claude Code 回合结束。")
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

    async def submit(self, thread, text, images=()):
        await self.prepare(thread.id)
        blocks = [{"type": "image", "source": {"type": "base64", "media_type": i["mime_type"],
                                               "data": i["data"]}} for i in images]
        if text.strip():
            blocks.append({"type": "text", "text": text})
        thread.running, thread.state, thread.detail = True, "running", ""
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
        if self.rpc:
            await self.rpc.close()

    async def receive(self, packet):
        thread = self.thread
        kind = packet["type"]
        if kind not in {"assistant", "result", "stream_event"} and not (kind == "system" and packet.get("subtype") == "init"):
            return
        require(packet.get("session_id") == thread.id, "LOGIN_CHANGED", "Claude Code 会话身份已更换。")
        if not thread.running:
            return
        if kind == "stream_event":
            delta = packet["event"].get("delta", {})
            if delta.get("type") == "text_delta":
                await thread.changed(delta["text"])
        elif kind == "assistant":
            # Replace partial deltas with the final, public text once per message.
            thread.live.clear()
            for part in packet["message"]["content"]:
                if part["type"] == "text":
                    await self.record(messages("assistant", part["text"]))
                elif part["type"] == "tool_use":
                    await thread.progress(activity(part["id"], "tool", part["name"], state="requested"))
            await thread.changed()
        elif kind == "result":
            if packet.get("is_error") or packet.get("subtype") != "success":
                await thread.finish("interrupted" if thread.stopping else "failed",
                                    "请检查 Claude Code 登录、模型与权限。")
            else:
                await thread.finish("idle")
