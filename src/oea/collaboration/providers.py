"""Group routing, current-login checks and paired access to conversation plugins."""

import asyncio
import base64
import hashlib
import json
import logging
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from oea.collaboration import chat_threads, provider_accounts
from oea.collaboration.wakes import unread, update_receipt
from oea.contracts.configuration import Configuration
from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, new_id, one, rows
from oea.plugins.providers import catalog
from oea.plugins.providers.client import Client, Registration


class Project(Configuration):
    project_id: str = Field(min_length=1)


class ProductLogo(Project):
    provider: str = Field(min_length=1, max_length=54)
    revision: int = Field(gt=0)


class ChatScope(Project):
    session_id: str = Field(min_length=1)


class Scope(ChatScope):
    provider: str = Field(min_length=1, max_length=54)


class Write(Scope):
    key: str = Field(pattern="^[0-9a-f]{32}$")


class Accounts(Scope):
    thread_id: str | None = Field(None, min_length=1)


class CreateAccount(Write):
    name: str = Field(min_length=1, max_length=80)


class Account(Write):
    registration_no: int = Field(gt=0, lt=2**63)


class RenameAccount(Account, CreateAccount):
    pass


class Open(Write):
    registration_no: int | None = Field(None, gt=0, lt=2**63)
    thread_id: str = Field(min_length=1)


class New(Write):
    login_id: str | None = Field(None, min_length=1)
    registration_no: int | None = Field(None, gt=0, lt=2**63)
    launch_mode: str | None = Field(None, min_length=1, max_length=48)
    thread_id: str | None = Field(None, min_length=1)
    context_window: int | None = Field(None, gt=0, le=2**31 - 1)


class Selection(Scope):
    login_id: str | None = Field(None, min_length=1)
    registration_no: int | None = Field(None, gt=0, lt=2**63)
    thread_id: str = Field(min_length=1)


class Join(Open):
    login_id: str = Field(min_length=1)


class Logout(Selection):
    registration_no: int = Field(gt=0, lt=2**63)
    login_id: str = Field(min_length=1)


class History(Selection):
    cursor: str | None = None


class Children(History):
    parent_id: str | None = Field(default=None, min_length=1, max_length=256)


class ChildHistory(History):
    child_id: str = Field(min_length=1, max_length=256)


class Send(Selection, Write):
    text: str = Field(max_length=65536)
    image_ids: list[str] = Field(default_factory=list, max_length=4)


class Configure(Selection):
    option: Literal["model", "effort", "permission", "approval", "window"]
    value: str = Field(max_length=256)


CONTROL_LABELS = {"permission": "权限", "model": "模型", "effort": "推理强度", "window": "上下文窗口", "approval": "审批方式"}


def selected_value(view, option):
    if option == "window" and "context_window" in view:
        return str(view["context_window"] or "")
    return (view.get(option) or {}).get("value")


class Approve(Selection):
    request_id: str
    allow: bool
    session: bool = False
    answers: dict[str, list[str]] = Field(default_factory=dict)


OPERATIONS = {"provider.list": Project, "provider.logo": ProductLogo, "provider.home": ChatScope, "provider.threads": Scope, "provider.leave": Selection, "provider.new": New,
              "provider.logout": Logout, "provider.join": Join,
              "provider.accounts": Accounts, "provider.account_create": CreateAccount,
              "provider.account_rename": RenameAccount, "provider.account_delete": Account, "provider.open": Open,
              "provider.children": Children, "provider.child_history": ChildHistory,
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
        self.listeners, self.login_listeners = {}, {}
        self.clients, self.watchers, self.writes = {}, {}, {}
        self.wakes, self.paired = set(), set()
        self.pending_wakes = {}
        self.retiring = set()
        self.finishing = set()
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
                    root = catalog.BUNDLED_ROOTS[key] if row["official"] else Path(row["package_path"])
                    registration = Registration(spec, root, row["revision"], row.get("adapter_revision"))
            if registration == self.registry.get(key):
                continue
            if registration:
                self.registry[key] = registration
            else:
                self.registry.pop(key, None)
            expired = [self.clients.pop(k) for k in list(self.clients) if k[1] == key]
            self.paired.difference_update(expired)
            if changed and self.host.peers.connections:
                # Revoke project-side work before waiting for the old native
                # client to shut down. A replacement may advertise the same name.
                await self.host.peers.publish()
            await self.close_clients(expired)
            if self.host.peers.projections.workers:
                await self.host.peers.projections.revalidate()

    def metadata(self):
        return [{"id": entry.spec.id, "name": entry.spec.name, "thread_metadata": entry.spec.thread_metadata}
                for entry in self.registry.values()]

    def available(self, folder):
        commands = self.host.tools.providers["exec_command"].commands_enabled
        return {"items": [entry.available(folder, commands) for entry in list(self.registry.values())]}

    async def logo(self, provider, revision):
        entry = self.registry.get(provider)
        require(entry and entry.revision == revision and entry.spec.logo, "NOT_FOUND", "Provider icon unavailable")
        data = await asyncio.to_thread(catalog.read_logo, entry.root)
        require(self.registry.get(provider) is entry, "NOT_FOUND", "Provider icon changed")
        return data

    async def emit(self, event):
        if event["kind"] == "provider.usage":
            await self.host.usage.capture(event)
            return
        if event["kind"] == "provider.transcript":
            await self.host.store.call(lambda db: chat_threads.record(db, self.host.redact(event)), transaction=True)
            return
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
            current = await self.host.store.call(lambda db: chat_threads.routes(
                db, view.project_id, view.session_id, view.provider, view.thread_id))
            if (not current or view.registration_no and current[0]["registration_no"] != view.registration_no
                    or view.login_id and current[0]["route"] != view.login_id):
                return
            self.validated = signal
        if view is self.selected and self.output:
            await self.output({**event, "session_id": view.session_id})

    def project(self, db, spec, *, write=False):
        require(not self.closed, "PERMISSION_DENIED", "连接已撤销。")
        self.host.assert_project_available(spec.project_id)
        if isinstance(spec, ChatScope):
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

    async def close_clients(self, clients):
        if not clients:
            return
        # A cancelled watcher must not orphan workers already removed from clients.
        closing = asyncio.gather(*(client.close() for client in clients))
        self.retiring.add(closing)
        closing.add_done_callback(self.retiring.discard)
        await asyncio.shield(closing)

    async def retire(self, client):
        key = client.scope, client.provider, client.worker
        if self.clients.pop(key, None) is client:
            self.paired.discard(client)
            await self.close_clients([client])

    async def finish_signed_out(self, client):
        # The Agent can sign out from inside its own turn. Wait for the final
        # provider event without blocking other logins or polling the CLI.
        try:
            while not client.closed and client.rpc and not client.rpc.reader.done():
                client.signed_out.clear()
                async with client.lock(client.thread_id):
                    thread = await client.call("resolve", client.thread_id)
                if thread.get("state") != "running":
                    break
                await client.signed_out.wait()
        except RuntimeFault as error:
            if not client.closed:
                logging.getLogger(__name__).warning("Signed-out provider state unavailable (%s)", error.code)
        finally:
            if not self.closed and not client.closed:
                await self.retire(client)

    async def call(self, op, args, *, desktop=False, limited=False):
        require(op in OPERATIONS, "INVALID_REQUEST", "不支持这项第三方操作。")
        try:
            spec = OPERATIONS[op].model_validate(args, strict=True)
        except ValidationError:
            raise RuntimeFault("INVALID_REQUEST", "请先选择群聊，并核对第三方对话参数。") from None
        write = (isinstance(spec, Write) and not isinstance(spec, Open)) or op in ("provider.configure", "provider.approve", "provider.leave", "provider.logout")
        binding = await self.host.store.call(lambda db: self.project(db, spec, write=write))
        if op == "provider.list":
            return await asyncio.to_thread(self.available, directory(binding["folder"]))
        if op == "provider.logo":
            data = await self.logo(spec.provider, spec.revision)
            return {"png": base64.b64encode(data).decode("ascii")}
        if op == "provider.home":
            require(desktop, "PERMISSION_DENIED", "Use the desktop conversation directory.")
            products = await asyncio.to_thread(self.available, directory(binding["folder"]))
            threads = await self.host.store.call(lambda db: self.conversations(db, spec, binding))
            return {**products, "threads": threads}
        registration = self.registry.get(spec.provider)
        require(registration, "PLUGIN_DISABLED", "当前会话插件未安装或已停用。")
        if op == "provider.logout":
            return await self.logout(spec, limited)
        if op == "provider.accounts":
            return await self.host.store.call(lambda db: provider_accounts.choices(db, spec, limited))
        if op == "provider.threads":
            return await self.host.store.call(lambda db: self.listing(db, spec, binding, limited))
        feature = {"provider.stop": "stop", "provider.approve": "approve", "provider.configure": "controls",
                   "provider.children": "children", "provider.child_history": "children"}.get(op)
        if op == "provider.send" and spec.image_ids:
            feature = "images"
            require(len(set(spec.image_ids)) == len(spec.image_ids), "INVALID_REQUEST", "请勿重复添加同一张图片。")
        if op == "provider.new" and (spec.thread_id or spec.context_window):
            feature = "context_window"
        capabilities = registration.spec.capabilities
        if op == "provider.new" and spec.launch_mode:
            require(not spec.thread_id and spec.context_window is None and
                    any(mode.id == spec.launch_mode for mode in registration.spec.launch_modes),
                    "PROVIDER_UNSUPPORTED", "请从当前插件的独立对话启动选项中选择。")
            require(self.host.tools.providers["exec_command"].commands_enabled, "PERMISSION_DENIED", "电脑未授权命令执行。")
        require(not feature or feature in capabilities, "PROVIDER_UNSUPPORTED", "当前插件不支持此操作。")
        if not isinstance(spec, Write):
            return await self.perform(self.client(spec, binding), op, spec, desktop, limited)

        async def execute():
            if op.startswith("provider.account_"):
                def manage(db):
                    self.project(db, spec, write=True)
                    require(self.registry.get(spec.provider) is registration, "PLUGIN_DISABLED", "请刷新插件列表。")
                    return provider_accounts.manage(self.host, db, op, spec, limited, registration.spec.name)
                result = await self.host.store.call(manage, transaction=True)
                self.host.notify()
                return result
            return await self.perform(self.client(spec, binding), op, spec, desktop, limited)

        digest = hashlib.sha256(encode([op, spec, binding["folder"], binding["created_at"]]).encode()).digest()
        intent = desktop, spec.project_id, spec.key
        if intent not in self.writes:
            task = asyncio.create_task(execute())
            self.writes[intent] = digest, task
            task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        previous, task = self.writes[intent]
        require(previous == digest, "IDEMPOTENCY_CONFLICT", "同一请求标识已用于其他操作。")
        return await asyncio.shield(task)

    def summary(self, thread, route):
        number = route["registration_no"]
        spec = self.registry[route["provider"]].spec
        label = f"{route['name']} #{number}" if number else f"{spec.name} · {route['thread_id'][-6:]}"
        if route["launch_mode"]:
            label += " · " + next((mode.name for mode in spec.launch_modes if mode.id == route["launch_mode"]),
                                  route["launch_mode"])
        return {"id": route["thread_id"], "state": thread.get("state", "idle"),
                "provider": route["provider"], "managed": bool(route["managed"]),
                "title": label, "registration_no": number, "logged_in": bool(route["route"] and number),
                "joined": bool(route["route"] and number), "last_registration_no": route.get("last_registration_no", number),
                "conversation_key": hashlib.sha256(route["worker"].encode()).hexdigest() if route.get("worker") else None,
                "login_id": route["route"]}

    def join(self, db, spec, client, tid, owner, limited, launch_mode=None):
        binding = self.project(db, spec, write=True)
        require(not client.closed and self.registry.get(spec.provider) is client.registration
                and owner in (self.owner, self.desktop) and binding["folder"] == str(client.directory)
                and binding["created_at"] == client.scope[1],
                "PROJECT_UNAVAILABLE", "项目目录已更换。")
        if launch_mode:
            require(client.authority.commands_enabled, "PERMISSION_DENIED", "电脑已撤销独立启动所需的命令权限。")
        if not spec.registration_no:
            chat_threads.private(db, spec, owner, client, tid, launch_mode)
        else:
            account = provider_accounts.free(db, spec, limited)
            accounts = self.host.external_agents
            accounts.claim(db, account, new_id("conversation"), owner, restore=False)
            member = self.host.members.join_account(db, account, spec.session_id, spec.project_id)
            chat_threads.bind(db, account, member_id=member["id"], owner=owner, tid=tid, worker=client.worker,
                              launch_mode=launch_mode)
        route = self.lookup(db, spec, tid)
        if isinstance(spec, New) and spec.context_window:
            chat_threads.save_controls(db, route, {"window": str(spec.context_window)})
        return route

    @staticmethod
    def lookup(db, spec, tid, expected=None):
        values = chat_threads.routes(db, spec.project_id, spec.session_id, spec.provider, tid)
        if expected is None and getattr(spec, "thread_id", None) == tid:
            expected = getattr(spec, "login_id", None)
        require(len(values) == 1 and (expected is None or values[0]["route"] == expected)
                and (spec.registration_no is None or values[0]["registration_no"] == spec.registration_no),
                "LOGIN_CHANGED", "这个群聊账号已退出或切换对话。")
        return values[0]

    def conversations(self, db, spec, binding, provider=None):
        entries = rows(db, """SELECT c.thread_id,CASE WHEN t.route IS NULL THEN c.registration_no ELSE t.registration_no END AS registration_no,
            c.registration_no AS last_registration_no,c.provider,c.managed,c.updated_at,a.name,
            CASE WHEN t.route IS NULL THEN c.launch_mode ELSE t.launch_mode END AS launch_mode,t.route,t.worker
            FROM provider_conversations c LEFT JOIN external_accounts a USING(registration_no)
            LEFT JOIN chat_threads t ON t.session_id=c.session_id AND t.folder=c.folder
                AND t.thread_id=c.thread_id AND t.provider=c.provider
            WHERE c.session_id=? AND c.folder=? AND (? IS NULL OR c.provider=?)
            ORDER BY t.route IS NOT NULL DESC,c.updated_at DESC,c.id DESC""",
            (spec.session_id, binding["folder"], provider, provider))
        return [{**self.summary({}, row), "updated_at": row["updated_at"]} for row in entries
                if row["provider"] in self.registry]

    def listing(self, db, spec, binding, limited):
        # Navigation only. Thread IDs, login handles and messages stay in their original chat.
        groups = rows(db, """SELECT p.id AS project_id,p.name AS project,s.id AS session_id,s.name AS chat,
                COUNT(*) AS total, json_group_array(DISTINCT c.registration_no) FILTER (WHERE c.registration_no IS NOT NULL) AS numbers
            FROM provider_conversations c JOIN sessions s ON s.id=c.session_id
            JOIN projects p ON p.id=s.project_id AND p.folder=c.folder
            WHERE c.provider=? AND s.source='platform' AND s.archived=0 AND s.id<>?
                AND (NOT ? OR p.id=?)
            GROUP BY s.id ORDER BY max(c.updated_at) DESC,s.id""",
            (spec.provider, spec.session_id, limited, spec.project_id))
        return {"items": self.conversations(db, spec, binding, spec.provider),
                "other_chats": [{**group, "numbers": json.loads(group["numbers"])} for group in groups
                                if group["project_id"] not in self.host.project_deletion_scopes],
                "cursor": None}

    def select(self, db, spec, client, limited):
        if isinstance(spec, New):
            if spec.registration_no:
                provider_accounts.free(db, spec, limited)
            return None
        saved = one(db, """SELECT c.*, (SELECT MAX(position) FROM provider_messages WHERE conversation_id=c.id) AS last
            FROM provider_conversations c WHERE session_id=? AND provider=? AND folder=? AND thread_id=?""",
            (spec.session_id, spec.provider, str(client.directory), spec.thread_id))
        require(saved, "NOT_FOUND", "当前群聊没有这条对话记录。")
        active = chat_threads.routes(db, spec.project_id, spec.session_id, spec.provider, spec.thread_id)
        if active:
            require(not spec.registration_no or not active[0]["registration_no"] or active[0]["registration_no"] == spec.registration_no,
                    "LOGIN_CHANGED", "此对话已登录，换用其他注册号前请先登出。")
            return active[0]
        self.project(db, spec, write=True)
        require(not one(db, "SELECT 1 FROM chat_threads WHERE provider=? AND thread_id=?",
                        (spec.provider, spec.thread_id)), "ACCOUNT_IN_USE", "此对话正在其他群聊中使用。")
        if spec.registration_no:
            provider_accounts.free(db, spec, limited)
        return saved

    def join_private(self, db, spec, client, limited):
        self.project(db, spec, write=True)
        route = self.lookup(db, spec.model_copy(update={"registration_no": None}), spec.thread_id)
        require(route["owner"] in (self.desktop, self.owner) and not route["member_id"]
                and route["worker"] == client.worker, "LOGIN_CHANGED", "请刷新当前对话。")
        if not spec.registration_no:
            product = client.registration.spec.name
            number = provider_accounts.manage(self.host, db, "provider.account_create",
                CreateAccount(project_id=spec.project_id, session_id=spec.session_id, provider=spec.provider,
                              key=spec.key, name=product), limited, product)
            spec = spec.model_copy(update=number)
        db.execute("DELETE FROM chat_threads WHERE route=?", (route["route"],))
        return self.join(db, spec.model_copy(update={"login_id": None}), client, spec.thread_id,
                         route["owner"], limited, route["launch_mode"])

    async def logout(self, spec, limited):
        # Releasing a chat identity must work even if the native client is unavailable.
        def release(db):
            self.project(db, spec, write=True)
            route = self.lookup(db, spec, spec.thread_id, spec.login_id)
            if limited:
                provider_accounts.account(db, spec, limited)
            chat_threads.release(db, "l.registration_no=?", (route["registration_no"],))
            return {"logged_out": True, "registration_no": route["registration_no"]}

        result = await self.host.store.call(release, transaction=True)
        self.host.notify()
        return result

    @staticmethod
    async def restore_controls(client, tid, saved):
        # Permission can restart the native process. Model selection can reset effort.
        # Use the adapter's normal choice and authority checks, never replay approvals.
        if not saved or "controls" not in client.registration.spec.capabilities:
            return
        unavailable = set()
        for option in CONTROL_LABELS:
            if option not in saved or (option == "effort" and "model" in unavailable):
                continue
            try:
                view = await client.call("configure", tid, option=option, value=saved[option])
            except RuntimeFault as error:
                if error.code not in {"INVALID_REQUEST", "PROVIDER_UNSUPPORTED", "PROVIDER_READ_ONLY", "PERMISSION_DENIED"}:
                    raise
            else:
                if selected_value(view, option) == saved[option]:
                    continue
            unavailable.add(option)
        if unavailable:
            client.unavailable_controls[tid] = unavailable

    async def replace_empty(self, client, spec):
        old = await self.host.store.call(lambda db: self.lookup(db, spec, spec.thread_id))
        client = self.routed(client, old)
        async with client.lock(spec.thread_id):
            thread = await client.call("resolve", spec.thread_id)
            require(old["owner"] == self.owner and thread.get("empty") is True,
                    "PROVIDER_BUSY", "只能为当前空白对话重新设置窗口。")
            def settings(db):
                self.project(db, spec, write=True)
                self.lookup(db, spec, spec.thread_id, old["route"])
                return json.loads(one(db, "SELECT controls_json FROM provider_conversations WHERE id=?",
                                      (old["conversation_id"],))["controls_json"])
            controls = await self.host.store.call(settings)
            require(not client.closed and self.registry.get(spec.provider) is client.registration,
                    "LOGIN_CHANGED", "会话登录或插件已更换。")
            controls.pop("window", None)
            created = await client.call("new", context_window=spec.context_window)
            await self.restore_controls(client, created["id"], controls)
            def switch(db):
                self.project(db, spec, write=True)
                self.lookup(db, spec, spec.thread_id, old["route"])
                db.execute("""UPDATE provider_conversations SET thread_id=?
                    WHERE session_id=? AND provider=? AND folder=? AND thread_id=?""",
                    (created["id"], spec.session_id, spec.provider, old["folder"], spec.thread_id))
                db.execute("UPDATE chat_threads SET thread_id=?,route=? WHERE route=?",
                           (created["id"], new_id("route"), old["route"]))
                chat_threads.save_controls(db, old, {"window": str(spec.context_window) if spec.context_window else None})
                return self.lookup(db, spec, created["id"])
            route = await self.host.store.call(switch, transaction=True)
            if client.worker:
                client.thread_id = created["id"]
            self.host.notify()
            return self.summary(created, route)

    async def perform(self, client, op, spec, desktop, limited):
        if op == "provider.join":
            route = await self.host.store.call(lambda db: self.lookup(
                db, spec.model_copy(update={"registration_no": None}), spec.thread_id))
            client = self.routed(client, route)
            async with client.lock(spec.thread_id):
                route = await self.host.store.call(lambda db: self.join_private(db, spec, client, limited), transaction=True)
                client.member = route["member_id"]
                self.host.notify()
                return self.summary({}, route)
        if op in ("provider.open", "provider.new"):
            if op == "provider.new" and spec.thread_id:
                return await self.replace_empty(client, spec)
            owner = self.desktop if desktop else self.owner
            saved = await self.host.store.call(lambda db: self.select(db, spec, client, limited))
            if saved and saved.get("route"):
                if spec.registration_no and not saved["member_id"]:
                    return await self.perform(client, "provider.join", Join(**spec.model_dump(), login_id=saved["route"]),
                                              desktop, limited)
                return self.summary({}, saved)
            mode = saved["launch_mode"] if saved else spec.launch_mode
            controls = json.loads(saved["controls_json"]) if saved else {}
            if saved and mode:
                require(saved["managed"] and any(item.id == mode for item in client.registration.spec.launch_modes),
                        "PROVIDER_UNSUPPORTED", "当前插件不再支持这段对话的启动模式。")
                require(client.authority.commands_enabled, "PERMISSION_DENIED", "电脑已撤销独立启动所需的命令权限。")
            if mode or controls or desktop or client.registration.spec.isolated:
                client = Client(client.registration, client.scope, self.emit, client.authority, new_id("worker"))
                self.clients[client.scope, client.provider, client.worker] = client
            if not desktop:
                self.paired.add(client)
            try:
                if saved:
                    created = await client.call("resume" if saved["managed"] else "resolve", spec.thread_id,
                                                **({"launch_mode": mode} if mode else {}))
                    await self.restore_controls(client, spec.thread_id, controls)
                    if saved["last"] and client.worker:
                        client.backlog = saved["id"], saved["last"]
                else:
                    created = await client.call("new", context_window=spec.context_window,
                                                **({"launch_mode": mode} if mode else {}))
                route = await self.host.store.call(lambda db: self.join(
                    db, spec, client, created["id"], owner, limited, mode), transaction=True)
                if client.worker:
                    client.member, client.thread_id = route["member_id"], created["id"]
                self.host.notify()
                return self.summary(created, route)
            finally:
                if client.worker and not client.thread_id:
                    await self.retire(client)
        if op == "provider.send":
            require(spec.text.strip() or spec.image_ids, "INVALID_REQUEST", "请输入消息。")
        tid = spec.thread_id
        route = await self.host.store.call(lambda db: self.lookup(db, spec, tid))
        client = self.routed(client, route)
        if client.projection and op == "provider.approve":
            require(desktop and not spec.session and not spec.answers, "PERMISSION_DENIED", "Use owner approval")
            return await self.host.peers.projections.provider_decide(client.worker, spec.request_id, spec.allow)
        async with client.lock(tid):
            if op == "provider.leave":
                thread = await client.call("resolve", tid)
                require(thread.get("state") not in ("running", "waiting"), "PROVIDER_BUSY", "请先结束当前回合。")
                def leave(db):
                    self.lookup(db, spec, tid, route["route"])
                    member = one(db, "SELECT * FROM external_members WHERE id=?", (route["member_id"],))
                    require(member, "NOT_FOUND", "当前对话尚未入群。")
                    result = self.host.members.leave_account(db, member)
                    if route["owner"] in (self.owner, self.desktop) and (
                            not route["launch_mode"] or self.host.tools.providers["exec_command"].commands_enabled):
                        chat_threads.private(db, spec, route["owner"], client, tid, route["launch_mode"])
                        result["thread"] = self.summary(thread, self.lookup(db, Selection(
                            project_id=spec.project_id, session_id=spec.session_id, provider=spec.provider, thread_id=tid), tid))
                    return result
                result = await self.host.store.call(leave, transaction=True)
                client.member = None
                if client.worker and "thread" not in result:
                    await self.retire(client)
                self.host.notify()
                return result
            if not desktop and route["owner"] != self.desktop and op in ("provider.send", "provider.configure", "provider.approve"):
                self.paired.add(client)
            if op == "provider.send":
                return await self.send(client, spec, route, "send", image_ids=spec.image_ids, text=spec.text)
            if op == "provider.controls" and "controls" not in client.registration.spec.capabilities:
                return {"editable": False, "commands": []}
            params = spec.model_dump(exclude={"project_id", "session_id", "provider", "thread_id", "registration_no", "login_id"})
            await client.connect()
            await self.check(client, spec, route, write=op in ("provider.configure", "provider.approve"))
            if op == "provider.history" and client.backlog:
                earlier = spec.cursor and spec.cursor.startswith("saved:")
                result = await client.call("history", tid, cursor=None if earlier else spec.cursor)
                if earlier or not result.get("cursor"):
                    await self.host.store.call(lambda db: chat_threads.older(
                        db, result, client.backlog, spec.cursor if earlier else None))
            else:
                result = await client.call(op.removeprefix("provider."), tid, **params)
            if op == "provider.configure":
                require(selected_value(result, spec.option) == spec.value, "PROVIDER_ERROR", "插件未确认所选设置，请刷新。")
                await self.check(client, spec, route, write=True, configured=result)
                if tid in client.unavailable_controls:
                    client.unavailable_controls[tid].discard(spec.option)
                    if spec.option == "model":
                        client.unavailable_controls[tid].discard("effort")
            if op in ("provider.controls", "provider.configure") and client.unavailable_controls.get(tid):
                missing = "、".join(label for key, label in CONTROL_LABELS.items() if key in client.unavailable_controls[tid])
                result["notice"] = f"上次选择的{missing}当前不可用，请核对设置。" + (result.get("notice") or "")
            if op in ("provider.history", "provider.controls", "provider.children", "provider.child_history"):
                await self.check(client, spec, route, write=False, history=result if op == "provider.history" else None, limited=limited)
            if op == "provider.history":
                if client.projection and limited:
                    result.pop("pending", None)
                if not desktop:
                    self.selected, self.validated = spec, self.host.changed
                return {**result, **self.summary(result, route)}
            return result

    async def check(self, client, spec, route, *, write, history=None, mention=None, limited=False, configured=None):
        def current(db):
            self.project(db, spec, write=write)
            self.lookup(db, spec, spec.thread_id, route["route"])
            if history is not None:
                chat_threads.present_mentions(db, history, spec.project_id, spec.session_id)
                history["usage_summary"] = self.host.usage.conversation(db, route, limited, client.usage_account)
            if configured is not None:
                changes = {spec.option: spec.value or None}
                if spec.option == "model":
                    changes["effort"] = selected_value(configured, "effort")
                chat_threads.save_controls(db, route, changes)
            return not mention or unread(db, mention, route["member_id"])
        ready = await self.host.store.call(current, transaction=configured is not None)
        require(not client.closed and not self.closed and self.registry.get(spec.provider) is client.registration,
                "LOGIN_CHANGED", "会话登录或插件已更换。")
        return ready

    async def send(self, client, spec, route, method, *, image_ids=(), prepared=False, **payload):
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
        if not prepared:
            await client.call("prepare", spec.thread_id)
        if not await self.check(client, spec, route, write=True,
                                mention=payload["message"]["id"] if method == "wake" else None):
            return
        return await client.call(method, spec.thread_id, **payload)

    def wake(self, target, receipt):
        task = asyncio.create_task(self._wake(target, receipt))
        self.wakes.add(task)
        task.add_done_callback(self.wakes.discard)

    def acknowledge(self, keys):
        for key in keys:
            gate = self.pending_wakes.get(key)
            if gate:
                gate.acknowledge(key)

    async def schedule_wake(self, gate, target, receipt, attempt, *, accepted=None):
        key = receipt["id"], target["member_id"]
        async def update(status, code=None):
            if not await self.host.store.call(lambda db: update_receipt(db, *key, status, code), transaction=True):
                return False
            self.host.notify()
            if self.host.peers.connections:
                self.host.peers.chat.changed(receipt["session_id"])
            return True

        async def pending():
            self.pending_wakes[key] = gate
            if not await update("WAKE_PENDING"):
                return False
            if accepted and not accepted.done():
                accepted.set_result({"status": "WAKE_PENDING"})
            return True

        try:
            result = await gate.deliver(key, attempt, pending)
        except (RuntimeFault, OSError) as exc:
            if key not in self.pending_wakes:
                raise
            await update("WAKE_UNCONFIRMED", getattr(exc, "code", "PROVIDER_DISCONNECTED"))
            return "WAKE_UNCONFIRMED"
        else:
            if result == "WAKE_EXTERNAL" or key in self.pending_wakes:
                if not await update(result):
                    return "delivered"
            return result
        finally:
            self.pending_wakes.pop(key, None)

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
            gate = client.wake_gate(spec.thread_id)
            async def attempt():
                async with client.lock(spec.thread_id):
                    if not await self.check(client, spec, target, write=True, mention=receipt["id"]):
                        return "delivered"
                    try:
                        await client.call("prepare", spec.thread_id)
                    except RuntimeFault as error:
                        if error.code == "PROVIDER_BUSY":
                            return "busy"
                        if error.code == "PROVIDER_EXTERNAL_CONTROL":
                            return "WAKE_EXTERNAL"
                        raise
                    await self.send(client, spec, target, "wake", prepared=True, message=message,
                                    image_ids=receipt["source"].get("image_ids", ()))
                    return "delivered"
            await self.schedule_wake(gate, target, receipt, attempt)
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
                    for signal in self.login_listeners.get(member, ()):
                        signal.set()
                    for client in list(self.clients.values()):
                        if client.scope == scope and self.pending_wakes:
                            for gate in client.wake_gates.values():
                                gate.signal()
                        if (client.worker and member and client.member == member and client.scope == scope
                                and client.signed_out is None):
                            if not await self.host.store.call(lambda db: one(db,
                                    "SELECT 1 FROM chat_threads WHERE worker=?", (client.worker,))):
                                if event["kind"] == "member.left":
                                    await self.retire(client)
                                else:
                                    client.signed_out = asyncio.Event()
                                    task = asyncio.create_task(self.finish_signed_out(client))
                                    self.finishing.add(task)
                                    task.add_done_callback(self.finishing.discard)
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
                await self.close_clients(clients)

    async def detach(self):
        """Revoke the phone without stopping independent group-only CLI clients."""
        self.output = self.selected = None
        if self.closed:
            return
        def release_phone(db):
            chat_threads.release(db, "l.connection_id=?", (self.owner,))
            db.execute("DELETE FROM chat_threads WHERE owner=?", (self.owner,))
        await self.host.store.call(release_phone, transaction=True)
        self.host.notify()
        self.owner = new_id("mobile")
        clients = [self.clients.pop(k) for k in list(self.clients) if self.clients[k] in self.paired]
        self.paired.clear()
        self.writes = {k: v for k, v in self.writes.items() if k[0]}
        await self.close_clients(clients)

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
        await asyncio.gather(*self.retiring, *(client.close() for client in self.clients.values()))
        await asyncio.gather(*self.finishing)
        await asyncio.gather(*(task for _, task in self.writes.values()), return_exceptions=True)
        await asyncio.gather(*self.wakes, return_exceptions=True)
        self.clients.clear()
        self.paired.clear()
        self.writes.clear()
