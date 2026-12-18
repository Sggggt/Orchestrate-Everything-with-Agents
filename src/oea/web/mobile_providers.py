"""Paired access to third-party CLI conversations in bound project directories."""

import asyncio
import hashlib
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from oea.contracts.configuration import Configuration
from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, one
from oea.web import mobile_provider_rpc
from oea.web.mobile_provider_sessions import Client


class Project(Configuration):
    project_id: str = Field(min_length=1)


class Scope(Project):
    provider: Literal["codex", "antigravity"]


class Threads(Scope):
    cursor: str | None = None


class Write(Scope):
    key: str = Field(pattern="^[0-9a-f]{32}$")


class New(Write):
    context_window: int | None = Field(None, gt=0, le=2**31 - 1)


class Selection(Scope):
    thread_id: str = Field(min_length=1)


class History(Selection):
    cursor: str | None = None


class Send(Selection, Write):
    text: str = Field(min_length=1, max_length=65536)


class Configure(Selection):
    option: Literal["model", "effort", "permission", "approval", "window"]
    value: str = Field(max_length=256)


class Approve(Selection):
    request_id: str
    allow: bool
    session: bool = False
    answers: dict[str, list[str]] = Field(default_factory=dict)


OPERATIONS = {"provider.list": Project, "provider.threads": Threads, "provider.new": New,
              "provider.history": History, "provider.send": Send, "provider.stop": Selection,
              "provider.controls": Selection, "provider.configure": Configure,
              "provider.approve": Approve}


def directory(folder):
    path = Path(folder) if folder else None
    return path if path and path.is_absolute() and path.is_dir() and path.resolve() == path else None


def available(folder):
    items = []
    for provider, name, help_text, missing in (
        ("codex", "Codex", "需电脑端已登录，支持本目录历史和新对话，无法接管独立窗口。", "请在电脑上安装并登录 Codex CLI。"),
        ("antigravity", "Antigravity", "仅支持已登录的 CLI 对话，不含 App 和 IDE。", "请在电脑上安装 Antigravity CLI 并运行 agy 登录。"),
    ):
        installed = bool(folder and mobile_provider_rpc.command(provider))
        detail = help_text if installed else missing
        if not folder:
            detail = "请先在电脑的项目设置中绑定可用的原件目录。"
        items.append({"id": provider, "name": name, "available": installed, "detail": detail})
    return {"items": items}


class Providers:
    """Keep CLI sessions and write receipts across phone reconnects, until unpaired."""

    def __init__(self, host, emit):
        self.host, self.emit = host, emit
        self.clients, self.watchers, self.writes = {}, {}, {}
        self.closed = False

    async def call(self, op, args):
        require(op in OPERATIONS, "INVALID_REQUEST", "不支持这项第三方操作。")
        try:
            spec = OPERATIONS[op].model_validate(args, strict=True)
        except ValidationError:
            raise RuntimeFault("INVALID_REQUEST", "第三方对话参数无效。") from None
        project = spec.project_id
        binding = await self.host.store.call(lambda db: one(db,
            "SELECT folder,created_at,(SELECT coalesce(max(position),0) FROM events) AS position "
            "FROM projects WHERE id=?", (project,)))
        require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
        require(binding, "NOT_FOUND", "项目不存在。")
        self.host.assert_project_available(project)
        folder = directory(binding["folder"])
        if op == "provider.list":
            return await asyncio.to_thread(available, folder)
        require(folder, "PROJECT_UNAVAILABLE", "请先在电脑上为项目绑定可用的原件目录。")
        scope = project, binding["created_at"], folder
        if scope not in self.watchers:
            self.watchers[scope] = asyncio.create_task(self.watch(scope, binding["position"]))
        key = scope, spec.provider
        if key not in self.clients:
            self.clients[key] = Client(project, spec.provider, folder, self.emit, redact=self.host.redact,
                                       commands=self.host.tools.providers["exec_command"].commands_enabled)
        client = self.clients[key]
        if op not in ("provider.new", "provider.send"):
            return await self.perform(client, op, spec)

        # A transport disconnect does not cancel an accepted write or authorize a retry.
        digest = hashlib.sha256(encode([op, spec, binding["folder"], binding["created_at"]]).encode()).digest()
        intent = project, spec.key
        if intent not in self.writes:
            task = asyncio.create_task(self.perform(client, op, spec))
            self.writes[intent] = digest, task
            task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        previous, task = self.writes[intent]
        require(previous == digest, "IDEMPOTENCY_CONFLICT", "同一请求标识已用于其他操作。")
        return await asyncio.shield(task)

    async def perform(self, client, op, spec):
        if op == "provider.send":
            require(spec.text.strip(), "INVALID_REQUEST", "请输入消息。")
        if op in ("provider.threads", "provider.new"):
            await client.connect()
            if op == "provider.threads":
                return await client.listing(spec.cursor)
            return await client.new(spec.context_window)
        thread = client.threads.get(spec.thread_id)
        require(thread, "NOT_FOUND", "请从当前项目的对话列表中选择对话。")
        async with thread.lock:
            require(not client.closed, "PERMISSION_DENIED", "连接已撤销。")
            if op == "provider.approve":
                return await client.approve(thread, spec.request_id, spec.allow, spec.session, spec.answers)
            if op == "provider.stop":
                return await client.stop(thread)
            await client.connect()
            if op in ("provider.controls", "provider.configure"):
                if not thread.loaded and not thread.running and not thread.inspected:
                    await client.load(thread, False)
                if op == "provider.configure":
                    return await client.configure(thread, spec.option, spec.value)
                return await client.controls(thread)
            if op == "provider.history":
                if spec.cursor is None:
                    await client.load(thread, False)
                return await thread.history(spec.cursor)
            await client.load(thread, True)
            return await client.send(thread, spec.text)

    async def watch(self, scope, after):
        project, _, folder = scope
        try:
            async for event in self.host.events_service.stream(project, after=after):
                if event["kind"] == "project.deleted":
                    break
                if event["kind"] == "project.updated":
                    current = await self.host.projects.get(project)
                    if directory(current["folder"]) != folder:
                        break
        except RuntimeFault as error:
            if error.code != "NOT_FOUND":
                raise
        finally:
            keys = [key for key in self.clients if key[0] == scope]
            await asyncio.gather(*(self.clients[key].close() for key in keys))
            for key in keys:
                self.clients.pop(key)
            self.watchers.pop(scope, None)

    async def close(self):
        self.closed = True
        watchers = list(self.watchers.values())
        for watcher in watchers:
            watcher.cancel()
        await asyncio.gather(*watchers, return_exceptions=True)
        await asyncio.gather(*(client.close() for client in self.clients.values()))
        await asyncio.gather(*(task for _, task in self.writes.values()), return_exceptions=True)
        self.clients.clear()
        self.writes.clear()
