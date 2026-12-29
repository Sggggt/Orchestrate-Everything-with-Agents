"""Codex App Server conversation plugin."""

import asyncio
from contextlib import suppress
from pathlib import Path

from oea import __version__
from oea.budgets.metering import account_key, billing_type
from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.cli import CLIProvider, Thread, identity, messages
from .adapter.prompts import permission
from oea.storage.persistence import encode
from oea.security.secrets import redact_fields
from oea.plugins.providers.activity import activity, joined, plan_text
from .adapter.activity import CODEX_DELTAS, codex_activity, patch_files
from .adapter.children import ChildViews
from .adapter.options import Controls, codex_models, codex_skills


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
        self.billing, self.account = "unknown", ""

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
        server = await rpc.request("initialize", params)
        await rpc.write({"method": "initialized", "params": {}})
        self.billing, self.account = "unknown", ""
        if server.get("userAgent"):
            # Account reads are optional on older app servers and never start a model turn.
            with suppress(RuntimeFault, TimeoutError):
                async with asyncio.timeout(2):
                    account = (await rpc.request("account/read", {"refreshToken": False})).get("account") or {}
                self.billing = billing_type(account.get("type"))
                if self.billing == "subscription":
                    self.account = account_key("codex", account)
                    async with asyncio.timeout(2):
                        await self.report_limits(await rpc.request("account/rateLimits/read", {}))

    async def report_limits(self, params):
        limits = params.get("rateLimits") or {}
        if limits:
            await self.emit({"kind": "provider.usage", "limits": limits, "account": self.account})

    async def native_thread(self, tid):
        """Validate an exact login before exposing a thread from a different CLI process."""
        if tid in self.threads:
            return self.threads[tid]
        await self.connect()
        self.check_codex(await self.rpc.request("thread/read", {"threadId": tid}), tid)
        return self.threads.setdefault(tid, Thread(self, tid))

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

    async def create(self, window=None):
        result = await self.rpc.request("thread/start", self.codex_options(window))
        tid = self.check_codex(result)["id"]
        thread = self.threads[tid] = Thread(self, tid)
        thread.controls.codex_defaults(result)
        thread.controls.window = window
        thread.loaded = True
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
        data = self.check_codex(metadata, thread.id)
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
            result = await self.rpc.request("thread/resume", {**self.codex_options(thread.controls.window),
                                            "threadId": thread.id, "excludeTurns": True}, writer_id=thread.id)
            resumed = self.check_codex(result, thread.id)
            require(resumed["status"]["type"] != "active" and resumed.get("canAcceptDirectInput") is not False,
                    "PROVIDER_EXTERNAL_CONTROL", "此对话由原窗口控制。")
            thread.loaded = True

    async def submit(self, thread, text, images=()):
        require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
        require(not thread.stopping, "PROVIDER_BUSY", "正在停止，请等待当前回合结束。")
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
        try:
            if steering:
                require(thread.turn, "PROVIDER_BUSY", "等待 Codex 确认当前回合。")
                await self.rpc.request("turn/steer", {"threadId": thread.id, "input": blocks,
                                                     "expectedTurnId": thread.turn})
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
                await self.rpc.request("turn/interrupt", {"threadId": thread.id, "turnId": thread.turn})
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
        if active:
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

    async def receive(self, packet):
        method, params = packet["method"], packet.get("params") or {}
        thread = self.threads.get(params.get("threadId"))
        if "id" in packet:
            await self.requested(thread, packet["id"], method, params)
        elif method == "account/updated":
            account = params.get("account") or params
            self.billing = billing_type(params.get("authMode") or account.get("type"))
            self.account = account_key("codex", account) if self.billing == "subscription" else ""
            await self.emit({"kind": "provider.usage", "account": self.account})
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
            total = usage.get("total", {}).get("totalTokens")
            if total is not None:
                await self.emit({"kind": "provider.usage", "thread_id": thread.id, "record": [thread.id, total],
                                 "usage": usage["last"], "model": thread.controls.model, "billing": self.billing,
                                 "account": self.account})
            await thread.changed()
        elif thread and thread.running:
            await self.codex_update(thread, method, params)
        elif not thread:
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
                if turn["status"] == "failed":
                    await thread.finish("failed", "Codex 执行失败，请检查电脑端登录状态和模型配置。")
                else:
                    await thread.finish("interrupted" if turn["status"] == "interrupted" else "idle")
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
