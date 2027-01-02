"""Provider sessions with separate project authority and local CLI ownership."""

import asyncio
import json
import platform
import secrets
import shutil
from typing import Literal

from oea.collaboration import chat_threads, provider_accounts
from oea.collaboration.providers import New, Join, Selection, CreateAccount, directory
from oea.contracts.errors import RuntimeFault, require
from oea.collaboration.wakes import WakeGate, unread
from oea.peer.mcp_proxy import Proxy
from oea.peer.provider_work import ProviderWork
from oea.peer import provider_assets, provider_session
from oea.peer.server import check_fields, fingerprint, receipt, record
from oea.peer.store import allowed_projects, can_use_provider, device, is_owner, project
from oea.plugins.providers import catalog, compatibility
from oea.plugins.providers.client import Client
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows


Action = Literal["join", "leave", "history", "children", "child_history", "send", "stop", "resume", "logout", "answer", "delete", "controls", "configure", "update_workspace"]
READ = {"children", "child_history", "history", "controls"}
FIELDS = {"join": set(), "leave": set(), "children": {"parent_id", "cursor"}, "child_history": {"child_id", "cursor"},
          "history": {"cursor"}, "send": {"text", "image_ids"}, "controls": set(),
          "configure": {"changes", "expected_revision"}, "stop": set(), "resume": set(),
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
        self.work = ProviderWork(self)
        self.host.registry.register("peers.provider_workspace", self.provider_workspace, read_only=True)
        self.host.registry.register("peers.provider_compatibility", self.provider_compatibility, read_only=True)
        for name in ("project_provider", "projected_providers", "provider_action", "provider_wake_policy",
                     "hosted_providers", "provider_decide"):
            self.host.registry.register("peers." + name, getattr(self, name), read_only=name in {"projected_providers", "hosted_providers"})

    def supported(self, provider):
        plugin = self.host.providers.registry.get(provider)
        return bool(plugin and plugin.projectable)

    async def provider_compatibility(self, provider_id: str | None = None, target_build: str | None = None,
                                     replace_adapter: bool = False):
        """Compare saved remote conversations with a proposed native build or adapter replacement."""
        require(target_build is None or provider_id and target_build.strip() and len(target_build) <= 256,
                "INVALID_REQUEST", "Select a program and its target build")
        require(not replace_adapter or provider_id, "INVALID_REQUEST", "Select a program to update")
        registry = self.host.providers.registry
        pins = await self.store.call(lambda db: compatibility.bindings(db, provider_id))
        items = []
        for pin in pins:
            entry = registry.get(pin["provider"])
            reason = compatibility.assess(pin, entry.adapter_revision if entry else None,
                catalog.workspace_build(entry) if entry else None, target_build=target_build,
                replace_adapter=replace_adapter)
            items.append(dict(provider_id=pin["provider"], name=entry.spec.name if entry else pin["provider"],
                              build=pin["build"], count=pin["total"], reason=reason))
        entry = registry.get(provider_id)
        builds = catalog.workspace_build(entry) if entry else None
        return {"items": items, "affected": sum(item["count"] for item in items if item["reason"]),
                "supported_builds": builds if isinstance(builds, list) else [builds] if builds else []}

    async def provider_workspace(self, project_id: str, link_id: str | None = None):
        """List eligible project resources without exposing launch settings or credentials."""
        def read(db):
            link = None
            if link_id is not None:
                link = one(db, "SELECT * FROM remote_provider_links WHERE id=? AND local_project_id=?", (link_id, project_id))
                require(link and link["workspace_json"], "NOT_FOUND", "Conversation unavailable")
                self.local_group(db, project_id, link["local_session_id"])
                device(db, link["remote_peer_id"])
            return provider_assets.choices(self.host, db, project_id, link)
        return await self.store.call(read)

    @staticmethod
    def settings_allowed(db, provider):
        row = one(db, """SELECT allow_settings FROM provider_share_policies
                      WHERE provider_id IN (?, '*') ORDER BY provider_id='*' LIMIT 1""", (provider,))
        return bool(row and row["allow_settings"])

    def advertise(self, db, provider):
        entry = self.host.providers.registry[provider]
        build = catalog.workspace_build(entry)
        available = bool(build and catalog.command(entry.spec) is not None)
        return {"provider_id": provider, "name": entry.spec.name, "workspace_protocol": 1 if build else None,
                "adapter_revision": entry.adapter_revision,
                "targets": entry.spec.workspace.targets if build else [],
                "disabled": entry.spec.workspace.disabled if build else [],
                "capabilities": [cap for cap in entry.spec.capabilities if cap in {"children", "stop", "images", "controls"}],
                "allow_settings": self.settings_allowed(db, provider),
                "available": available, "reason": None if available else "missing" if build else "unsupported"}

    @staticmethod
    def remote_entry(peer_id, item):
        if item.get("workspace_protocol") != 1:
            return dict(item, peer_id=peer_id, available=False, workspace_protocol=None,
                        reason=item.get("reason") or "upgrade_required")
        if platform.system() not in item.get("targets", ()):
            return dict(item, peer_id=peer_id, available=False, reason="unsupported")
        return dict(item, peer_id=peer_id, shared_capabilities=item.get("capabilities", []),
                    capabilities=[cap for cap in item.get("capabilities", [])
                                                       if cap not in item.get("disabled", [])])

    def managed_write(self, worker):
        return (self.host.tools.providers["exec_command"].commands_enabled
                and worker.directory == self.directory(worker.worker)
                and self.host.providers.registry.get(worker.provider) is worker.registration)

    def guard_native(self, operation, thread):
        if operation in {"peers.projected_mcp", "peers.projected_workspace"}:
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
                    if error.code not in {"NOT_FOUND", "PERMISSION_DENIED", "LOGIN_CHANGED", "SESSION_ARCHIVED", "PROVIDER_UNSUPPORTED"}:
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
                if worker.work_turn:
                    self.service.network.task(self.service.connections[worker.project].call(
                        "provider.work_interrupt", {"dir_token": token, "turn_id": worker.work_turn}))
                self.service.network.task(self.service.connections[worker.project].call(
                    "control.changed", {"closed_token": token}))
            await worker.close()

    async def connection_lost(self, owner):
        # Only stop active two-computer writers. Idle native conversations and
        # work belonging to other devices keep their existing sessions.
        active = [token for token, worker in self.workers.items()
                  if worker.project == owner and worker.workspace and worker.work_turn]
        await asyncio.gather(*(self.retire(token) for token in active))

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
                h.local_project_id IS NULL AND h.workspace_json IS NOT NULL AS workspace_bound,
                p.display_name,h.provider,h.state,h.wake_scope,h.excluded_peer_ids_json FROM hosted_provider_projections h
                JOIN peers p ON p.peer_id=h.owner_peer_id WHERE h.local_project_id IS NULL OR EXISTS
                (SELECT 1 FROM chat_threads WHERE worker=h.dir_token) ORDER BY h.created_at""")
        entries = await self.store.call(read)
        for item in entries:
            entry = self.host.providers.registry.get(item["provider"])
            item["workspace_bound"] = bool(item["workspace_bound"])
            item["tool_name"] = entry.spec.name if entry else item["provider"]
            item["excluded_peer_ids"] = json.loads(item.pop("excluded_peer_ids_json"))
            item["pending"] = None
            worker = self.workers.get(item["dir_token"])
            if (worker and worker.thread_id and not worker.preparation and not worker.closed
                    and worker.registration is entry and worker.rpc and not worker.rpc.reader.done()):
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
        return current, self.local_group(db, project_id, session_id, write=write)

    def local_group(self, db, project_id, session_id, *, write=True):
        session = self.host.members.scope(db, session_id, project_id)
        require(not session["archived"] or not write and session["archived"] == 1,
                "SESSION_ARCHIVED", "Group unavailable")
        board = one(db, "SELECT id FROM boards WHERE session_id=? AND scope='session'", (session_id,))
        require(board, "NOT_FOUND", "Group unavailable")
        return board["id"]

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

    def remote_tool(self, peer_id, provider):
        conn = self.service.connections.get(peer_id)
        item = next((p for p in getattr(conn, "providers", []) if p["provider_id"] == provider), None)
        if not item:
            return {"available": False, "reason": "offline" if not conn else "missing"}
        return self.remote_entry(peer_id, item)

    def summary(self, link):
        tool = self.remote_tool(link["remote_peer_id"], link["remote_provider"])
        workspace = json.loads(link["workspace_json"]) if link["workspace_json"] else None
        changed = bool(workspace and tool["available"]
                       and workspace.get("adapter_revision") != tool.get("adapter_revision"))
        available = bool(workspace and tool["available"] and not changed and link["state"] == "active")
        return {"id": link["id"], "project_id": link["local_project_id"], "session_id": link["local_session_id"],
                "peer_id": link["remote_peer_id"], "provider_id": link["remote_provider"],
                "display_name": link.get("device_name") or link["display_name"], "tool_name": link["display_name"],
                "state": link["state"], "joined": bool(link.get("joined")), "created_at": link["created_at"],
                "workspace": workspace["selection"] if workspace else None, "workspace_protocol": 1 if workspace else None,
                "handoff": self.service.handoffs.controller(link["id"]),
                "available": available, "online": available, "capabilities": tool.get("capabilities", []),
                "disabled": tool.get("disabled", []),
                "allow_settings": tool.get("allow_settings", False),
                "reason": "upgrade_required" if not workspace else "incompatible" if changed
                else "signed_out" if link["state"] == "signed_out"
                else tool.get("reason")}

    async def projected_providers(self, project_id: str, session_id: str):
        def read(db):
            self.host.members.scope(db, session_id, project_id)
            return rows(db, """SELECT l.*, (SELECT display_name FROM peers WHERE peer_id=l.remote_peer_id) device_name,
                EXISTS(SELECT 1 FROM remote_session_members m
                WHERE m.peer_id=l.remote_peer_id AND m.session_id=l.local_session_id AND m.member_kind='remote_provider'
                AND m.remote_ref_id=l.remote_dir_token AND m.left_at IS NULL) AS joined
                FROM remote_provider_links l WHERE local_project_id=? AND local_session_id=? ORDER BY created_at""", (project_id, session_id))
        return {"items": [self.summary(row) for row in await self.store.call(read)]}

    def history_view(self, link, page):
        current = self.summary(link)
        return dict(page, joined=current["joined"], projection=current)

    async def saved_history(self, lookup, cursor, reason=None):
        def read(db):
            link = lookup(db)
            saved = one(db, "SELECT page_json FROM provider_history_pages WHERE link_id=? AND cursor=?",
                        (link["id"], encode(cursor)))
            if not saved:
                return None
            page = self.history_view(link, dict(json.loads(saved["page_json"]), offline=True,
                                                read_only=True, pending=[], live="", waiting_for_owner=False))
            if reason:
                page["projection"].update(online=False, available=False, reason=reason)
            return page
        return await self.store.call(read)

    async def project_provider(self, peer_id: str, provider_id: str, project_id: str, session_id: str, idempotency_key: str,
                               private: bool = True, workspace: dict | None = None):
        """Open a provider using this project's environment. Project sharing is independent."""
        tool = self.remote_tool(peer_id, provider_id)
        require(tool["available"], "PROVIDER_UNSUPPORTED",
                "The running computer has no compatible workspace adapter")
        require(not any((workspace or {}).get(k) for k in tool.get("disabled", []) if k in {"network", "commands"}),
                "PROVIDER_UNSUPPORTED", "This program cannot use the selected workspace capability")
        identity, board, binding, env = await self.store.call(lambda db: self.work.prepare(
            db, project_id, session_id, peer_id, workspace or {}, idempotency_key))
        params = {"project_id": project_id, "session_id": session_id, "provider_id": provider_id,
                  "board_id": board, "private": private, "workspace_protocol": 1,
                  "environment": provider_assets.description(env, binding), "binding": fingerprint(binding)}
        params["environment"]["catalog_revision"] = provider_assets.catalog_revision(binding)
        if binding["assets"]["mcp_servers"] or binding["assets"]["skills"]:
            params["environment"]["project_catalog"] = True
        await self.store.call(lambda db: self.work.reserve(db, peer_id, idempotency_key, params, identity, binding),
                              transaction=True)
        try:
            result = await self.service.request(peer_id, "provider.project", params, idempotency_key)
        finally:
            await self.work.suspend(peer_id, idempotency_key)
        token, tid = result["dir_token"], result["thread_id"]

        def save(db):
            self.local_group(db, project_id, session_id)
            name = device(db, peer_id)["display_name"]
            require(provider_assets.bind(self.host, db, project_id, workspace or {}) == binding,
                    "REVISION_CONFLICT", "Project environment changed")
            db.execute("""UPDATE peer_receipts SET status='done',result_json=? WHERE peer_id=?
                       AND op='link.prepare' AND key=? AND project_id=?""",
                       (encode({"ready": True, "id": identity}), peer_id, idempotency_key, project_id))
            require(db.changes(), "NOT_FOUND", "The original project is no longer available")
            prior = one(db, "SELECT * FROM remote_provider_links WHERE remote_peer_id=? AND remote_dir_token=?",
                        (peer_id, token))
            if prior:
                require((prior["local_project_id"], prior["local_session_id"], prior["remote_provider"],
                         prior["remote_thread_id"]) == (project_id, session_id, provider_id, tid),
                        "IDEMPOTENCY_CONFLICT", "Projection changed")
                prior["joined"] = bool(one(db, """SELECT 1 FROM remote_session_members WHERE peer_id=?
                    AND session_id=? AND remote_ref_id=? AND member_kind='remote_provider' AND left_at IS NULL""",
                    (peer_id, session_id, token)))
                return dict(prior, device_name=name)
            link, stamp = identity, now_ms()
            binding["policy"] = provider_session.policy(result["policy"])
            binding["build"] = result["build"]
            binding["adapter_revision"] = result.get("adapter_revision")
            require(not one(db, "SELECT 1 FROM peer_receipts WHERE peer_id=? AND op=?", (peer_id, "link.delete." + link)),
                    "NOT_FOUND", "Conversation was deleted")
            db.execute("""INSERT INTO remote_provider_links(id,local_project_id,local_session_id,remote_peer_id,
                       remote_provider,remote_thread_id,remote_dir_token,display_name,state,created_at,workspace_json)
                       VALUES(?,?,?,?,?,?,?,?,'active',?,?)""", (link, project_id, session_id, peer_id,
                       provider_id, tid, token, result["display_name"], stamp, encode(binding)))
            saved = one(db, "SELECT * FROM remote_provider_links WHERE id=?", (link,))
            if not private:
                self.membership(db, saved, True)
            else:
                event(db, "provider.changed", project_id=project_id, session_id=session_id, data={"provider": provider_id})
            return dict(saved, joined=not private, device_name=name)
        link = await self.store.call(save, transaction=True)
        self.host.notify()
        self.service.chat.changed(session_id)
        return self.summary(link)

    async def provider_action(self, link_id: str, action: Action, params: dict | None = None,
                              idempotency_key: str | None = None):
        return await self.service.handoffs.local(link_id, action, params, idempotency_key)

    async def _provider_action(self, link_id, action, params=None, idempotency_key=None, *, request=None):
        request = request or self.service.request
        params = {} if params is None else params
        # Workspace grants are local project decisions. Never add them to the peer operation table.
        updating = action == "update_workspace"
        require(updating or action in FIELDS and action != "wake", "PERMISSION_DENIED", "Operation unavailable")
        check_fields(params, {"workspace", "expected_revision"} if updating else FIELDS[action])
        if action == "delete":
            return await self.remove(link_id, idempotency_key)
        def lookup(db):
            link = one(db, """SELECT l.*, (SELECT display_name FROM peers WHERE peer_id=l.remote_peer_id) device_name,
                EXISTS(SELECT 1 FROM remote_session_members m
                WHERE m.peer_id=l.remote_peer_id AND m.session_id=l.local_session_id AND m.member_kind='remote_provider'
                AND m.remote_ref_id=l.remote_dir_token AND m.left_at IS NULL) AS joined
                FROM remote_provider_links l WHERE id=?""", (link_id,))
            require(link, "NOT_FOUND", "Conversation unavailable")
            self.local_group(db, link["local_project_id"], link["local_session_id"], write=action not in READ)
            if action != "history":
                require(link["workspace_json"], "PROVIDER_UNSUPPORTED", "Start a new workspace conversation")
                require(link["state"] == "active" or action == "resume" or updating, "NOT_FOUND", "Conversation signed out")
                device(db, link["remote_peer_id"])
            return link
        if updating:
            return await self.work.update(lookup, params, idempotency_key)
        if action in ("join", "leave"):
            if action == "leave":
                link = await self.store.call(lookup)
                page = await request(link["remote_peer_id"], "provider.history", {"dir_token": link["remote_dir_token"]})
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
        peer, token = link["remote_peer_id"], link["remote_dir_token"]
        if action == "history" and not self.summary(link)["available"]:
            saved = await self.saved_history(lookup, params.get("cursor"))
            if not saved and self.summary(link)["reason"] == "incompatible":
                raise RuntimeFault("PROVIDER_CHANGED", "Restore the original client and adapter or start a new conversation")
            require(saved, "NOT_FOUND", "No saved history for this page")
            return saved
        payload = dict(params, dir_token=token)
        if action == "send":
            require(self.remote_tool(peer, link["remote_provider"])["available"], "PEER_OFFLINE", "Program unavailable")
            policy = await self.store.call(lambda db: self.work.begin(db, link, idempotency_key, params), transaction=True)
            if policy is None:
                # A closed turn must never reopen a writer or submit a second generation.
                return await request(peer, "provider.delivery", payload, idempotency_key)
            payload["work_policy"] = policy
        if action in {"stop", "logout"}:
            await self.work.finish(peer, token)
            if action == "logout":
                await self.host.mcp.close_workspace(link["local_project_id"], link_id)
        if action == "resume":
            resume = {"project_id": link["local_project_id"], "session_id": link["local_session_id"],
                      "provider_id": link["remote_provider"], "dir_token": token}
            await self.store.call(lambda db: self.work.reserve(db, peer, idempotency_key, resume,
                                  link_id, json.loads(link["workspace_json"])), transaction=True)
        connection = self.service.connections.get(peer)
        try:
            with self.work.discovery_scope(peer, token, action):
                result = await request(peer, "provider." + action, payload, idempotency_key)
        except RuntimeFault as error:
            if action == "history":
                # The peer can be online while the original login, executable
                # or connection is unavailable. Keep only already synced pages.
                reason = {"PEER_OFFLINE": "offline", "PROVIDER_DISCONNECTED": "offline",
                          "PROVIDER_MISSING": "missing", "PLUGIN_DISABLED": "missing",
                          "LOGIN_CHANGED": "login_required", "PROVIDER_LOGIN": "login_required",
                          "PROVIDER_UNSUPPORTED": "incompatible", "PROVIDER_CHANGED": "incompatible"}.get(error.code)
                if reason:
                    saved = await self.saved_history(lookup, params.get("cursor"), reason)
                    if saved:
                        return saved
            if action == "send":
                if error.code == "UNCERTAIN" and connection and self.service.connections.get(peer) is connection:
                    try:
                        return await request(peer, "provider.delivery", dict(params, dir_token=token), idempotency_key)
                    except RuntimeFault as lookup_error:
                        await self.work.finish(peer, token, idempotency_key, state="uncertain")
                        if lookup_error.code not in {"PEER_OFFLINE", "UNCERTAIN"}:
                            raise
                        raise error from lookup_error
                await self.work.finish(peer, token, idempotency_key, state="uncertain")
            raise
        finally:
            if action == "resume":
                await self.work.suspend(peer, idempotency_key)
        if action == "send":
            await self.check_submission(link_id, idempotency_key, result)
            if result["status"] == "settings_changed":
                raise RuntimeFault("REVISION_CONFLICT", "Review the updated conversation settings before sending")
            if result["status"] == "busy":
                raise RuntimeFault("PROVIDER_BUSY", "Wait for the active turn")
        if action in {"controls", "configure"}:
            policy = provider_session.policy(result.pop("policy"))
            def update(db):
                current = lookup(db)
                binding = json.loads(current["workspace_json"])
                if result["revision"] >= binding.get("settings_revision", 0):
                    binding.update(policy=policy, settings_revision=result["revision"])
                    db.execute("UPDATE remote_provider_links SET workspace_json=? WHERE id=?", (encode(binding), link_id))
            await self.store.call(update, transaction=True)
        if action in ("logout", "resume"):
            await self.store.call(lambda db: db.execute("UPDATE remote_provider_links SET state=? WHERE id=?",
                ("signed_out" if action == "logout" else "active", link_id)))
            self.service.notify()
        else:
            current = await self.store.call(lookup)
            if action == "history":
                result = self.history_view(current, result)
                if not result.get("live"):
                    await self.store.call(lambda db: db.execute("""INSERT OR REPLACE INTO provider_history_pages
                        SELECT id,?,? FROM remote_provider_links WHERE id=?""",
                        (encode(params.get("cursor")), encode(dict(result, pending=[], waiting_for_owner=False)), link_id)))
        return result

    async def check_submission(self, link_id, key, result):
        """Only an explicit pre-send refusal permits another attempt with this key."""
        if result["status"] in {"busy", "WAKE_EXTERNAL", "settings_changed"}:
            await self.work.not_started(link_id, key)
        if result["status"] == "settings_changed":
            await self._provider_action(link_id, "controls")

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
                payload = {"dir_token": token, "origin_peer_id": origin_peer_id, "message": message}
                def begin(db):
                    link = one(db, "SELECT * FROM remote_provider_links WHERE id=?", (scope["link_id"],))
                    require(link and link["workspace_json"], "NOT_FOUND", "Conversation unavailable")
                    return self.work.begin(db, link, key, payload)
                policy = await self.store.call(begin, transaction=True)
                if policy is None:
                    return (await connection.call("provider.delivery", payload, key))["status"]
                try:
                    result = await connection.call("provider.wake", dict(payload, work_policy=policy), key)
                except RuntimeFault:
                    await self.work.finish(peer_id, token, key, state="uncertain")
                    raise
                await self.check_submission(scope["link_id"], key, result)
                return "NOT_DELIVERED" if result["status"] == "settings_changed" else result["status"]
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
            if link["workspace_json"]:
                db.execute("""INSERT INTO peer_pending_cleanups(id,peer_id,kind,target_json,idempotency_key,created_at)
                           VALUES(?,?,'provider_dir',?,?,?)""", (link_id, peer_id, encode({"dir_token": token}), key, now_ms()))
            else:
                db.execute("UPDATE peer_receipts SET status='done' WHERE peer_id=? AND op=? AND key=?", (peer_id, op, key))
            db.execute("UPDATE remote_session_members SET left_at=? WHERE peer_id=? AND remote_ref_id=? AND member_kind='remote_provider'",
                       (now_ms(), peer_id, token))
            db.execute("DELETE FROM remote_provider_links WHERE id=?", (link_id,))
            return {"peer_id": peer_id}
        link = await self.store.call(lambda db: one(db, "SELECT * FROM remote_provider_links WHERE id=?", (link_id,)))
        if link:
            await self.work.finish(link["remote_peer_id"], link["remote_dir_token"])
        pending = await self.store.call(unlink, transaction=True)
        if link:
            await self.host.mcp.close_workspace(link["local_project_id"], link_id)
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
        registration = self.registration(db, owner, row["provider"])
        if not row["local_project_id"]:
            require(row["workspace_json"], "PROVIDER_UNSUPPORTED", "Start a new workspace conversation")
            binding = json.loads(row["workspace_json"])
            require(catalog.accepts_build(catalog.workspace_build(registration), binding["build"])
                    and binding["revision"] == registration.adapter_revision, "PROVIDER_UNSUPPORTED", "Adapter changed")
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
                if event.get("kind") == "provider.transcript" and event["thread_id"] == worker.thread_id:
                    # Only clients without native display replay emit these messages.
                    items = public_history(self.host.redact(event))["items"]
                    def save(db):
                        db.executemany("""INSERT INTO projection_messages(dir_token,item_json)
                            SELECT dir_token,? FROM hosted_provider_projections
                            WHERE dir_token=? AND owner_peer_id=? AND thread_id=? AND state='active'""",
                            ((encode(item), token, owner, worker.thread_id) for item in items))
                    await self.store.call(save, transaction=True)
                if event.get("kind") == "provider.usage":
                    await self.host.usage.capture(event)
                if event.get("kind") == "provider":
                    self.service.notify()
                    disconnected = event.get("worker_disconnected")
                    turn = None
                    if (event.get("turn_idle") or disconnected) and event.get("thread_id") == worker.thread_id:
                        turn, worker.work_turn = worker.work_turn, None
                        worker.group_message = None
                    if owner in self.service.connections:
                        if turn:
                            self.service.network.task(self.service.connections[owner].call(
                                "provider.work_interrupt" if disconnected else "provider.work_finish",
                                {"dir_token": token, "turn_id": turn}))
                        change = {"ready_token": token} if event.get("turn_idle") else {}
                        if disconnected:
                            change = {"closed_token": token}
                        change["projection_token"] = token
                        self.service.network.task(self.service.connections[owner].call("control.changed", change))
                    if disconnected and worker.workspace and self.workers.get(token) is worker:
                        # The reader that detected EOF cannot wait for its own shutdown.
                        self.workers.pop(token)
                        self.routes.pop(worker.projection, None)
                        self.service.network.task(worker.close())
            worker = Client(registration, (owner, token, self.directory(token)), emit, self, token, projection=route)
            worker.thread_id = thread_id
            self.workers[token] = worker
            self.routes[route] = worker, owner
        worker = self.workers[token]
        require(worker.registration is registration and worker.project == owner and not worker.closed,
                "PLUGIN_DISABLED", "Provider changed")
        return worker

    async def workspace_call(self, worker, turn, params):
        if params.get("action") == "group_reply":
            from oea.plugins.providers import group_reply
            return await group_reply.invoke(self, worker, turn, params["arguments"])
        return await provider_session.work_call(self, worker, turn, params)

    async def attach_existing(self, worker, check, action, key, revision):
        """Restore a verified writer on its original native thread, under the writer lock."""
        row = await self.store.call(check)
        binding = json.loads(row["workspace_json"])
        if action == "resume":
            worker.preparation = key
        elif action in {"send", "wake"}:
            worker.preparing_turn = key
        try:
            mode = await provider_session.attach(worker, binding, restoring=True, revision=revision)
            if mode == "resumed":
                last = await self.store.call(lambda db: one(db,
                    "SELECT max(position) AS last FROM projection_messages WHERE dir_token=?", (worker.worker,))["last"])
                if last:
                    worker.backlog = worker.worker, last
                if action != "resume":
                    await worker.call("resume", worker.thread_id)
            def save(db):
                current = check(db)
                require(current["workspace_json"] == row["workspace_json"], "REVISION_CONFLICT", "Conversation changed")
                encoded = encode(binding)
                if encoded != row["workspace_json"]:
                    db.execute("UPDATE hosted_provider_projections SET workspace_json=? WHERE dir_token=?",
                               (encoded, worker.worker))
            await self.store.call(save, transaction=True)
            return mode
        except BaseException:
            if self.workers.get(worker.worker) is worker:
                await self.retire(worker.worker)
            raise
        finally:
            worker.preparing_turn = None

    async def create(self, owner, params, key):
        require(params.get("workspace_protocol") == 1 and isinstance(params.get("environment"), dict),
                "PROVIDER_UNSUPPORTED", "Upgrade both computers to use the project environment")
        check_fields(params, {"provider_id", "project_id", "session_id", "board_id", "private",
                              "workspace_protocol", "environment", "binding"})
        provider = params["provider_id"]
        def begin(db):
            require(device(db, owner)["kind"] == "desktop", "NOT_FOUND", "Provider unavailable")
            registration = self.registration(db, owner, provider)
            require(catalog.workspace_build(registration), "PROVIDER_UNSUPPORTED", "No compatible workspace adapter")
            require(params["environment"].get("os") in registration.spec.workspace.targets,
                    "PROVIDER_UNSUPPORTED", "The project platform is not supported")
            for field in registration.spec.workspace.disabled:
                if field in {"network", "commands"}:
                    require(params["environment"].get(field) == ("deny" if field == "network" else False),
                            "PROVIDER_UNSUPPORTED", "Unsupported work capability")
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
        creating = False
        try:
            worker.preparation = key
            binding = {"environment": params["environment"], "binding": params["binding"],
                       "revision": registration.adapter_revision, "build": catalog.workspace_build(registration)}
            await provider_session.attach(worker, binding)
            creating = True
            created = await worker.call("new")
            worker.preparation = None
            worker.thread_id = created["id"]
            if "controls" in registration.spec.capabilities:
                binding["policy"] = provider_session.policy(await worker.call("workspace_controls", created["id"]))
            result = {"dir_token": token, "thread_id": created["id"], "display_name": registration.spec.name,
                      "policy": binding["policy"], "build": binding["build"], "adapter_revision": registration.adapter_revision}
            def save(db):
                require(self.registration(db, owner, provider) is registration, "PLUGIN_DISABLED", "Provider changed")
                db.execute("""INSERT INTO hosted_provider_projections(dir_token,owner_peer_id,remote_project_id,
                    remote_session_id,remote_board_id,remote_consumer_id,provider,thread_id,managed_dir,created_at,workspace_json)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (token, owner, params["project_id"], params["session_id"],
                    params["board_id"], new_id("provider"), provider, created["id"], str(path), now_ms(), encode(binding)))
                self.finish(db, owner, "provider.project", key, result)
            await self.store.call(save, transaction=True)
            return result
        except BaseException:
            await self.retire(token)
            if not creating:
                # No native thread was requested. The same intent can be retried
                # after the program owner repairs an installation or login.
                await self.store.call(lambda db: db.execute("""DELETE FROM peer_receipts
                    WHERE peer_id=? AND op='provider.project' AND key=? AND status='started'""", (owner, key)))
                if path == self.directory(token) and path.is_dir():
                    await asyncio.to_thread(shutil.rmtree, path)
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
            require(row["local_project_id"] is None and row["workspace_json"],
                    "PERMISSION_DENIED", "Retained project directories cannot be removed")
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

    async def dispatch(self, peer_id, operation, params, key, *, controller=None):
        if operation.startswith("provider.work_"):
            return await self.work.dispatch(peer_id, operation.removeprefix("provider.work_"), params)
        if operation == "mcp.call":
            return await self.proxy.dispatch(peer_id, params["dir_token"], params["operation"], params["params"])
        if operation == "provider.new":
            return await self.new_local(peer_id, params, key)
        if operation == "provider.project":
            return await self.create(peer_id, params, key)
        if operation == "provider.delivery":
            submitted = "wake" if "message" in params else "send"
            check_fields(params, FIELDS[submitted] | {"dir_token"})
            def delivery(db):
                row = self.hosted(db, peer_id, params["dir_token"])
                if controller:
                    self.service.handoffs.check_program(db, row, controller)
                require(not row["local_project_id"], "PERMISSION_DENIED", "Project workspace required")
                return receipt(db, peer_id, "provider." + submitted, key, params)
            saved = await self.store.call(delivery)
            require(saved is not None, "UNCERTAIN", "No confirmed delivery")
            return saved
        if operation == "provider.delete":
            check_fields(params, {"dir_token"})
            return await self.delete(peer_id, params, key)
        action = operation.removeprefix("provider.")
        require(action in FIELDS, "PERMISSION_DENIED", "Operation unavailable")
        revision = None
        if action in {"send", "wake"}:
            # Transport metadata belongs to this attempt, never to the original
            # message identity. Delivery lookup must survive later settings changes.
            params = dict(params)
            expected_policy = params.pop("work_policy", None)
            if isinstance(expected_policy, dict):
                expected_policy = dict(expected_policy)
                revision = expected_policy.pop("catalog_revision", None)
        check_fields(params, FIELDS[action] | {"dir_token"})
        token = params["dir_token"]
        def check(db):
            row = self.hosted(db, peer_id, token, action)
            if controller:
                self.service.handoffs.check_program(db, row, controller)
            if action == "wake":
                require(self.wake_allowed(db, row, params["origin_peer_id"]), "NOT_FOUND", "Member unavailable")
                message = params["message"]
                check_fields(message, {"id", "session_id", "project_id", "board_id", "reply_to", "content", "sender"})
                require(key == fingerprint([token, message["id"]])[:32] and all(
                    message[k] == row["remote_" + k] for k in ("session_id", "project_id", "board_id")),
                    "PERMISSION_DENIED", "Group changed")
            return row
        row = await self.store.call(check)
        registration = self.host.providers.registry[row["provider"]]
        if row["local_project_id"]:
            require(action in (READ - {"controls"}) | {"send", "stop", "answer", "join", "leave"} and
                    not params.get("image_ids"), "PERMISSION_DENIED", "Operation unavailable")
            worker = self.workers.get(token)
            require(worker and not worker.closed, "LOGIN_CHANGED", "Conversation unavailable")
        else:
            if action == "stop" and token not in self.workers:
                previous = await self.store.call(lambda db: receipt(db, peer_id, operation, key, params))
                if previous:
                    return previous
                raise RuntimeFault("PROVIDER_INACTIVE", "No connected writer to stop")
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
            mode = None
            if action in {"send", "wake"}:
                previous = await self.store.call(lambda db: receipt(db, peer_id, operation, key, params))
                if previous:
                    return previous
                if not row["local_project_id"] and (worker.work_turn or tid in worker.active_turns):
                    return {"status": "busy"}
            if not row["local_project_id"] and action != "logout" and (
                    worker.workspace is None or revision and revision != worker.workspace.get("catalog_revision")):
                require(action != "stop", "PROVIDER_INACTIVE", "No connected writer to stop")
                mode = await self.attach_existing(worker, check, action, key, revision)
            if action in {"controls", "configure"}:
                require("controls" in registration.spec.capabilities, "PROVIDER_UNSUPPORTED", "Settings unavailable")
                if action == "controls":
                    return await provider_session.read_settings(self, worker, check)
                return await provider_session.configure(self, worker, check, params, peer_id, key)
            if action in READ:
                if action != "history":
                    require("children" in registration.spec.capabilities, "PROVIDER_UNSUPPORTED", "Operation unavailable")
                    require(row["local_project_id"] or "children" not in registration.spec.workspace.disabled,
                            "PROVIDER_UNSUPPORTED", "Child conversations unavailable")
                query = {k: v for k, v in params.items() if k != "dir_token"}
                cursor = query.get("cursor")
                saved = action == "history" and isinstance(cursor, str) and cursor.startswith("saved:")
                if saved:
                    require(worker.backlog, "INVALID_REQUEST", "History unavailable")
                    query["cursor"] = None
                page = await worker.call(action, tid, **query)
                def authorize(db):
                    check(db)
                    if action == "history" and worker.backlog and (saved or not page.get("cursor")):
                        chat_threads.older(db, page, worker.backlog, cursor if saved else None, projected=True)
                await self.store.call(authorize)
                if action == "history":
                    return dict(public_history(page), joined=bool(row["member_id"])) if row["local_project_id"] else public_history(page)
                return public_children(action, page)
            if action in {"wake", "send"}:
                if action == "send":
                    text = params.get("text", "")
                    require(isinstance(text, str) and len(text) <= 65536 and (text.strip() or params.get("image_ids")),
                            "INVALID_REQUEST", "Message unavailable")
                try:
                    await worker.call("prepare", tid)
                except RuntimeFault as error:
                    if not row["local_project_id"] and error.code == "PROVIDER_BUSY":
                        return {"status": "busy"}
                    if action == "wake" and error.code in {"PROVIDER_BUSY", "PROVIDER_EXTERNAL_CONTROL"}:
                        return {"status": "busy" if error.code == "PROVIDER_BUSY" else "WAKE_EXTERNAL"}
                    raise
                if not row["local_project_id"]:
                    # A dropped settings reply can leave the project enforcing an
                    # older policy, even when the native client and its own Host agree.
                    if "controls" in registration.spec.capabilities:
                        effective = provider_session.policy(await worker.call("workspace_controls", tid))
                        latest = await self.store.call(check)
                        if effective != json.loads(latest["workspace_json"])["policy"] or effective != expected_policy:
                            return {"status": "settings_changed"}
                    else:
                        require(expected_policy == json.loads(row["workspace_json"])["policy"],
                                "REVISION_CONFLICT", "Workspace policy changed")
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
                if not row["local_project_id"]:
                    worker.work_turn = key
                    worker.group_message = params.get("message") if action == "wake" else None
                try:
                    if action == "wake":
                        message = params["message"]
                        await worker.call("wake", tid, message=dict(message, consumer_id=row["remote_consumer_id"]))
                    else:
                        images = await provider_session.images(self, worker, key, params["image_ids"]) if params.get("image_ids") else []
                        await worker.call("send", tid, text=text, **({"images": images} if images else {}))
                except RuntimeFault:
                    # A rejected request may never emit an idle event. Keep an
                    # uncertain writer bound until the client reports its state.
                    if worker.work_turn == key and tid not in worker.active_turns:
                        worker.work_turn = worker.group_message = None
                    raise
            else:
                try:
                    await worker.call(action, tid)
                finally:
                    worker.preparation = None
            result = {"status": "delivered" if action in ("wake", "send") else "accepted"}
            if revision and mode:
                result["workspace_reload"] = mode
            def finish(db):
                if action in ("logout", "resume"):
                    db.execute("UPDATE hosted_provider_projections SET state=? WHERE dir_token=? AND state!='deleting'",
                               ("signed_out" if action == "logout" else "active", token))
                self.finish(db, peer_id, operation, key, result)
            await self.store.call(finish, transaction=True)
            return result
