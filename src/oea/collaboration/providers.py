"""Group routing, current-login checks and paired access to conversation plugins."""

import asyncio
import base64
import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from oea.collaboration import chat_threads
from oea.contracts.configuration import Configuration
from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, new_id, one
from oea.plugins.providers import catalog
from oea.plugins.providers.client import Client, Registration


class Project(Configuration):
    project_id: str = Field(min_length=1)


class Scope(Project):
    session_id: str = Field(min_length=1)
    provider: str = Field(min_length=1, max_length=54)


class Write(Scope):
    key: str = Field(pattern="^[0-9a-f]{32}$")


class New(Write):
    launch_mode: str | None = Field(None, min_length=1, max_length=48)
    thread_id: str | None = Field(None, min_length=1)
    context_window: int | None = Field(None, gt=0, le=2**31 - 1)


class Selection(Scope):
    thread_id: str = Field(min_length=1)


class History(Selection):
    cursor: str | None = None


class Send(Selection, Write):
    text: str = Field(max_length=65536)
    image_ids: list[str] = Field(default_factory=list, max_length=4)


class Configure(Selection):
    option: Literal["model", "effort", "permission", "approval", "window"]
    value: str = Field(max_length=256)


class Approve(Selection):
    request_id: str
    allow: bool
    session: bool = False
    answers: dict[str, list[str]] = Field(default_factory=dict)


OPERATIONS = {"provider.list": Project, "provider.threads": Scope, "provider.leave": Selection, "provider.new": New,
              "provider.history": History, "provider.send": Send, "provider.stop": Selection,
              "provider.controls": Selection, "provider.configure": Configure,
              "provider.approve": Approve}


def directory(folder):
    path = Path(folder) if folder else None
    return path if path and path.is_absolute() and path.is_dir() and path.resolve() == path else None


class Providers:
    """One Host owns both the mention path and the paired view of the same CLI threads."""

    def __init__(self, host):
        self.host = host
        self.registry = {}
        self.output = self.selected = None
        self.owner = new_id("mobile")
        self.desktop = new_id("desktop")
        self.listeners = {}
        self.clients, self.watchers, self.writes = {}, {}, {}
        self.wakes, self.paired = set(), set()
        self.closed = False

    async def refresh(self, plugins, changed=None):
        for identity in ([changed] if changed else plugins):
            if not identity.startswith("provider-"):
                continue
            row = plugins[identity]
            key = identity.removeprefix("provider-")
            registration = None
            if row["enabled"] and not row["removed"]:
                spec = catalog.parse(json.loads(row["manifest_json"]))
                if spec:
                    root = catalog.ROOT / key if row["official"] else Path(row["package_path"])
                    registration = Registration(spec, root, row["revision"])
            if registration == self.registry.get(key):
                continue
            if registration:
                self.registry[key] = registration
            else:
                self.registry.pop(key, None)
            expired = [self.clients.pop(k) for k in list(self.clients) if k[1] == key]
            self.paired.difference_update(expired)
            await asyncio.gather(*(client.close() for client in expired))

    def metadata(self):
        return [{"id": entry.spec.id, "name": entry.spec.name, "thread_metadata": entry.spec.thread_metadata}
                for entry in self.registry.values()]

    def available(self, folder):
        commands = self.host.tools.providers["exec_command"].commands_enabled
        return {"items": [entry.available(folder, commands) for entry in list(self.registry.values())]}

    async def emit(self, event):
        key = event["project_id"], event["provider"], event["thread_id"]
        for signal in self.listeners.get(key, ()):
            signal.set()
        view = self.selected
        if not self.output or not view or self.closed:
            return
        if (event["project_id"], event["provider"], event["thread_id"]) != (
                view.project_id, view.provider, view.thread_id):
            return
        if self.validated is not self.host.changed:
            signal = self.host.changed
            if not await self.host.store.call(lambda db: chat_threads.routes(
                    db, view.project_id, view.session_id, view.provider, view.thread_id)):
                return
            self.validated = signal
        if view is self.selected and self.output:
            await self.output({**event, "session_id": view.session_id})

    def project(self, db, spec, *, write=False):
        require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
        self.host.assert_project_available(spec.project_id)
        if isinstance(spec, Scope):
            session = self.host.members.scope(db, spec.session_id, spec.project_id)
            require(session["archived"] != 2, "SESSION_DELETED", "会话已删除。")
            require(not write or not session["archived"], "SESSION_ARCHIVED", "归档会话仅供查看。")
        binding = one(db, """SELECT folder,created_at,(SELECT coalesce(max(position),0) FROM events) AS position
            FROM projects WHERE id=?""", (spec.project_id,))
        require(binding, "NOT_FOUND", "项目不存在。")
        return binding

    def client(self, spec, binding):
        folder = directory(binding["folder"])
        require(folder, "PROJECT_UNAVAILABLE", "请先在电脑上为项目绑定可用的原件目录。")
        registration = self.registry.get(spec.provider)
        require(registration, "PLUGIN_DISABLED", "当前会话插件未安装或已停用。")
        scope = spec.project_id, binding["created_at"], folder
        if scope not in self.watchers:
            self.watchers[scope] = asyncio.create_task(self.watch(scope, binding["position"]))
        key = scope, spec.provider, None
        if key not in self.clients:
            self.clients[key] = Client(registration, scope, self.emit, self.host.tools.providers["exec_command"])
        return self.clients[key]

    def routed(self, base, route):
        if not route["worker"]:
            return base
        client = self.clients.get((base.scope, base.provider, route["worker"]))
        require(client and not client.closed, "LOGIN_CHANGED", "独立会话已退出。")
        return client

    async def retire(self, client):
        key = client.scope, client.provider, client.worker
        if self.clients.pop(key, None) is client:
            self.paired.discard(client)
            await client.close()

    async def call(self, op, args, *, desktop=False):
        require(op in OPERATIONS, "INVALID_REQUEST", "不支持这项第三方操作。")
        try:
            spec = OPERATIONS[op].model_validate(args, strict=True)
        except ValidationError:
            raise RuntimeFault("INVALID_REQUEST", "请先选择群聊，并核对第三方对话参数。") from None
        write = op in ("provider.send", "provider.new", "provider.configure", "provider.approve")
        binding = await self.host.store.call(lambda db: self.project(db, spec, write=write))
        if op == "provider.list":
            return await asyncio.to_thread(self.available, directory(binding["folder"]))
        client = self.client(spec, binding)
        feature = {"provider.stop": "stop", "provider.approve": "approve", "provider.configure": "controls"}.get(op)
        if op == "provider.send" and spec.image_ids:
            feature = "images"
            require(len(set(spec.image_ids)) == len(spec.image_ids), "INVALID_REQUEST", "请勿重复添加同一张图片。")
        if op == "provider.new" and (spec.thread_id or spec.context_window):
            feature = "context_window"
        capabilities = client.registration.spec.capabilities
        if op == "provider.new" and spec.launch_mode:
            require(not spec.thread_id and spec.context_window is None and
                    any(mode.id == spec.launch_mode for mode in client.registration.spec.launch_modes),
                    "PROVIDER_UNSUPPORTED", "请从当前插件的独立对话启动选项中选择。")
            require(client.authority.commands_enabled, "PERMISSION_DENIED", "电脑未授权命令执行。")
        require(not feature or feature in capabilities, "PROVIDER_UNSUPPORTED", "当前插件不支持此操作。")
        if op not in ("provider.new", "provider.send"):
            return await self.perform(client, op, spec, desktop)

        digest = hashlib.sha256(encode([op, spec, binding["folder"], binding["created_at"]]).encode()).digest()
        intent = desktop, spec.project_id, spec.key
        if intent not in self.writes:
            task = asyncio.create_task(self.perform(client, op, spec, desktop))
            self.writes[intent] = digest, task
            task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        previous, task = self.writes[intent]
        require(previous == digest, "IDEMPOTENCY_CONFLICT", "同一请求标识已用于其他操作。")
        return await asyncio.shield(task)

    def summary(self, thread, route):
        number = route["registration_no"]
        spec = self.registry[route["provider"]].spec
        label = f"{spec.name} #{number}"
        if route["launch_mode"]:
            label += " · " + next(mode.name for mode in spec.launch_modes if mode.id == route["launch_mode"])
        return {"id": route["thread_id"], "state": thread.get("state", "idle"),
                "title": label, "registration_no": number}

    def join(self, db, spec, client, tid, owner):
        binding = self.project(db, spec, write=True)
        require(not client.closed and binding["folder"] == str(client.directory),
                "PROJECT_UNAVAILABLE", "项目目录已更换。")
        # Never use a mobile login to take over active memberships in other chats.
        account = one(db, """SELECT a.* FROM external_accounts a
            LEFT JOIN external_account_logins l USING(registration_no)
            LEFT JOIN external_members m ON m.registration_no=a.registration_no AND m.is_alias=0 AND m.session_id=?
            WHERE a.product_key=? AND l.registration_no IS NULL AND NOT EXISTS (
                SELECT 1 FROM external_members e WHERE e.registration_no=a.registration_no
                AND e.is_alias=0 AND e.session_id<>? AND e.left_at IS NULL)
            ORDER BY m.id IS NULL,a.registration_no LIMIT 1""", (spec.session_id, spec.provider, spec.session_id))
        accounts = self.host.external_agents
        account = account or accounts.create(db, spec.provider, client.registration.spec.name)
        accounts.claim(db, account, new_id("conversation"), owner, mobile=True)
        member = self.host.members.join_account(db, account, spec.session_id, spec.project_id)
        chat_threads.bind(db, account, member_id=member["id"], owner=owner, tid=tid, worker=client.worker,
                          launch_mode=spec.launch_mode)
        return self.lookup(db, spec, tid)

    @staticmethod
    def lookup(db, spec, tid, expected=None):
        values = chat_threads.routes(db, spec.project_id, spec.session_id, spec.provider, tid)
        require(len(values) == 1 and (expected is None or values[0]["route"] == expected),
                "LOGIN_CHANGED", "这个群聊账号已退出或切换对话。")
        return values[0]

    async def listing(self, client, spec):
        entries = await self.host.store.call(lambda db: chat_threads.routes(
            db, spec.project_id, spec.session_id, spec.provider))
        items, unavailable = [], 0
        for route in entries:
            try:
                thread = await self.routed(client, route).call("resolve", route["thread_id"])
                await self.host.store.call(lambda db: self.lookup(db, spec, route["thread_id"], route["route"]))
            except RuntimeFault as error:
                if error.code not in {"PERMISSION_DENIED", "NOT_FOUND", "PROVIDER_ERROR", "LOGIN_CHANGED", "PROVIDER_DISCONNECTED"}:
                    raise
                unavailable += 1
                continue
            items.append(self.summary(thread, route))
        return {"items": items, "cursor": None, "unavailable": unavailable}

    async def replace_empty(self, client, spec):
        old = await self.host.store.call(lambda db: self.lookup(db, spec, spec.thread_id))
        client = self.routed(client, old)
        async with client.lock(spec.thread_id):
            thread = await client.call("resolve", spec.thread_id)
            require(old["owner"] == self.owner and thread.get("empty") is True,
                    "PROVIDER_BUSY", "只能为当前空白对话重新设置窗口。")
            await self.check(client, spec, old, write=True)
            created = await client.call("new", context_window=spec.context_window)
            def switch(db):
                self.project(db, spec, write=True)
                self.lookup(db, spec, spec.thread_id, old["route"])
                db.execute("UPDATE chat_threads SET thread_id=?,route=? WHERE route=?",
                           (created["id"], new_id("route"), old["route"]))
                return self.lookup(db, spec, created["id"])
            route = await self.host.store.call(switch, transaction=True)
            self.host.notify()
            return self.summary(created, route)

    async def perform(self, client, op, spec, desktop):
        if op == "provider.threads":
            return await self.listing(client, spec)
        if op == "provider.new":
            if spec.thread_id:
                return await self.replace_empty(client, spec)
            owner = self.desktop if desktop else self.owner
            if spec.launch_mode or desktop or client.registration.spec.isolated:
                client = Client(client.registration, client.scope, self.emit, client.authority, new_id("worker"))
                self.clients[client.scope, client.provider, client.worker] = client
            if not desktop:
                self.paired.add(client)
            try:
                created = await client.call("new", context_window=spec.context_window,
                                            **({"launch_mode": spec.launch_mode} if spec.launch_mode else {}))
                route = await self.host.store.call(lambda db: self.join(db, spec, client, created["id"], owner), transaction=True)
                client.member = route["member_id"] if client.worker else None
                self.host.notify()
                return self.summary(created, route)
            finally:
                if client.worker and not client.member:
                    await self.retire(client)
        if op == "provider.send":
            require(spec.text.strip() or spec.image_ids, "INVALID_REQUEST", "请输入消息。")
        tid = spec.thread_id
        route = await self.host.store.call(lambda db: self.lookup(db, spec, tid))
        client = self.routed(client, route)
        async with client.lock(tid):
            if op == "provider.leave":
                thread = await client.call("resolve", tid)
                require(thread.get("state") not in ("running", "waiting"), "PROVIDER_BUSY", "请先结束当前回合。")
                def leave(db):
                    self.lookup(db, spec, tid, route["route"])
                    member = one(db, "SELECT * FROM external_members WHERE id=?", (route["member_id"],))
                    return self.host.members.leave_account(db, member)
                result = await self.host.store.call(leave, transaction=True)
                if client.worker:
                    await self.retire(client)
                self.host.notify()
                return result
            if not desktop and route["owner"] != self.desktop and op in ("provider.send", "provider.configure", "provider.approve"):
                self.paired.add(client)
            if op == "provider.send":
                return await self.send(client, spec, route, "send", image_ids=spec.image_ids, text=spec.text)
            if op == "provider.controls" and "controls" not in client.registration.spec.capabilities:
                return {"editable": False, "commands": []}
            params = spec.model_dump(exclude={"project_id", "session_id", "provider", "thread_id"})
            await client.connect()
            await self.check(client, spec, route, write=op in ("provider.configure", "provider.approve"))
            result = await client.call(op.removeprefix("provider."), tid, **params)
            if op in ("provider.history", "provider.controls"):
                await self.check(client, spec, route, write=False)
            if op == "provider.history":
                if not desktop:
                    self.selected, self.validated = spec, self.host.changed
                return {**result, **self.summary(result, route)}
            return result

    async def check(self, client, spec, route, *, write):
        def current(db):
            self.project(db, spec, write=write)
            self.lookup(db, spec, spec.thread_id, route["route"])
        await self.host.store.call(current)
        require(not client.closed and not self.closed and self.registry.get(spec.provider) is client.registration,
                "LOGIN_CHANGED", "会话登录或插件已更换。")

    async def send(self, client, spec, route, method, *, image_ids=(), **payload):
        if image_ids:
            require("images" in client.registration.spec.capabilities, "PROVIDER_UNSUPPORTED", "插件不支持图片。")
            artifacts = self.host.artifacts
            records = await self.host.store.call(lambda db: artifacts.uploaded_images(
                db, spec.project_id, spec.session_id, image_ids))

            def encode_images():
                return [{"artifact_id": row["id"], "mime_type": row["media_type"],
                         "data": base64.b64encode(artifacts.read_image(row)).decode("ascii")} for row in records]

            payload["images"] = await asyncio.to_thread(encode_images)
        # No message crosses the process boundary until the writer has acquired
        # this exact thread and the original login has been checked again.
        await client.call("prepare", spec.thread_id)
        await self.check(client, spec, route, write=True)
        return await client.call(method, spec.thread_id, **payload)

    def wake(self, target, receipt):
        task = asyncio.create_task(self._wake(target, receipt))
        self.wakes.add(task)
        task.add_done_callback(self.wakes.discard)

    async def _wake(self, target, receipt):
        spec = Selection(project_id=target["project_id"], session_id=target["session_id"],
                         provider=target["provider"], thread_id=target["thread_id"])
        try:
            def current(db):
                self.lookup(db, spec, spec.thread_id, target["route"])
                return self.project(db, spec, write=True)
            binding = await self.host.store.call(current)
            client = self.routed(self.client(spec, binding), target)
            message = {k: receipt[k] for k in ("project_id", "session_id", "board_id", "id", "reply_to", "content")}
            message["sender"] = receipt["source"].get("name")
            message["recipient_registration_no"] = target["registration_no"]
            message["consumer_id"] = target["consumer_id"]
            async with client.lock(spec.thread_id):
                await self.send(client, spec, target, "wake", message=message,
                                image_ids=receipt["source"].get("image_ids", ()))
        except RuntimeFault as error:
            # The durable inbox survives failure. Never retry an uncertain provider turn.
            await self.host.store.call(lambda db: chat_threads.unconfirmed(db, target, receipt["id"], error.code),
                                       transaction=True)
            self.host.notify()

    async def watch(self, scope, after):
        project, _, folder = scope
        try:
            async for event in self.host.events_service.stream(project, after=after):
                if event["kind"] == "project.deleted":
                    break
                if event["kind"] in ("member.left", "member.login_changed"):
                    member = event["data"].get("member_id")
                    for client in list(self.clients.values()):
                        if client.worker and member and client.member == member and client.scope == scope:
                            if not await self.host.store.call(lambda db: one(db,
                                    "SELECT 1 FROM chat_threads WHERE member_id=? AND worker=?", (member, client.worker))):
                                await self.retire(client)
                if event["kind"] == "project.updated":
                    current = await self.host.projects.get(project)
                    if directory(current["folder"]) != folder:
                        break
        except RuntimeFault as error:
            if error.code != "NOT_FOUND":
                raise
        finally:
            # During Host shutdown close() joins watchers first, then owns all remaining workers.
            if not self.closed and not self.host.closing:
                clients = [self.clients.pop(key) for key in list(self.clients) if key[0] == scope]
                self.paired.difference_update(clients)
                self.watchers.pop(scope, None)
                await asyncio.gather(*(client.close() for client in clients))

    async def detach(self):
        """Revoke the phone without stopping independent group-only CLI clients."""
        self.output = self.selected = None
        if self.closed:
            return
        await self.host.store.call(lambda db: chat_threads.release(db, "l.connection_id=?", (self.owner,)), transaction=True)
        self.host.notify()
        self.owner = new_id("mobile")
        clients = [self.clients.pop(k) for k in list(self.clients) if self.clients[k] in self.paired]
        self.paired.clear()
        self.writes = {k: v for k, v in self.writes.items() if k[0]}
        await asyncio.gather(*(client.close() for client in clients))

    async def close(self):
        if self.closed:
            return
        self.closed = True
        for listeners in self.listeners.values():
            for signal in listeners:
                signal.set()
        self.output = self.selected = None
        await self.host.store.call(lambda db: chat_threads.release(
            db, "l.connection_id IN (?,?)", (self.owner, self.desktop)), transaction=True)
        self.host.notify()
        watchers = list(self.watchers.values())
        for watcher in watchers:
            watcher.cancel()
        await asyncio.gather(*watchers, return_exceptions=True)
        self.watchers.clear()
        await asyncio.gather(*(client.close() for client in self.clients.values()))
        await asyncio.gather(*(task for _, task in self.writes.values()), return_exceptions=True)
        await asyncio.gather(*self.wakes, return_exceptions=True)
        self.clients.clear()
        self.paired.clear()
        self.writes.clear()
