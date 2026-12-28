"""Provider sessions with separate project authority and local CLI ownership."""

import asyncio
import json
import secrets
import shutil
from typing import Literal

from oea.collaboration import chat_threads, provider_accounts
from oea.collaboration.providers import New, Join, Selection, CreateAccount, directory
from oea.contracts.errors import RuntimeFault, require
from oea.collaboration.wakes import WakeGate, unread
from oea.peer.mcp_proxy import Proxy
from oea.peer.server import check_fields, fingerprint, receipt, record
from oea.peer.store import allowed_projects, can_use_provider, device, is_owner, project
from oea.plugins.providers import catalog
from oea.plugins.providers.client import Client
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows


Action = Literal["join", "leave", "history", "children", "child_history", "send", "stop", "resume", "logout", "answer", "delete"]
READ = {"children", "child_history", "history"}
FIELDS = {"join": set(), "leave": set(), "children": {"parent_id", "cursor"}, "child_history": {"child_id", "cursor"},
          "history": {"cursor"}, "send": {"text"}, "stop": set(), "resume": set(),
          "logout": set(), "delete": set(), "answer": {"request_id", "answers"},
          "wake": {"origin_peer_id", "message"}}


def pending_form(page):
    request = page.get("pending") or {}
    if (request.get("business_input") is True and request.get("questions") and not request.get("session")
            and all(q.get("secret") is False for q in request["questions"])):
        return {"id": request["id"], "questions": request["questions"]}


def public_history(page):
    form = pending_form(page)
    visible = []
    for item in page["items"]:
        if item.get("role") in ("user", "assistant") and "text" in item:
            visible.append({k: item[k] for k in ("id", "role", "text")})
        elif item.get("child_ids"):
            visible.append(child_activity(item))
    return {"state": page.get("state"), "cursor": page.get("cursor"),
            "items": visible,
            "live": page.get("live", ""), "pending": [form] if form else [],
            "waiting_for_owner": bool(page.get("pending") and not form)}


def child_activity(item):
    return {"id": item["id"], "role": "activity", "kind": "tool", "title": "Agent",
            "state": item["state"], "text": "", "child_ids": item["child_ids"]}


def public_children(action, page):
    """Only final answers and navigation cross the peer link. Never forward a native log."""
    def summary(row):
        return {k: row[k] for k in ("id", "title", "state", "parent_id")}
    if action == "children":
        return {"items": [summary(row) for row in page["items"]], "cursor": page.get("cursor")}
    visible = []
    for item in page["items"]:
        if item.get("role") == "assistant" and item.get("phase") == "final_answer":
            visible.append({k: item[k] for k in ("id", "role", "text")})
        elif item.get("child_ids"):
            visible.append(child_activity(item))
    return dict(summary(page), items=visible, cursor=page.get("cursor"), read_only=True)


class Projections:
    # Workers never inherit the local Host's unrestricted command grant.
    commands_enabled = False

    def __init__(self, peers):
        self.service, self.host, self.store = peers, peers.host, peers.store
        self.workers, self.routes = {}, {}
        self.proxy = Proxy(self)
        for name in ("project_provider", "projected_providers", "provider_action", "provider_wake_policy",
                     "hosted_providers", "provider_decide"):
            self.host.registry.register("peers." + name, getattr(self, name), read_only=name in {"projected_providers", "hosted_providers"})

    def supported(self, provider):
        plugin = self.host.providers.registry.get(provider)
        return bool(plugin and plugin.projectable)

    def managed_write(self, worker):
        return (self.host.tools.providers["exec_command"].commands_enabled
                and worker.directory == self.directory(worker.worker)
                and self.host.providers.registry.get(worker.provider) is worker.registration)

    def guard_native(self, operation, thread):
        if operation == "peers.projected_mcp":
            return
        require(not any(w.thread_id == thread and not w.closed for w in self.workers.values()),
                "PERMISSION_DENIED", "Use the bound projection route")

    async def revalidate(self):
        """Retire affected workers when access changes. Files stay under the owner's control."""
        if not self.workers:
            return
        def revoked(db):
            stale = []
            for worker, owner in tuple(self.routes.values()):
                if not worker.thread_id:
                    continue
                try:
                    self.hosted(db, owner, worker.worker)
                    if not worker.closed and self.host.providers.registry.get(worker.provider) is worker.registration:
                        continue
                except RuntimeFault as error:
                    if error.code not in {"NOT_FOUND", "PERMISSION_DENIED", "LOGIN_CHANGED", "SESSION_ARCHIVED"}:
                        raise
                stale.append(worker.worker)
                db.execute("DELETE FROM chat_threads WHERE worker=? AND member_id IS NULL", (worker.worker,))
                if worker.member:
                    chat_threads.release(db, "l.registration_no IN (SELECT registration_no FROM chat_threads WHERE worker=?)",
                                         (worker.worker,))
            return stale
        tokens = await self.store.call(revoked, transaction=True)
        await asyncio.gather(*(self.retire(token) for token in tokens))

    async def close(self):
        if self.service.paused:
            await self.revalidate()
        await asyncio.gather(*(self.retire(token) for token in tuple(self.workers)))

    async def retire(self, token):
        worker = self.workers.pop(token, None)
        if worker:
            self.routes.pop(worker.projection, None)
            if (worker.scope, worker.provider, token) in self.host.providers.clients:
                self.host.providers.clients.pop((worker.scope, worker.provider, worker.worker), None)
            elif worker.project in self.service.connections and not self.host.closing:
                self.service.network.task(self.service.connections[worker.project].call(
                    "control.changed", {"closed_token": token}))
            await worker.close()

    async def hosted_providers(self):
        """Show the local owner the approval prompts hidden from collaborators."""
        return await self.list_for_owner(None)

    @staticmethod
    def owner_access(db, phone):
        if phone is not None:
            peer = device(db, phone)
            require(is_owner(peer) and allowed_projects(peer) is None, "PERMISSION_DENIED", "Device unavailable")

    async def list_for_owner(self, phone):
        def read(db):
            self.owner_access(db, phone)
            return rows(db, """SELECT h.dir_token,h.owner_peer_id AS peer_id,
                p.display_name,h.provider,h.state,h.wake_scope,h.excluded_peer_ids_json FROM hosted_provider_projections h
                JOIN peers p ON p.peer_id=h.owner_peer_id WHERE h.local_project_id IS NULL OR EXISTS
                (SELECT 1 FROM chat_threads WHERE worker=h.dir_token) ORDER BY h.created_at""")
        entries = await self.store.call(read)
        for item in entries:
            entry = self.host.providers.registry.get(item["provider"])
            item["tool_name"] = entry.spec.name if entry else item["provider"]
            item["excluded_peer_ids"] = json.loads(item.pop("excluded_peer_ids_json"))
            item["pending"] = None
            worker = self.workers.get(item["dir_token"])
            if worker and not worker.closed and worker.registration is entry and worker.rpc and not worker.rpc.reader.done():
                page = await worker.call("history", worker.thread_id)
                if page.get("pending") and not pending_form(page):
                    item["pending"] = self.host.redact({k: page["pending"][k] for k in ("id", "prompt")})
        if phone is not None:
            await self.store.call(lambda db: self.owner_access(db, phone))
        return {"items": entries}

    async def provider_decide(self, dir_token: str, request_id: str, allow: bool):
        return await self.decide_for_owner(None, dir_token, request_id, allow)

    async def decide_for_owner(self, phone, dir_token, request_id, allow):
        key = fingerprint([dir_token, request_id])[:32]
        op = "provider.owner_decision"
        params = {"dir_token": dir_token, "request_id": request_id, "allow": allow}
        def check(db):
            self.owner_access(db, phone)
            row = one(db, "SELECT owner_peer_id FROM hosted_provider_projections WHERE dir_token=?", (dir_token,))
            require(row, "NOT_FOUND", "Conversation unavailable")
            owner = row["owner_peer_id"]
            self.hosted(db, owner, dir_token)
            return owner, receipt(db, owner, op, key, params)
        owner, previous = await self.store.call(check)
        if previous:
            return previous
        worker = self.workers.get(dir_token)
        require(worker and not worker.closed, "NOT_FOUND", "Conversation unavailable")
        async with worker.lock(worker.thread_id):
            def reserve(db):
                _, saved = check(db)
                if saved:
                    return saved
                require(page.get("pending") and page["pending"]["id"] == request_id and not pending_form(page),
                        "NOT_FOUND", "Request unavailable")
                record(db, owner, op, key, params, None)
            page = await worker.call("history", worker.thread_id)
            saved = await self.store.call(reserve, transaction=True)
            if saved:
                return saved
            result = await worker.call("approve", worker.thread_id, request_id=request_id, allow=allow,
                                       session=False, answers={})
            await self.store.call(lambda db: self.finish(db, owner, op, key, result))
            self.service.notify()
            return result

    def group(self, db, peer_id, project_id, session_id, *, write=True):
        current = project(db, device(db, peer_id), project_id)
        session = self.host.members.scope(db, session_id, project_id)
        require(not session["archived"] or not write and session["archived"] == 1,
                "SESSION_ARCHIVED", "Group unavailable")
        board = one(db, "SELECT id FROM boards WHERE session_id=? AND scope='session'", (session_id,))
        require(board, "NOT_FOUND", "Group unavailable")
        return current, board["id"]

    @staticmethod
    def membership(db, link, join):
        pid, sid = link["local_project_id"], link["local_session_id"]
        peer, token = link["remote_peer_id"], link["remote_dir_token"]
        previous = one(db, """SELECT id,left_at FROM remote_session_members WHERE session_id=? AND peer_id=?
                           AND member_kind='remote_provider' AND remote_ref_id=?""", (sid, peer, token))
        if bool(previous and previous["left_at"] is None) == join:
            return
        member = previous["id"] if previous else new_id("remote")
        if join:
            db.execute("""INSERT INTO remote_session_members(id,project_id,session_id,peer_id,member_kind,
                       remote_ref_id,display_name,product,joined_at) VALUES(?,?,?,?,'remote_provider',?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET left_at=NULL,joined_at=excluded.joined_at""",
                       (member, pid, sid, peer, token, link["display_name"], link["remote_provider"], now_ms()))
        else:
            db.execute("UPDATE remote_session_members SET left_at=? WHERE id=?", (now_ms(), member))
        event(db, "member.joined" if join else "member.left", project_id=pid, session_id=sid, data={"member_id": member})

    def summary(self, link):
        return {"id": link["id"], "project_id": link["local_project_id"], "session_id": link["local_session_id"],
                "peer_id": link["remote_peer_id"], "provider_id": link["remote_provider"],
                "display_name": link["display_name"], "state": link["state"], "joined": bool(link.get("joined")),
                "online": self.service.online(link["remote_peer_id"]) and link["state"] == "active"}

    async def projected_providers(self, project_id: str, session_id: str):
        def read(db):
            self.host.members.scope(db, session_id, project_id)
            return rows(db, """SELECT l.*, EXISTS(SELECT 1 FROM remote_session_members m
                WHERE m.peer_id=l.remote_peer_id AND m.session_id=l.local_session_id AND m.member_kind='remote_provider'
                AND m.remote_ref_id=l.remote_dir_token AND m.left_at IS NULL) AS joined
                FROM remote_provider_links l WHERE local_project_id=? AND local_session_id=? ORDER BY created_at""", (project_id, session_id))
        return {"items": [self.summary(row) for row in await self.store.call(read)]}

    async def project_provider(self, peer_id: str, provider_id: str, project_id: str, session_id: str, idempotency_key: str,
                               private: bool = True):
        """Open a shared provider in the current session, with optional explicit group membership."""
        _, board = await self.store.call(lambda db: self.group(db, peer_id, project_id, session_id))
        params = {"project_id": project_id, "session_id": session_id, "provider_id": provider_id, "board_id": board, "private": private}
        result = await self.service.request(peer_id, "provider.project", params, idempotency_key)
        token, tid = result["dir_token"], result["thread_id"]

        def save(db):
            self.group(db, peer_id, project_id, session_id)
            prior = one(db, "SELECT * FROM remote_provider_links WHERE remote_peer_id=? AND remote_dir_token=?",
                        (peer_id, token))
            if prior:
                require((prior["local_project_id"], prior["local_session_id"], prior["remote_provider"],
                         prior["remote_thread_id"]) == (project_id, session_id, provider_id, tid),
                        "IDEMPOTENCY_CONFLICT", "Projection changed")
                prior["joined"] = bool(one(db, """SELECT 1 FROM remote_session_members WHERE peer_id=?
                    AND session_id=? AND remote_ref_id=? AND member_kind='remote_provider' AND left_at IS NULL""",
                    (peer_id, session_id, token)))
                return prior
            link, stamp = new_id("projection"), now_ms()
            name = result["display_name"]
            db.execute("""INSERT INTO remote_provider_links(id,local_project_id,local_session_id,remote_peer_id,
                       remote_provider,remote_thread_id,remote_dir_token,display_name,state,created_at)
                       VALUES(?,?,?,?,?,?,?,?,'active',?)""", (link, project_id, session_id, peer_id,
                       provider_id, tid, token, name, stamp))
            saved = one(db, "SELECT * FROM remote_provider_links WHERE id=?", (link,))
            if not private:
                self.membership(db, saved, True)
            else:
                event(db, "provider.changed", project_id=project_id, session_id=session_id, data={"provider": provider_id})
            return dict(saved, joined=not private)
        link = await self.store.call(save, transaction=True)
        self.host.notify()
        self.service.chat.changed(session_id)
        return self.summary(link)

    async def provider_action(self, link_id: str, action: Action, params: dict | None = None,
                              idempotency_key: str | None = None):
        params = {} if params is None else params
        require(action in FIELDS and action != "wake", "PERMISSION_DENIED", "Operation unavailable")
        check_fields(params, FIELDS[action])
        if action == "delete":
            return await self.remove(link_id, idempotency_key)
        def lookup(db):
            link = one(db, """SELECT l.*, EXISTS(SELECT 1 FROM remote_session_members m
                WHERE m.peer_id=l.remote_peer_id AND m.session_id=l.local_session_id AND m.member_kind='remote_provider'
                AND m.remote_ref_id=l.remote_dir_token AND m.left_at IS NULL) AS joined
                FROM remote_provider_links l WHERE id=?""", (link_id,))
            require(link, "NOT_FOUND", "Conversation unavailable")
            self.group(db, link["remote_peer_id"], link["local_project_id"], link["local_session_id"],
                       write=action not in READ)
            require(link["state"] == "active" or action == "resume", "NOT_FOUND", "Conversation signed out")
            return link
        if action in ("join", "leave"):
            if action == "leave":
                link = await self.store.call(lookup)
                page = await self.service.request(link["remote_peer_id"], "provider.history",
                                                  {"dir_token": link["remote_dir_token"]})
                require(page.get("state") not in ("running", "waiting"), "PROVIDER_BUSY", "请先结束当前回合。")
            def change(db):
                link = lookup(db)
                prior = receipt(db, link["remote_peer_id"], "link." + action, idempotency_key, {"id": link_id})
                if prior:
                    return prior
                self.membership(db, link, action == "join")
                result = self.summary(dict(link, joined=action == "join"))
                record(db, link["remote_peer_id"], "link." + action, idempotency_key, {"id": link_id}, result)
                return result
            result = await self.store.call(change, transaction=True)
            self.host.notify()
            self.service.chat.changed(result["session_id"])
            return result
        link = await self.store.call(lookup)
        result = await self.service.request(link["remote_peer_id"], "provider." + action,
            dict(params, dir_token=link["remote_dir_token"]), idempotency_key)
        if action in ("logout", "resume"):
            await self.store.call(lambda db: db.execute("UPDATE remote_provider_links SET state=? WHERE id=?",
                ("signed_out" if action == "logout" else "active", link_id)))
            self.service.notify()
        else:
            current = await self.store.call(lookup)
            if action == "history":
                result["joined"] = bool(current["joined"])
        return result

    async def wake(self, member, receipt, origin_peer_id):
        peer_id = member["peer_id"]
        connection = self.service.connections.get(peer_id)
        if not connection:
            return {"status": "queued_offline"}
        token = member["remote_ref_id"]
        message = {k: receipt[k] for k in ("project_id", "session_id", "board_id", "id", "reply_to", "content")}
        message["sender"] = receipt["source"].get("name")
        key = fingerprint([token, receipt["id"]])[:32]
        gate = connection.wake_gates.setdefault(token, WakeGate())

        async def attempt():
            try:
                scope, active = await self.store.call(lambda db: (
                    self.proxy.scope(db, peer_id, token), unread(db, receipt["id"], member["id"])))
                if not active:
                    return "delivered"
                require(self.service.connections.get(peer_id) is connection and scope["member_id"] == member["id"]
                        and scope["board_id"] == message["board_id"], "LOGIN_CHANGED", "Group changed")
                result = await connection.call("provider.wake", {
                    "dir_token": token, "origin_peer_id": origin_peer_id, "message": message}, key)
                return result["status"]
            except RuntimeFault as error:
                if error.code in {"NOT_FOUND", "PERMISSION_DENIED", "LOGIN_CHANGED"}:
                    return "NOT_DELIVERED"
                raise

        # The request stream can close as soon as the project host owns the wait.
        first = asyncio.get_running_loop().create_future()
        async def deliver():
            try:
                status = await self.host.providers.schedule_wake(gate, {"member_id": member["id"]}, receipt,
                                                                  attempt, accepted=first)
                if not first.done():
                    first.set_result({"status": status})
            except Exception as error:
                if not first.done():
                    first.set_exception(error)
                else:
                    raise
        task = asyncio.create_task(deliver())
        self.host.providers.wakes.add(task)
        task.add_done_callback(self.host.providers.wakes.discard)
        return await asyncio.shield(first)

    async def remove(self, link_id, key):
        require(isinstance(key, str) and len(key) == 32 and all(c in "0123456789abcdef" for c in key),
                "INVALID_REQUEST", "Supply a request key")
        op = "link.delete." + link_id
        def unlink(db):
            link = one(db, "SELECT * FROM remote_provider_links WHERE id=?", (link_id,))
            if not link:
                saved = one(db, "SELECT peer_id,status FROM peer_receipts WHERE op=? AND key=?", (op, key))
                require(saved, "NOT_FOUND", "Conversation unavailable")
                return saved if saved["status"] != "done" else None
            peer_id, token = link["remote_peer_id"], link["remote_dir_token"]
            db.execute("""INSERT INTO peer_receipts(peer_id,op,key,request_hash,status,created_at,project_id)
                       VALUES(?,?,?,?,'started',?,?)""", (peer_id, op, key, fingerprint(link_id), now_ms(),
                       link["local_project_id"]))
            db.execute("""INSERT INTO peer_pending_cleanups(id,peer_id,kind,target_json,idempotency_key,created_at)
                       VALUES(?,?,'provider_dir',?,?,?)""", (link_id, peer_id, encode({"dir_token": token}), key, now_ms()))
            db.execute("UPDATE remote_session_members SET left_at=? WHERE peer_id=? AND remote_ref_id=? AND member_kind='remote_provider'",
                       (now_ms(), peer_id, token))
            db.execute("DELETE FROM remote_provider_links WHERE id=?", (link_id,))
            return {"peer_id": peer_id}
        pending = await self.store.call(unlink, transaction=True)
        self.host.notify()
        if pending:
            await self.cleanup(pending["peer_id"])
            if await self.store.call(lambda db: one(db, "SELECT 1 FROM peer_pending_cleanups WHERE id=?", (link_id,))):
                return {"status": "queued_offline"}
        return {"status": "deleted"}

    async def cleanup(self, peer_id):
        if not self.service.online(peer_id):
            return
        pending = await self.store.call(lambda db: rows(db,
            "SELECT * FROM peer_pending_cleanups WHERE peer_id=? ORDER BY created_at", (peer_id,)))
        operations = {"provider_dir": "provider.delete", "remote_binding_detach": "workspace.detach",
                      "remote_member_leave": "group.leave"}
        for row in pending:
            try:
                await self.service.request(peer_id, operations[row["kind"]], json.loads(row["target_json"]),
                                           row["idempotency_key"])
            except RuntimeFault:
                # The same durable intention is reconciled on the next authenticated connection.
                continue
            def complete(db):
                if row["kind"] == "provider_dir":
                    self.finish(db, peer_id, "link.delete." + row["id"], row["idempotency_key"], {"status": "deleted"})
                db.execute("DELETE FROM peer_pending_cleanups WHERE id=?", (row["id"],))
            await self.store.call(complete, transaction=True)

    def registration(self, db, peer_id, provider):
        peer = device(db, peer_id)
        plugin = self.host.providers.registry.get(provider)
        require(self.supported(provider) and can_use_provider(db, peer, provider),
                "NOT_FOUND", "Provider unavailable")
        return plugin

    def check_local(self, db, peer_id, payload):
        plugin = self.registration(db, peer_id, payload["provider_id"])
        current, board = self.group(db, peer_id, payload["project_id"], payload["session_id"])
        require(current["revision"] == payload.get("project_revision", current["revision"])
                and plugin.revision == payload.get("plugin_revision", plugin.revision),
                "REVISION_CONFLICT", "Project or provider changed")
        require(directory(one(db, "SELECT folder FROM projects WHERE id=?", (current["id"],))["folder"]),
                "NOT_FOUND", "Project directory unavailable")
        require(catalog.command(plugin.spec) is not None, "NOT_FOUND", "Provider unavailable")
        return plugin, current, board

    async def new_local(self, owner, params, key):
        """The caller is a collaborator of a project and provider on this Host."""
        check_fields(params, {"project_id", "session_id", "provider_id", "private"})
        require(type(params.get("private", True)) is bool, "INVALID_REQUEST", "Invalid membership option")
        def begin(db):
            plugin, current, board = self.check_local(db, owner, params)
            prior = receipt(db, owner, "provider.new", key, params)
            if prior:
                return prior, None
            payload = dict(params, op="provider.new", project_revision=current["revision"],
                           plugin_revision=plugin.revision, board_id=board,
                           diff=[{"field": "provider", "before": None, "after": plugin.spec.name}])
            result = None
            if current["approval_required"]:
                result = self.service.inbox.insert(db, device(db, owner), key, current["name"], payload=payload)
            record(db, owner, "provider.new", key, params, result)
            db.execute("UPDATE peer_receipts SET project_id=? WHERE peer_id=? AND op='provider.new' AND key=?",
                       (current["id"], owner, key))
            return result, payload
        result, payload = await self.store.call(begin, transaction=True)
        if result:
            self.service.inbox.notify()
            return result
        return await self.open_local(owner, payload, key)

    async def open_local(self, owner, payload, key):
        """Join only a newly created, restricted worker. Never select an existing private thread."""
        providers = self.host.providers
        spec = New(project_id=payload["project_id"], session_id=payload["session_id"],
                   provider=payload["provider_id"], key=key)
        def select(db):
            self.check_local(db, owner, payload)
            return providers.project(db, spec, write=True)
        binding = await self.store.call(select)
        base = providers.client(spec, binding)
        token, route = secrets.token_hex(24), secrets.token_hex(24)
        async def emit(event):
            await providers.emit(event)
            if event.get("kind") == "provider":
                self.service.notify()
        worker = Client(base.registration, base.scope, emit, self, token, projection=route)
        self.workers[token] = worker
        self.routes[route] = worker, owner
        try:
            worker.thread_id = (await worker.call("new"))["id"]
            name = base.registration.spec.name
            result = {"status": "approved", "dir_token": token, "display_name": name}
            if "provider_request" in payload:
                result["request_id"] = payload["provider_request"]
            def save(db):
                self.check_local(db, owner, payload)
                selection = spec
                if not payload.get("private", True):
                    account = provider_accounts.manage(self.host, db, "provider.account_create", CreateAccount(
                        project_id=spec.project_id, session_id=spec.session_id, provider=spec.provider, key=key, name=name),
                        True, name)
                    selection = spec.model_copy(update=account)
                target = providers.join(db, selection, worker, worker.thread_id, providers.desktop, True)
                result["joined"] = bool(target["member_id"])
                db.execute("""INSERT INTO hosted_provider_projections(dir_token,owner_peer_id,remote_project_id,
                    remote_session_id,remote_board_id,remote_consumer_id,provider,thread_id,managed_dir,local_project_id,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (token, owner, spec.project_id, spec.session_id, payload["board_id"],
                    target["consumer_id"] or new_id("provider"), spec.provider, worker.thread_id, str(worker.directory), spec.project_id, now_ms()))
                self.finish(db, owner, "provider.new", key, result)
                return target["member_id"]
            worker.member = await self.store.call(save, transaction=True)
            providers.clients[worker.scope, worker.provider, token] = worker
            self.host.notify()
            return result
        except BaseException:
            await self.retire(token)
            raise

    def hosted(self, db, owner, token, action=None):
        row = one(db, "SELECT * FROM hosted_provider_projections WHERE owner_peer_id=? AND dir_token=?", (owner, token))
        require(row, "NOT_FOUND", "Conversation unavailable")
        self.registration(db, owner, row["provider"])
        if row["local_project_id"]:
            self.group(db, owner, row["local_project_id"], row["remote_session_id"], write=action not in READ)
            thread = one(db, "SELECT member_id,route,registration_no FROM chat_threads WHERE worker=? AND thread_id=?", (token, row["thread_id"]))
            require(thread, "LOGIN_CHANGED", "Conversation unavailable")
            row.update(thread)
        require(row["state"] == "active" or action == "resume" and row["state"] == "signed_out",
                "NOT_FOUND", "Conversation unavailable")
        return row

    def directory(self, token):
        parent = self.host.root / "provider-workspaces"
        path = parent / token
        require(path.parent == parent and path.resolve() == path and path != parent,
                "PROJECT_UNAVAILABLE", "Managed directory changed")
        return path

    def worker(self, owner, token, registration, thread_id=None):
        if token not in self.workers:
            route = secrets.token_hex(24)
            async def emit(event):
                if event.get("kind") == "provider.usage":
                    await self.host.usage.capture(event)
                if event.get("kind") == "provider":
                    self.service.notify()
                    if owner in self.service.connections:
                        change = {"ready_token": token} if event.get("turn_idle") else {}
                        if event.get("worker_disconnected"):
                            change = {"closed_token": token}
                        self.service.network.task(self.service.connections[owner].call("control.changed", change))
            worker = Client(registration, (owner, token, self.directory(token)), emit, self, token, projection=route)
            worker.thread_id = thread_id
            self.workers[token] = worker
            self.routes[route] = worker, owner
        worker = self.workers[token]
        require(worker.registration is registration and worker.project == owner and not worker.closed,
                "PLUGIN_DISABLED", "Provider changed")
        return worker

    async def create(self, owner, params, key):
        check_fields(params, {"provider_id", "project_id", "session_id", "board_id", "private"})
        provider = params["provider_id"]
        def begin(db):
            require(device(db, owner)["kind"] == "desktop", "NOT_FOUND", "Provider unavailable")
            registration = self.registration(db, owner, provider)
            existing = receipt(db, owner, "provider.project", key, params)
            if existing:
                self.hosted(db, owner, existing["dir_token"])
            else:
                require(catalog.command(registration.spec) is not None, "NOT_FOUND", "Provider unavailable")
                record(db, owner, "provider.project", key, params, None)
            return registration, existing
        registration, existing = await self.store.call(begin, transaction=True)
        if existing:
            return existing
        token = secrets.token_hex(24)
        path = self.directory(token)
        path.mkdir(mode=0o700, parents=True)
        worker = self.worker(owner, token, registration)
        try:
            created = await worker.call("new")
            worker.thread_id = created["id"]
            result = {"dir_token": token, "thread_id": created["id"], "display_name": registration.spec.name}
            def save(db):
                require(self.registration(db, owner, provider) is registration, "PLUGIN_DISABLED", "Provider changed")
                db.execute("""INSERT INTO hosted_provider_projections(dir_token,owner_peer_id,remote_project_id,
                    remote_session_id,remote_board_id,remote_consumer_id,provider,thread_id,managed_dir,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""", (token, owner, params["project_id"], params["session_id"],
                    params["board_id"], new_id("provider"), provider, created["id"], str(path), now_ms()))
                self.finish(db, owner, "provider.project", key, result)
            await self.store.call(save, transaction=True)
            return result
        except BaseException:
            await self.retire(token)
            raise

    @staticmethod
    def finish(db, owner, op, key, result):
        db.execute("UPDATE peer_receipts SET status='done',result_json=? WHERE peer_id=? AND op=? AND key=?",
                   (encode(result), owner, op, key))

    async def delete(self, owner, params, key):
        token = params["dir_token"]
        def begin(db):
            device(db, owner)
            existing = receipt(db, owner, "provider.delete", key, params)
            if existing:
                return None
            row = one(db, "SELECT * FROM hosted_provider_projections WHERE owner_peer_id=? AND dir_token=?", (owner, token))
            require(row, "NOT_FOUND", "Conversation unavailable")
            require(row["local_project_id"] is None, "PERMISSION_DENIED", "Project directories cannot be removed")
            db.execute("UPDATE hosted_provider_projections SET state='deleting' WHERE dir_token=?", (token,))
            return row
        row = await self.store.call(begin, transaction=True)
        result = {"status": "deleted"}
        if row:
            await self.retire(token)
            path = self.directory(token)
            require(str(path) == row["managed_dir"], "PROJECT_UNAVAILABLE", "Directory changed")
            if path.exists():
                await asyncio.to_thread(shutil.rmtree, path)
            def finish(db):
                db.execute("DELETE FROM hosted_provider_projections WHERE dir_token=? AND owner_peer_id=?", (token, owner))
                record(db, owner, "provider.delete", key, params, result)
            await self.store.call(finish, transaction=True)
        return result

    async def provider_wake_policy(self, dir_token: str, wake_scope: Literal["project_members", "paired_peers", "host_only"],
                                   excluded_peer_ids: list[str]):
        def write(db):
            db.execute("UPDATE hosted_provider_projections SET wake_scope=?,excluded_peer_ids_json=? WHERE dir_token=?",
                       (wake_scope, encode(excluded_peer_ids), dir_token))
            require(db.changes(), "NOT_FOUND", "Conversation unavailable")
        await self.store.call(write, transaction=True)
        return {"wake_scope": wake_scope, "excluded_peer_ids": excluded_peer_ids}

    @staticmethod
    def wake_allowed(db, row, origin):
        peer = device(db, origin, active=False)
        if peer and peer["state"] in {"blocked", "paused"} or origin in json.loads(row["excluded_peer_ids_json"]):
            return False
        return (row["wake_scope"] == "project_members" or origin == row["owner_peer_id"]
                or row["wake_scope"] == "paired_peers" and bool(peer and peer["state"] == "active"))

    async def dispatch(self, peer_id, operation, params, key):
        if operation == "mcp.call":
            return await self.proxy.dispatch(peer_id, params["dir_token"], params["operation"], params["params"])
        if operation == "provider.new":
            return await self.new_local(peer_id, params, key)
        if operation == "provider.project":
            return await self.create(peer_id, params, key)
        if operation == "provider.delete":
            check_fields(params, {"dir_token"})
            return await self.delete(peer_id, params, key)
        action = operation.removeprefix("provider.")
        require(action in FIELDS, "PERMISSION_DENIED", "Operation unavailable")
        check_fields(params, FIELDS[action] | {"dir_token"})
        token = params["dir_token"]
        def check(db):
            row = self.hosted(db, peer_id, token, action)
            if action == "wake":
                require(self.wake_allowed(db, row, params["origin_peer_id"]), "NOT_FOUND", "Member unavailable")
            return row
        row = await self.store.call(check)
        registration = self.host.providers.registry[row["provider"]]
        if row["local_project_id"]:
            require(action in READ | {"send", "stop", "answer", "join", "leave"}, "PERMISSION_DENIED", "Operation unavailable")
            worker = self.workers.get(token)
            require(worker and not worker.closed, "LOGIN_CHANGED", "Conversation unavailable")
        else:
            worker = self.worker(peer_id, token, registration, row["thread_id"])
        tid = row["thread_id"]
        if action in ("join", "leave"):
            require(row["local_project_id"], "PERMISSION_DENIED", "Use the project host for membership")
            async with worker.lock(tid):
                if action == "leave":
                    page = await worker.call("history", tid)
                    require(page.get("state") not in ("running", "waiting"), "PROVIDER_BUSY", "请先结束当前回合。")
                def membership(db):
                    current = check(db)
                    previous = receipt(db, peer_id, operation, key, params)
                    if previous:
                        return previous
                    providers = self.host.providers
                    scope = dict(project_id=row["local_project_id"], session_id=row["remote_session_id"],
                                 provider=row["provider"], thread_id=tid, login_id=current["route"])
                    if action == "join" and not current["member_id"]:
                        bound = providers.join_private(db, Join(**scope, key=key), worker, True)
                        db.execute("UPDATE hosted_provider_projections SET remote_consumer_id=? WHERE dir_token=?",
                                   (bound["consumer_id"], token))
                    elif action == "leave" and current["member_id"]:
                        self.host.members.leave_account(db, one(db, "SELECT * FROM external_members WHERE id=?",
                                                                 (current["member_id"],)))
                        chat_threads.private(db, Selection(**scope), providers.desktop, worker, tid, None)
                    result = {"joined": action == "join"}
                    record(db, peer_id, operation, key, params, result)
                    return result
                result = await self.store.call(membership, transaction=True)
                worker.member = (await self.store.call(check))["member_id"]
                self.host.notify()
                return result
        async with worker.lock(tid):
            if action in READ:
                if action != "history":
                    require("children" in registration.spec.capabilities, "PROVIDER_UNSUPPORTED", "Operation unavailable")
                query = {k: v for k, v in params.items() if k != "dir_token"}
                page = await worker.call(action, tid, **query)
                await self.store.call(check)
                if action == "history":
                    return dict(public_history(page), joined=bool(row["member_id"])) if row["local_project_id"] else public_history(page)
                return public_children(action, page)
            if action == "wake":
                previous = await self.store.call(lambda db: receipt(db, peer_id, operation, key, params))
                if previous:
                    return previous
                try:
                    await worker.call("prepare", tid)
                except RuntimeFault as error:
                    if error.code == "PROVIDER_BUSY":
                        return {"status": "busy"}
                    if error.code == "PROVIDER_EXTERNAL_CONTROL":
                        return {"status": "WAKE_EXTERNAL"}
                    raise
            def start(db):
                check(db)
                existing = receipt(db, peer_id, operation, key, params)
                if not existing:
                    record(db, peer_id, operation, key, params, None)
                return existing
            previous = await self.store.call(start, transaction=True)
            if previous:
                return previous
            if action == "logout":
                await self.retire(token)
            elif action == "answer":
                form = pending_form(await worker.call("history", tid))
                require(form and params["request_id"] == form["id"], "PERMISSION_DENIED", "Owner approval required")
                await self.store.call(check)
                await worker.call("approve", tid, request_id=form["id"], answers=params["answers"], allow=True, session=False)
            elif action in ("wake", "send"):
                if action == "send":
                    await worker.call("prepare", tid)
                await self.store.call(check)
                if action == "wake":
                    message = params["message"]
                    check_fields(message, {"id", "session_id", "project_id", "board_id", "reply_to", "content", "sender"})
                    require(all(message[k] == row["remote_" + k] for k in ("session_id", "project_id", "board_id")),
                            "PERMISSION_DENIED", "Group changed")
                    await worker.call("wake", tid, message=dict(message, consumer_id=row["remote_consumer_id"]))
                else:
                    require(isinstance(params["text"], str) and 0 < len(params["text"].strip()) <= 65536,
                            "INVALID_REQUEST", "Message unavailable")
                    await worker.call("send", tid, text=params["text"])
            else:
                await worker.call(action, tid)
            result = {"status": "delivered" if action in ("wake", "send") else "accepted"}
            def finish(db):
                if action in ("logout", "resume"):
                    db.execute("UPDATE hosted_provider_projections SET state=? WHERE dir_token=? AND state!='deleting'",
                               ("signed_out" if action == "logout" else "active", token))
                self.finish(db, peer_id, operation, key, result)
            await self.store.call(finish, transaction=True)
            return result
