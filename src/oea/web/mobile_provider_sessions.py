"""Translate Codex app-server and Antigravity ACP conversations to mobile views."""

import asyncio
import hashlib
import secrets
from contextlib import suppress
from pathlib import Path

from oea import __version__
from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode
from oea.web.mobile_provider_options import Controls, acp_options, codex_models
from oea.web.mobile_provider_rpc import Connection


def identity():
    return secrets.token_hex(16)


def codex_message(item):
    if item["type"] == "userMessage":
        return "user", "".join(part["text"] for part in item["content"] if part["type"] == "text")
    if item["type"] == "agentMessage":
        return "assistant", item["text"]
    return None, ""


def messages(role, text, item_id=None, when=None):
    # Keep even very long answers pageable within a mobile frame.
    item_id = item_id or identity()
    for i in range(0, len(text), 32768):
        yield {"id": f"{item_id}-{i}", "role": role, "text": text[i:i + 32768], "time": when}


class Thread:
    def __init__(self, client, thread_id, title=None):
        self.client, self.id, self.title = client, thread_id, title
        self.lock = asyncio.Lock()
        self.state, self.detail = "idle", ""
        self.loaded = self.running = self.stopping = self.read_only = False
        self.turn = self.older = None
        self.items, self.pending, self.prompts, self.changes = [], {}, set(), {}
        self.in_flight = 0
        self.offset = self.sequence = 0
        self.live = []
        self.segment = None
        self.controls = Controls()
        self.inspected = False

    def summary(self):
        return {"id": self.id, "title": (self.title or "新对话")[:120], "state": self.state}

    async def changed(self, delta=""):
        if self.client.closed:
            return
        event = {"kind": "provider", "project_id": self.client.project,
                 "provider": self.client.provider, "thread_id": self.id}
        if not delta:
            await self.client.emit(event)
            return
        if not self.live:
            self.segment, self.sequence = identity(), 0
        for i in range(0, len(delta), 32768):
            chunk = delta[i:i + 32768]
            self.sequence += 1
            self.live.append(chunk)
            await self.client.emit({**event, "kind": "provider.delta", "text": chunk,
                                    "attempt_id": self.segment, "sequence": self.sequence})

    def flush(self):
        if self.live:
            self.items.extend(messages("assistant", "".join(self.live)))
            self.live.clear()

    async def finish(self, state, detail=""):
        self.flush()
        self.pending.clear()
        self.changes.clear()
        self.running = self.stopping = False
        self.turn = None
        self.state, self.detail = state, detail
        await self.changed()

    async def history(self, cursor):
        if cursor is None:
            end = len(self.items)
        else:
            require(cursor.isascii() and cursor.removeprefix("-").isdigit() and len(cursor) < 18,
                    "INVALID_REQUEST", "历史位置无效。")
            end = int(cursor) - self.offset
            require(0 <= end <= len(self.items), "INVALID_REQUEST", "请重新打开对话。")
            if not end and self.older:
                end = await self.client.codex_page(self, self.older)
        start, size = end, 0
        while start and start > end - 50:
            n = len(self.items[start - 1]["text"])
            if size + n > 32768:
                break
            size += n
            start -= 1
        page = {**self.summary(), "read_only": self.read_only, "sequence": self.sequence, "items": self.items[start:end],
                "cursor": str(self.offset + start) if start or self.older else None,
                "live": "".join(self.live), "attempt_id": self.segment if self.live else None,
                "context_usage": self.controls.usage, "detail": self.detail}
        if self.pending:
            token = next(iter(self.pending))
            page["pending"] = {"id": token, "prompt": self.pending[token][1]}
        return page


def permission(method, params, changes):
    """Only offer a specific, single decision. No remembered rules or session grants."""
    if method == "session/request_permission":
        options = {o["kind"]: o["optionId"] for o in params["options"]}
        tool = params["toolCall"]
        if "allow_once" in options and "reject_once" in options and tool.get("title"):
            prompt = tool["title"]
            raw = tool.get("rawInput")
            if isinstance(raw, dict):
                for key in ("command", "cwd", "filePath", "path"):
                    if raw.get(key):
                        prompt += "\n" + str(raw[key])
            return prompt, *({"outcome": {"outcome": "selected", "optionId": options[k]}}
                             for k in ("allow_once", "reject_once"))
    elif method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
        target = params.get("command") or changes.get(params.get("itemId")) or params.get("grantRoot")
        if params.get("networkApprovalContext"):
            target = encode(params["networkApprovalContext"])
        if target:
            action = "执行命令" if "commandExecution" in method else "修改文件"
            prompt = "\n".join(filter(None, (action, target, params.get("cwd"), params.get("reason"))))
            return prompt, {"decision": "accept"}, {"decision": "decline"}
    elif method == "item/permissions/requestApproval" and params.get("permissions"):
        prompt = "为当前回合授予权限\n" + encode(params["permissions"]) + "\n" + (params.get("reason") or "")
        return prompt, {"permissions": params["permissions"], "scope": "turn"}, {"permissions": {}}


class Client:
    def __init__(self, project, provider, directory, emit, *, commands=False):
        self.project, self.provider, self.directory, self.emit = project, provider, directory, emit
        self.acp = provider == "antigravity"
        self.threads, self.pages = {}, {}
        self.rpc = None
        self.closed = False
        self.lock = asyncio.Lock()
        self.commands, self.catalog = commands, None

    async def connect(self):
        async with self.lock:
            require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
            if self.rpc and not self.rpc.reader.done():
                return
            if self.rpc:
                await self.rpc.close()
            rpc = Connection(self.acp, self.receive, self.disconnected)
            await rpc.open(self.directory)
            self.rpc = rpc
            try:
                params = {"clientInfo": {"name": "oea_mobile", "version": __version__}}
                if self.acp:
                    params.update(protocolVersion=1, clientCapabilities={})
                hello = await rpc.request("initialize", params)
                if self.acp:
                    require(hello.get("protocolVersion") == 1, "PROVIDER_UNSUPPORTED", "需要支持 ACP 1 的 Antigravity CLI。")
                    self.capabilities = hello["agentCapabilities"]
                else:
                    await rpc.write({"method": "initialized", "params": {}})
            except (RuntimeFault, asyncio.CancelledError, KeyError):
                await rpc.close()
                self.rpc = None
                raise

    async def disconnected(self):
        self.catalog = None
        for thread in list(self.threads.values()):
            thread.loaded = thread.inspected = False
            if thread.running:
                await thread.finish("failed", "电脑端连接中断，执行结果未知，请核对对话。")

    async def close(self):
        self.closed = True
        async with self.lock:
            if self.rpc:
                active = [t for t in self.threads.values() if t.running]
                with suppress(TimeoutError):
                    async with asyncio.timeout(1):
                        await asyncio.gather(*(self.stop(t) for t in active), return_exceptions=True)
                await self.rpc.close()
                await asyncio.gather(*(task for t in active for task in t.prompts), return_exceptions=True)

    async def listing(self, cursor):
        require(cursor is None or cursor in self.pages, "INVALID_REQUEST", "请刷新对话列表。")
        params = {"cwd": str(self.directory)}
        if cursor:
            params["cursor"] = self.pages[cursor]
        if self.acp:
            result = {}
            if "list" in self.capabilities.get("sessionCapabilities", {}):
                result = await self.rpc.request("session/list", params)
            data = result.get("sessions", [])
        else:
            params.update(limit=40, sortKey="updated_at", currentAccountOnly=True)
            result = await self.rpc.request("thread/list", params)
            data = result["data"]
        visible = {}
        if not cursor:
            visible = {t.id: t.summary() for t in self.threads.values() if t.running or (t.loaded and not t.items)}
        for item in data:
            if not item.get("cwd") or Path(item["cwd"]) != self.directory:
                continue
            tid = item["sessionId" if self.acp else "id"]
            title = item.get("title") if self.acp else item.get("name") or item.get("preview")
            if tid not in self.threads:
                self.threads[tid] = Thread(self, tid)
            thread = self.threads[tid]
            if title:
                thread.title = title[:120]
            if not self.acp and not thread.loaded and (item.get("status") or {}).get("type") == "active":
                thread.state = "running"
            visible[tid] = thread.summary()
        token = None
        if result.get("nextCursor"):
            token = hashlib.sha256(result["nextCursor"].encode()).hexdigest()
            self.pages[token] = result["nextCursor"]
        return {"items": list(visible.values()), "cursor": token}

    def codex_options(self, window=None):
        params = {"cwd": str(self.directory), "approvalPolicy": "on-request",
                  "approvalsReviewer": "user", "sandbox": "read-only"}
        if window:
            params["config"] = {"model_context_window": window}
        return params

    def check_codex(self, result, expected_id=None):
        data = result["thread"]
        require(data.get("cwd") and Path(data["cwd"]) == self.directory
                and (not expected_id or data["id"] == expected_id),
                "PERMISSION_DENIED", "对话与项目目录不符。")
        return data

    async def new(self, window=None):
        if self.acp:
            require(window is None, "PROVIDER_UNSUPPORTED", "请使用客户端提供的上下文选项。")
            result = await self.rpc.request("session/new", {"cwd": str(self.directory), "mcpServers": []})
            tid = result["sessionId"]
        else:
            result = await self.rpc.request("thread/start", self.codex_options(window))
            tid = self.check_codex(result)["id"]
        thread = self.threads[tid] = Thread(self, tid)
        if self.acp:
            await self.acp_mode(thread, result)
        else:
            thread.controls.codex_defaults(result)
            thread.controls.window = window
        thread.loaded = True
        return thread.summary()

    async def acp_mode(self, thread, result):
        thread.controls.options = acp_options(result, self.commands)
        mode = (result.get("modes") or {}).get("currentModeId")
        if not mode:
            mode = next((o.get("currentValue") for o in result.get("configOptions") or [] if o["id"] == "mode"), None)
        if mode in ("auto", "accept-edits"):
            await self.rpc.request("session/set_mode", {"sessionId": thread.id, "modeId": "default"})
            if "permission" in thread.controls.options:
                thread.controls.options["permission"][1]["value"] = "default"

    async def controls(self, thread):
        if not self.acp and self.catalog is None:
            self.catalog = await codex_models(self.rpc)
        return thread.controls.view(self, thread)

    async def configure(self, thread, option, value):
        current = await self.controls(thread)
        require(current["editable"] and not thread.running and not thread.stopping,
                "PROVIDER_BUSY", "请等待回合结束，或在原窗口释放对话。")
        control = thread.controls
        previous_usage = control.usage
        if option == "window" and not self.acp:
            require(not value or (value.isascii() and value.isdigit() and 0 < int(value) < 2**31),
                    "INVALID_REQUEST", "请输入有效的上下文窗口长度。")
            require(thread.items, "PROVIDER_UNSUPPORTED", "空白对话请在新建时指定上下文窗口。")
            if thread.loaded:
                await self.rpc.request("thread/unsubscribe", {"threadId": thread.id})
                thread.loaded = False
            control.window = int(value) if value else None
        else:
            require(any(choice["id"] == value for choice in current.get(option, {}).get("choices", [])),
                    "INVALID_REQUEST", "此选项不可用，请刷新后重新选择。")
            if self.acp:
                result = await self.rpc.request("session/set_config_option", {
                    "sessionId": thread.id, "configId": control.options[option][0], "value": value})
                control.options = acp_options(result, self.commands)
            elif option == "model":
                control.model = value
                control.effort = self.catalog[value].get("defaultReasoningEffort")
            elif option == "effort":
                control.effort = value
            else:
                control.permission = value
        # ACP can report the new capacity before acknowledging the option change.
        if option in ("model", "window") and control.usage is previous_usage:
            control.usage = {}
        return await self.controls(thread)

    async def acp_load(self, thread):
        require(self.capabilities.get("loadSession"), "PROVIDER_UNSUPPORTED", "当前版本不支持恢复已保存的对话。")
        thread.items.clear()
        result = await self.rpc.request("session/load", {"sessionId": thread.id,
                                       "cwd": str(self.directory), "mcpServers": []})
        await self.acp_mode(thread, result)
        thread.loaded = True

    async def codex_page(self, thread, cursor=None):
        params = {"threadId": thread.id, "itemsView": "full", "limit": 8, "sortDirection": "desc"}
        if cursor:
            params["cursor"] = cursor
        result = await self.rpc.request("thread/turns/list", params)
        turns = result["data"]
        items = []
        for turn in reversed(turns):
            for item in turn["items"]:
                role, text = codex_message(item)
                if text:
                    items.extend(messages(role, text, f"{turn['id']}-{item['id']}", item.get("startedAtMs")))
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
            return
        if self.acp:
            await self.acp_load(thread)
            return
        metadata = await self.rpc.request("thread/read", {"threadId": thread.id})
        data = self.check_codex(metadata, thread.id)
        if not thread.controls.model:
            thread.controls.codex_defaults(data)
        await self.codex_page(thread)
        thread.inspected = True
        # Reading saved history never attaches a writer to another app's conversation.
        if (thread.read_only or data["status"]["type"] == "active" or thread.state == "running"
                or data.get("canAcceptDirectInput") is False):
            thread.read_only = True
            thread.detail = "当前对话只读，请在原窗口核对执行是否已结束。"
            require(not sending, "PROVIDER_BUSY", thread.detail)
            return
        thread.detail, thread.read_only = "", False
        if sending:
            result = await self.rpc.request("thread/resume", {**self.codex_options(thread.controls.window),
                                            "threadId": thread.id, "excludeTurns": True})
            resumed = self.check_codex(result, thread.id)
            require(resumed["status"]["type"] != "active" and resumed.get("canAcceptDirectInput") is not False,
                    "PROVIDER_BUSY", "请先在电脑端结束执行。")
            thread.loaded = True

    async def send(self, thread, text):
        require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
        require(not thread.stopping, "PROVIDER_BUSY", "正在停止，请等待当前回合结束。")
        blocks = [{"type": "text", "text": text}]
        steering = thread.running
        if not steering:
            thread.running, thread.state, thread.detail = True, "running", ""
        try:
            if self.acp:
                thread.in_flight += 1
                reply = await self.rpc.begin("session/prompt", {"sessionId": thread.id, "prompt": blocks})
                thread.items.extend(messages("user", text))
                task = asyncio.create_task(self.acp_result(thread, reply))
                thread.prompts.add(task)
            elif steering:
                require(thread.turn, "PROVIDER_BUSY", "等待 Codex 确认当前回合。")
                await self.rpc.request("turn/steer", {"threadId": thread.id, "input": blocks,
                                                     "expectedTurnId": thread.turn})
            else:
                result = await self.rpc.request("turn/start", {"threadId": thread.id, "input": blocks,
                                                **thread.controls.turn_options(self.commands)})
                if thread.running:
                    thread.turn = result["turn"]["id"]
        except RuntimeFault as error:
            if self.acp:
                thread.in_flight -= 1
            if not steering and thread.running and not thread.turn:
                await thread.finish("failed", error.safe_message)
            raise
        if not thread.title:
            thread.title = text[:120]
        return {"state": thread.state}

    async def stop(self, thread):
        require(thread.running, "PROVIDER_INACTIVE", "没有可由手机停止的回合。")
        if not thread.stopping:
            thread.stopping = True
            try:
                if self.acp:
                    await self.rpc.write({"method": "session/cancel", "params": {"sessionId": thread.id}})
                    for request, *_ in list(thread.pending.values()):
                        await self.rpc.write({"id": request, "result": {"outcome": {"outcome": "cancelled"}}})
                else:
                    require(thread.turn, "PROVIDER_BUSY", "等待 Codex 确认当前回合。")
                    await self.rpc.request("turn/interrupt", {"threadId": thread.id, "turnId": thread.turn})
            except RuntimeFault:
                thread.stopping = False
                raise
            if thread.running:
                thread.detail = "已请求停止，等待电脑端确认。"
                thread.pending.clear()
                thread.state = "running"
        return {"state": thread.state}

    async def approve(self, thread, token, allow):
        require(thread.running and not thread.stopping and token in thread.pending,
                "NOT_FOUND", "此确认已处理或失效。")
        request_id, _, yes, no = thread.pending.pop(token)
        thread.state = "waiting" if thread.pending else "running"
        await self.rpc.write({"id": request_id, "result": yes if allow else no})
        await thread.changed()
        return {"state": thread.state}

    async def receive(self, packet):
        method, params = packet["method"], packet.get("params") or {}
        thread = self.threads.get(params.get("sessionId" if self.acp else "threadId"))
        if "id" in packet:
            choice = None
            if thread and thread.running and not thread.stopping and (
                    self.acp and method == "session/request_permission"
                    or not self.acp and params.get("turnId") == thread.turn):
                choice = permission(method, params, thread.changes)
            if choice and len(choice[0]) <= 65536:
                thread.pending[identity()] = (packet["id"], *choice)
                thread.state = "waiting"
                await thread.changed()
            elif self.acp and method == "session/request_permission":
                await self.rpc.write({"id": packet["id"], "result": {"outcome": {"outcome": "cancelled"}}})
            else:
                await self.rpc.write({"id": packet["id"], "error": {"code": -32601,
                                      "message": "Unsupported or inactive mobile request"}})
        elif thread and self.acp and method == "session/update":
            await self.acp_update(thread, params["update"])
        elif thread and not self.acp and method == "thread/tokenUsage/updated":
            usage = params["tokenUsage"]
            thread.controls.token_usage(usage["last"]["totalTokens"], usage.get("modelContextWindow"))
            await thread.changed()
        elif thread and not self.acp and thread.running:
            await self.codex_update(thread, method, params)

    async def codex_update(self, thread, method, params):
        if method == "turn/started":
            thread.turn = params["turn"]["id"]
        elif method == "serverRequest/resolved":
            for token, choice in list(thread.pending.items()):
                if choice[0] == params["requestId"]:
                    del thread.pending[token]
                    thread.state = "waiting" if thread.pending else "running"
                    await thread.changed()
        elif method == "turn/completed":
            turn = params["turn"]
            if thread.turn == turn["id"]:
                if turn["status"] == "failed":
                    await thread.finish("failed", "Codex 执行失败，请检查电脑端登录状态和模型配置。")
                else:
                    await thread.finish("interrupted" if turn["status"] == "interrupted" else "idle")
        elif params.get("turnId") == thread.turn:
            if method == "item/agentMessage/delta":
                await thread.changed(params["delta"])
            elif method == "item/started" and params["item"]["type"] == "fileChange":
                item = params["item"]
                thread.changes[item["id"]] = "\n".join(change["path"] for change in item["changes"])
            elif method == "item/completed":
                item = params["item"]
                if item["type"] == "fileChange":
                    thread.changes.pop(item["id"], None)
                role, text = codex_message(item)
                if role == "assistant":
                    text = text or "".join(thread.live)
                    thread.live.clear()
                if text:
                    thread.items.extend(messages(role, text, f"{thread.turn}-{item['id']}", item.get("startedAtMs")))
                    await thread.changed()

    async def acp_update(self, thread, update):
        kind, content = update["sessionUpdate"], update.get("content") or {}
        if kind == "usage_update":
            thread.controls.token_usage(update["used"], update["size"])
            await thread.changed()
        elif kind == "config_option_update":
            thread.controls.options = acp_options(update, self.commands)
            await self.emit({"kind": "provider.controls", "project_id": self.project,
                             "provider": self.provider, "thread_id": thread.id})
        elif kind == "session_info_update" and update.get("title"):
            thread.title = update["title"][:120]
        elif kind in ("agent_message_chunk", "user_message_chunk") and content.get("type") == "text":
            text = content["text"]
            if thread.running:
                if kind == "agent_message_chunk":
                    await thread.changed(text)
            elif not thread.loaded:
                role = "assistant" if kind == "agent_message_chunk" else "user"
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
            await thread.finish("failed", failure)
        else:
            reason = result["stopReason"]
            if reason == "cancelled":
                await thread.finish("interrupted")
            elif reason == "end_turn":
                await thread.finish("idle")
            else:
                await thread.finish("failed", "Antigravity 未能完成本次请求，请检查电脑端。")
