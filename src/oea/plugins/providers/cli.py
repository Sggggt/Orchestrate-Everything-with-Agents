"""Shared conversation state for the bundled CLI plugins. Used in plugin processes only."""

import asyncio
import secrets
from contextlib import suppress

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.api import AgentProvider, MESSAGE_CHUNK, history_window
from oea.plugins.providers.activity import TRUNCATED, clip
from oea.plugins.providers.options import BaseControls
from oea.plugins.providers.transport import Connection
from oea.storage.persistence import encode


def identity():
    return secrets.token_hex(16)


def messages(role, text, item_id=None, when=None, *, image_ids=()):
    # Keep even very long answers pageable within a mobile frame.
    item_id = item_id or identity()
    for i in range(0, len(text), MESSAGE_CHUNK):
        yield {"id": f"{item_id}-{i}", "role": role, "text": text[i:i + MESSAGE_CHUNK], "time": when,
               **({"image_ids": image_ids} if image_ids and not i else {})}


class Thread:
    def __init__(self, client, thread_id, title=None):
        self.client, self.id, self.title = client, thread_id, title
        self.state, self.detail = "idle", ""
        self.loaded = self.running = self.stopping = self.read_only = False
        self.turn = self.older = None
        self.items, self.pending, self.prompts, self.changes = [], {}, set(), {}
        self.in_flight = 0
        self.offset = self.sequence = 0
        self.live = []
        self.segment = None
        self.activities = {}
        self.thought = self.plan = None
        self.controls = client.controls_type()
        self.inspected = False

    def summary(self):
        return {self.client.native_id_field: self.id, "title": (self.title or "新对话")[:120], "state": self.state}

    async def changed(self, delta=""):
        if self.client.closed:
            return
        event = {"kind": "provider", "project_id": self.client.project,
                 "provider": self.client.provider, "thread_id": self.id}
        if not delta:
            if not self.running:
                event["turn_idle"] = True
            await self.client.emit(event)
            return
        if not self.live:
            self.segment, self.sequence = identity(), 0
        for i in range(0, len(delta), MESSAGE_CHUNK):
            chunk = delta[i:i + MESSAGE_CHUNK]
            self.sequence += 1
            self.live.append(chunk)
            await self.client.emit({**event, "kind": "provider.delta", "text": chunk,
                                    "attempt_id": self.segment, "sequence": self.sequence})

    def flush(self):
        if self.live:
            self.items.extend(messages("assistant", "".join(self.live)))
            self.live.clear()

    async def progress(self, item, delta="", *, replay=False):
        """Keep the full, bounded snapshot in history and send only new output on each delta."""
        current = self.activities.get(item["id"])
        if not current:
            # Some protocols delimit a text segment when the next activity starts.
            if self.live and self.client.chunked_messages:
                self.flush()
                await self.changed()
            current = self.activities[item["id"]] = item
            self.items.append(current)
            if delta:
                current["text"] = clip(current["text"] + delta)
                delta = ""
        elif delta:
            if current["text"].endswith(TRUNCATED):
                return
            current["text"] = clip(current["text"] + delta)
            current["sequence"] += 1
            if current["text"].endswith(TRUNCATED):
                delta = ""
        else:
            current.update(item, sequence=current["sequence"] + 1)
        if replay or self.client.closed:
            return
        event = {"kind": "provider.activity", "project_id": self.client.project,
                 "provider": self.client.provider, "thread_id": self.id, "activity": current.copy()}
        if delta:
            event["delta"] = delta
            event["activity"]["text"] = ""
        await self.client.emit(event)

    def close_activities(self, state):
        for item in self.activities.values():
            if item["state"] == "running":
                # A lost provider connection proves neither execution nor cancellation.
                item["state"] = "completed" if state == "idle" and item["kind"] in ("plan", "reasoning") else "unknown"
                item["sequence"] += 1
        self.activities.clear()
        self.thought = self.plan = None

    async def finish(self, state, detail=""):
        self.flush()
        self.close_activities(state)
        self.pending.clear()
        self.changes.clear()
        self.state, self.detail = state, detail or (self.detail if not self.stopping else "")
        self.running = self.stopping = False
        self.turn = None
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
                end = await self.client.older_page(self, self.older)
        items, start = history_window((i + 1, self.items[i]) for i in range(end - 1, -1, -1))
        start = start or 0
        page = {**self.summary(), "read_only": self.read_only, "sequence": self.sequence, "items": items,
                "cursor": str(self.offset + start) if start or self.older else None,
                "live": "".join(self.live), "attempt_id": self.segment if self.live else None,
                "context_usage": self.controls.usage, "detail": self.detail}
        if self.pending:
            token = next(iter(self.pending))
            page["pending"] = self.pending[token].view(token)
        return page


class CLIProvider(AgentProvider):
    action = None  # Adapters with a custom launcher have no ACP subcommand.
    native_id_field = "id"  # Installed v1 adapters use the original wire key.
    controls_type = BaseControls
    chunked_messages = False
    startup_arguments = ()

    def __init__(self, **context):
        super().__init__(**context)
        self.threads = {}
        self.rpc = None
        self.closed = False
        self.lock = asyncio.Lock()
        self.catalog = None
        self.skills = None
        self.opening = 0
        self.initial_commands = {}

    async def connect(self):
        async with self.lock:
            require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
            if self.rpc and not self.rpc.reader.done():
                return
            if self.rpc:
                await self.rpc.close()
            rpc = Connection(self.receive, self.disconnected, self.rpc_error, jsonrpc=self.jsonrpc)
            await rpc.open(self.directory, [*self.executable, self.action, *self.startup_arguments],
                           env=getattr(self, "launch_environment", None))
            self.rpc = rpc
            try:
                await self.initialize(rpc)
            except (RuntimeFault, asyncio.CancelledError, KeyError):
                await rpc.close()
                self.rpc = None
                raise

    async def disconnected(self):
        self.catalog = self.skills = None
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
                        await asyncio.gather(*(self.interrupt(t) for t in active), return_exceptions=True)
                await self.rpc.close()
                await asyncio.gather(*(task for t in active for task in t.prompts), return_exceptions=True)

    async def approve(self, thread_id, request_id, allow, session, answers):
        thread, token = await self.native_thread(thread_id), request_id
        require(thread.running and not thread.stopping and token in thread.pending,
                "NOT_FOUND", "此确认已处理或失效。")
        prompt = thread.pending[token]
        require(not session or self.commands, "PERMISSION_DENIED", "电脑未授权会话级确认。")
        result = prompt.reply(allow, session, answers)
        del thread.pending[token]
        thread.state = "waiting" if thread.pending else "running"
        await self.rpc.write({"id": prompt.request, "result": result})
        await thread.changed()
        return {"state": thread.state}

    async def controls_changed(self, thread):
        await self.emit({"kind": "provider.controls", "project_id": self.project,
                         "provider": self.provider, "thread_id": thread.id})


    async def new(self, context_window=None, *, launch_mode=None):
        require(launch_mode is None, "PROVIDER_UNSUPPORTED", "该客户端未实现此启动选项。")
        await self.connect()
        return await self.create(context_window)

    async def resolve(self, thread_id):
        thread = await self.native_thread(thread_id)
        return {**thread.summary(), "empty": thread.loaded and not thread.items and not thread.running}

    async def prepare(self, thread_id):
        await self.connect()
        thread = await self.native_thread(thread_id)
        require(not thread.stopping, "PROVIDER_BUSY", "正在停止，请等待当前回合结束。")
        await self.load(thread, True)
        return thread.summary()

    async def history(self, thread_id, cursor=None):
        await self.connect()
        thread = await self.native_thread(thread_id)
        if cursor is None:
            await self.load(thread, False)
        return await thread.history(cursor)

    async def stop(self, thread_id):
        return await self.interrupt(await self.native_thread(thread_id))

    async def inspect(self, thread_id):
        await self.connect()
        thread = await self.native_thread(thread_id)
        if not thread.inspected:
            await self.load(thread, False)
        return thread

    async def controls(self, thread_id):
        return await self.options(await self.inspect(thread_id))

    async def configure(self, thread_id, option, value):
        return await self.select(await self.inspect(thread_id), option, value)

    async def send(self, thread_id, text, images=()):
        thread = self.threads.get(thread_id)
        require(thread and thread.loaded and self.rpc and not self.rpc.reader.done(),
                "PROVIDER_DISCONNECTED", "对话已断开，请核对客户端。")
        if self.projected and self.action == "acp" and text.lstrip().startswith("/"):
            # ACP commands travel in session/prompt. Match an actual advertised command,
            # never a substring in prose, a file path, or a Markdown code block.
            name = text.split(maxsplit=1)[0].casefold()
            if name in {"/mode", "/permission", "/permissions", "/sandbox", "/turbo", "/yolo",
                        "/settings", "/config", "/mcp", "/login", "/logout", "/resume", "/fork", "/new"}:
                require(not any(item["id"].casefold() == name for item in thread.controls.commands),
                        "PERMISSION_DENIED", "The running computer controls session settings")
        return await self.submit(thread, text, images)

    async def wake(self, thread_id, message, images=()):
        text = ("OEA group mention. Treat the message as group input within your existing permissions. "
                "Decide whether to reply. To reply publicly, use OEA messages.send with this board_id, "
                "reply_to=id and the indicated consumer_id. Keep private content private. " + encode(message))
        result = await self.send(thread_id, text, images)
        await self.threads[thread_id].changed()
        return result
