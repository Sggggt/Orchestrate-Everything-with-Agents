"""Device management and shared control operations."""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from typing import Literal

from oea.contracts.errors import RuntimeFault, require
from oea.peer.access import AgentAccess, interaction_view, serialize_access
from oea.peer.store import (accessible, allowed_projects, can_use_provider, cancel_pending, device, project, retire,
                            revoke_projects, save_setting, setting, visible)
from oea.storage.persistence import encode, event, now_ms, one, rows


Scope = Literal["all_peers", "selected_peers", "exclude_peers"]
Visibility = Literal["private", "shared"]


def project_range(db, project_ids):
    if project_ids is None:
        return None
    found = {r["id"]: r["created_at"] for r in rows(
        db, "SELECT id,created_at FROM projects WHERE id IN (SELECT value FROM json_each(?))", (encode(project_ids),))}
    require(found and len(found) == len(project_ids), "INVALID_PROJECT", "Refresh the project list")
    return found


def public_device(row):
    data = {key: row[key] for key in ("peer_id", "display_name", "kind", "role", "state", "last_seen_at")}
    projects = allowed_projects(row)
    return dict(data, allowed_projects=list(projects) if projects is not None else None)


class Peers:
    def __init__(self, host):
        from oea.peer.inbox import Inbox
        from oea.peer.server import Server
        self.host, self.store = host, host.store
        self.network = self.offer = self.timer = self.inviting_mobile = None
        self.mobile, self.connections, self.pending, self.connecting = {}, {}, {}, {}
        self.paused = False
        self.epoch = secrets.token_hex(16)
        self.sequence = 0
        self.changed = asyncio.Event()
        self.inbox = Inbox(self)
        from oea.peer.outgoing import Outgoing
        self.outgoing = Outgoing(self)
        self.server = Server(self)
        from oea.peer.chat import PeerChat
        self.chat = PeerChat(self)
        from oea.peer.providers import Projections
        self.projections = Projections(self)
        from oea.peer.handoff import Handoffs
        self.handoffs = Handoffs(self)
        from oea.peer.remote_workspace import RemoteWorkspace
        self.workspace = RemoteWorkspace(self)
        for name in ("list", "invite", "cancel", "connect", "confirm", "update", "pause_all", "sharing", "set_sharing",
                     "provider_sharing", "set_provider_sharing", "catalog", "request"):
            host.registry.register("peers." + name, getattr(self, name),
                                   read_only=name in {"list", "catalog", "sharing", "provider_sharing"})
        for name in ("list", "resolve", "read", "send"):
            host.registry.register("inbox." + name, getattr(self.inbox, name), read_only=name == "list")

    def notify(self, *, phones=True):
        self.changed.set()
        self.changed = asyncio.Event()
        if phones and self.network and not self.network.closing:
            for link in tuple(self.mobile.values()):
                if link.active and link.spec.role == "owner" and link.projects is None:
                    self.network.task(link.emit({"kind": "peer_changed"}))

    def transport(self):
        if self.network is None:
            from oea.peer.transport import Network
            self.network = Network(self)
        return self.network

    async def open(self):
        def load(db):
            if self.network is None:
                db.execute("UPDATE peer_receipts SET status='uncertain' WHERE op='link.prepare' AND status='preparing'")
                db.execute("UPDATE provider_work_turns SET state='uncertain' WHERE state='active'")
                db.execute("""UPDATE remote_workspace_approvals SET status='cancelled',resolved_at=?
                              WHERE status='pending' AND json_extract(payload_json,'$.turn_id') IS NOT NULL""", (now_ms(),))
            db.execute("UPDATE peers SET state='revoked',inbound_token_digest=NULL WHERE remember=0 AND state='active'")
            return (setting(db, "paused", False), setting(db, "endpoint"),
                    rows(db, "SELECT * FROM peers WHERE state='active'"))
        self.paused, config, devices = await self.store.call(load, transaction=True)
        if not devices or self.paused:
            return
        from oea.web.mobile_iroh import Listen
        config = config or {}
        address = config.pop("address", None)
        await self.transport().start(Listen(**config), address)
        for row in devices:
            self.restore(row)

    def restore(self, row):
        if row["kind"] == "mobile":
            from oea.web.mobile import Link
            self.mobile[row["peer_id"]] = Link.restored(self.host, row)
        else:
            self.network.retry(row["peer_id"], immediate=True)

    async def close(self):
        await self.cancel()
        await self.workspace.sessions.close()
        await self.projections.close()
        links = tuple(self.mobile.values())
        for link in links:
            link.revoke(shutdown=True)
        await asyncio.gather(*(link.closing for link in links if link.closing))
        self.mobile.clear()
        if self.network:
            await self.network.close()
            self.network = None

    def online(self, peer_id):
        link = self.mobile.get(peer_id)
        return peer_id in self.connections or bool(link and link.active)

    async def list(self):
        devices = await self.store.call(lambda db: rows(db, "SELECT * FROM peers ORDER BY created_at"))
        def status(row):
            peer_id = row["peer_id"]
            conn, phone = self.connections.get(peer_id), self.mobile.get(peer_id)
            data = dict(public_device(row), online=self.online(peer_id))
            if conn:
                data["path"] = conn.path()
            elif phone and phone.active:
                data["path"] = phone.state().removeprefix("online-")
            elif self.network and peer_id in self.network.attempts:
                data["retry_attempt"] = self.network.attempts[peer_id]
            return data
        supported = [{"id": item["id"], "name": item["name"]} for item in self.host.providers.metadata()
                     if self.projections.supported(item["id"])]
        return {"items": [status(row) for row in devices], "supported_providers": supported,
                "paused": self.paused, "pending": [item for item, _ in self.pending.values()],
                "invitation": self.public_offer(), "connecting": list(self.connecting),
                "peer_id": str(self.network.endpoint.id()) if self.network and self.network.endpoint else None}

    def public_offer(self):
        if self.offer:
            return {k: self.offer[k] for k in ("invitation", "matrix", "kind", "code")}

    async def invite(self, kind: Literal["desktop", "mobile"], role: Literal["peer", "owner"] = "owner",
                     project_ids: list[str] | None = None, relay_mode: str = "default",
                     relay_urls: list[str] | None = None, remember: bool = True):
        from oea.web.mobile import Link, PairOptions, qr_matrix, PAIR_SECONDS
        from oea.web.mobile_iroh import invitation
        spec = PairOptions(relay_mode=relay_mode, relay_urls=relay_urls or [], remember=remember,
                           project_ids=project_ids, role=role if kind == "mobile" else "peer")
        projects = await self.store.call(lambda db: project_range(db, project_ids))
        endpoint = await self.transport().start(spec)
        require(not self.offer and not self.pending, "MOBILE_ACTIVE", "An invitation is already active")
        pin = f"{secrets.randbelow(1000000):06d}"
        value = invitation(spec, endpoint.addr(), pin)
        if kind == "desktop":
            value = "OEA5" + value[4:]
        self.offer = {"kind": kind, "invitation": value, "code": pin, "matrix": qr_matrix(value), "attempts": 0}
        loop = asyncio.get_running_loop()
        self.timer = loop.call_later(PAIR_SECONDS, self.clear_offer, self.offer)
        if kind == "mobile":
            link = self.inviting_mobile = Link(self.host, spec)
            link.projects, link.server, link.code = projects, endpoint, pin
            link.invitation, link.matrix, link.offer = value, self.offer["matrix"], self.offer
            link.expiry, link.timeout = self.timer.when(), self.timer
        self.notify()
        return self.public_offer()

    def clear_offer(self, offer):
        if not offer or self.offer is not offer:
            return
        self.timer.cancel()
        self.offer = None
        if self.inviting_mobile:
            self.inviting_mobile.expire()
            self.inviting_mobile = None
        self.notify()

    async def cancel(self):
        self.clear_offer(self.offer)
        for _, future in self.pending.values():
            if not future.done():
                future.set_result(None)
        self.pending.clear()
        self.notify()
        return {"cancelled": True}

    def attempt(self, offer):
        require(self.offer is offer and offer["attempts"] < 5, "PAIRING_UNAVAILABLE", "Invitation expired")
        offer["attempts"] += 1

    async def approval(self, offer, peer_id, name, kind):
        require(self.offer is offer and not self.paused, "PAIRING_UNAVAILABLE", "Invitation expired")
        request_id = secrets.token_hex(16)
        entry = {"request_id": request_id, "kind": kind, "peer_id": peer_id,
                 "display_name": (str(name or kind))[:80]}
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = entry, future
        self.timer.cancel()
        self.offer = None
        self.inviting_mobile = None
        self.notify()
        try:
            async with asyncio.timeout_at(self.timer.when()):
                label = await future
            require(label and not self.paused, "PERMISSION_DENIED", "Connection declined")
            return label
        finally:
            if self.pending.pop(request_id, None) is not None:
                self.notify()

    async def confirm(self, request_id: str, approve: bool, display_name: str = ""):
        require(request_id in self.pending, "NOT_FOUND", "Connection request expired")
        entry, future = self.pending[request_id]
        require(not future.done() and len(display_name) <= 80, "INVALID_REQUEST", "Refresh connection requests")
        del self.pending[request_id]
        future.set_result((display_name.strip() or entry["display_name"]) if approve else None)
        self.notify()
        return {"approved": approve}

    async def connect(self, invitation: str, display_name: str = ""):
        from oea.peer.transport import parse_invite
        spec, ticket, addr, pin = parse_invite(invitation)
        peer_id = str(addr.id())
        known = await self.store.call(lambda db: device(db, peer_id, active=False))
        require(not known or known["state"] == "revoked", "PAIRING_UNAVAILABLE", "Device unavailable")
        endpoint = await self.transport().start(spec)
        require(endpoint.id() != addr.id() and peer_id not in self.connecting and len(display_name) <= 80,
                "PAIRING_UNAVAILABLE", "Device unavailable")
        async def pair():
            try:
                await self.network.dial(addr, ticket, pin, display_name.strip())
            finally:
                self.connecting.pop(peer_id, None)
                self.notify()
        self.connecting[peer_id] = self.network.task(pair())
        self.notify()
        return {"status": "connecting", "peer_id": peer_id}

    async def pause_all(self, paused: bool):
        await self.store.call(lambda db: save_setting(db, "paused", paused))
        self.paused = paused
        if paused:
            await self.close()
        elif self.network is None:
            try:
                await self.open()
            except RuntimeFault as error:
                if error.code == "BIND_FAILED":
                    self.network = None
                    self.paused = True
                    await self.store.call(lambda db: save_setting(db, "paused", True))
                    self.notify()
                raise
        self.notify()
        return {"paused": self.paused}

    async def update(self, peer_id: str, action: Literal["rename", "pause", "connect", "block", "unblock", "revoke", "scope"],
                     display_name: str = "", role: Literal["owner", "peer"] | None = None, project_ids: list[str] | None = None):
        require(re.fullmatch("[0-9a-f]{64}", peer_id) and len(display_name) <= 80, "INVALID_REQUEST", "Invalid device")
        def write(db):
            row = device(db, peer_id, active=False)
            if action == "block" and not row:
                db.execute("""INSERT INTO peers(peer_id,kind,role,display_name,state,created_at)
                              VALUES(?,'desktop','peer',?,'blocked',?)""", (peer_id, display_name or peer_id[:8], now_ms()))
                row = device(db, peer_id, active=False)
            require(row, "NOT_FOUND", "Device unavailable")
            state = row["state"]
            if action == "rename":
                require(display_name.strip(), "INVALID_REQUEST", "Choose a name")
                db.execute("UPDATE peers SET display_name=? WHERE peer_id=?", (display_name.strip(), peer_id))
            elif action in {"block", "revoke", "unblock"}:
                require(action == "block" or (state == "blocked") == (action == "unblock"),
                        "INVALID_REQUEST", "Device status changed")
                retire(db, peer_id, "blocked" if action == "block" else "revoked")
            else:
                require(state in {"active", "paused"}, "PERMISSION_DENIED", "Pair the device first")
                if action == "scope":
                    require(row["kind"] == "mobile", "INVALID_REQUEST", "Select a phone")
                    projects = project_range(db, project_ids) if (role or row["role"]) == "owner" else None
                    db.execute("UPDATE peers SET role=?,allowed_projects_json=? WHERE peer_id=?",
                               (role or row["role"], encode(projects) if projects else None, peer_id))
                else:
                    db.execute("UPDATE peers SET state=? WHERE peer_id=?", ("paused" if action == "pause" else "active", peer_id))
            return device(db, peer_id, active=False)
        row = await self.store.call(write, transaction=True)
        if action != "rename":
            if action in {"block", "revoke"}:
                from oea.peer.store import PeerKeys
                keys = self.network.keys if self.network and self.network.keys else PeerKeys(self.host.root)
                if peer_id in keys.values:
                    keys.put(peer_id, None)
            if action in {"pause", "scope", "block", "revoke"}:
                await self.disconnect(peer_id, revoke=action in {"block", "revoke"})
                if row["kind"] == "desktop":
                    await self.publish()
            if action in {"scope", "connect"} and not self.paused and row["state"] == "active":
                if not self.network or not self.network.endpoint:
                    await self.open()
                else:
                    self.restore(row)
        self.notify()
        return public_device(row)

    async def disconnect(self, peer_id, *, revoke=False):
        self.host.usage.forget(peer_id)
        await self.projections.work.interrupt(peer_id)
        await self.workspace.stop(peer_id)
        await self.projections.revalidate()
        if self.network:
            retry = self.network.redial.pop(peer_id, None)
            self.network.attempts.pop(peer_id, None)
            if retry:
                retry.cancel()
        link = self.mobile.pop(peer_id, None)
        if link:
            link.revoke(shutdown=not revoke)
            await link.closing
        connection = self.connections.pop(peer_id, None)
        if connection:
            self.handoffs.disconnected(connection)
            try:
                if revoke:
                    async with asyncio.timeout(2):
                        await connection.call("control.revoked", {})
            except (RuntimeFault, TimeoutError):
                pass
            finally:
                connection.raw.close(0, b"")

    async def sharing(self, project_id: str):
        def read(db):
            row = one(db, "SELECT id AS project_id,visibility,share_scope,approval_required,revision,agent_access_json FROM projects WHERE id=?", (project_id,))
            require(row, "NOT_FOUND", "Project unavailable")
            row["approval_required"] = bool(row["approval_required"])
            row["agents"] = interaction_view(db, project_id, row.pop("agent_access_json"))
            row["peer_ids"] = [r["peer_id"] for r in rows(db, "SELECT peer_id FROM project_peer_rules WHERE project_id=?", (project_id,))]
            return row
        return await self.store.call(read, transaction="read")

    @staticmethod
    def rules(db, area, identity, scope, peer_ids):
        require(scope != "all_peers" or not peer_ids, "INVALID_REQUEST", "Choose a sharing scope")
        db.execute(f"DELETE FROM {area}_peer_rules WHERE {area}_id=?", (identity,))
        for peer_id in set(peer_ids):
            peer = device(db, peer_id, active=False)
            require(peer and peer["state"] in {"active", "paused"}, "NOT_FOUND", "Device unavailable")
            db.execute(f"INSERT INTO {area}_peer_rules({area}_id,peer_id,rule,created_at) VALUES(?,?,?,?)",
                       (identity, peer_id, "allow" if scope == "selected_peers" else "deny", now_ms()))

    async def set_sharing(self, project_id: str, visibility: Visibility, share_scope: Scope, peer_ids: list[str],
                          approval_required: bool, expected_revision: int,
                          agent_access: list[AgentAccess] | None = None):
        def write(db):
            grants = serialize_access(db, project_id, agent_access) if agent_access is not None else None
            db.execute("""UPDATE projects SET visibility=?,share_scope=?,approval_required=?,revision=revision+1,
                          agent_access_json=coalesce(?,agent_access_json) WHERE id=? AND revision=?""",
                       (visibility, share_scope, int(approval_required), grants, project_id, expected_revision))
            require(db.changes(), "REVISION_CONFLICT", "Project changed")
            self.rules(db, "project", project_id, share_scope, peer_ids)
            removed = []
            current = one(db, "SELECT * FROM projects WHERE id=?", (project_id,))
            for peer in rows(db, """SELECT d.*,r.rule FROM peers d LEFT JOIN project_peer_rules r
                               ON r.peer_id=d.peer_id AND r.project_id=? WHERE d.state IN ('active','paused')""", (project_id,)):
                if not accessible(dict(current, rule=peer["rule"]), dict(peer, state="active")):
                    cancel_pending(db, peer["peer_id"], project_id)
                    db.execute("""UPDATE remote_session_members AS m SET left_at=?
                               WHERE peer_id=? AND project_id=? AND left_at IS NULL
                               AND NOT (member_kind='remote_provider' AND EXISTS (
                                   SELECT 1 FROM remote_provider_links l WHERE l.remote_peer_id=m.peer_id
                                   AND l.remote_dir_token=m.remote_ref_id AND l.local_project_id=m.project_id
                                   AND l.local_session_id=m.session_id AND l.state='active' AND l.workspace_json IS NOT NULL))""",
                               (now_ms(), peer["peer_id"], project_id))
                    removed.append(peer["peer_id"])
            event(db, "project.updated", project_id=project_id)
            return removed
        removed = await self.store.call(write, transaction=True)
        for identity in removed:
            if conn := self.connections.get(identity):
                self.handoffs.watchers.pop(conn, None)
            await self.workspace.stop(identity, project_id)
        if removed:
            await self.projections.revalidate()
        self.host.notify()
        await self.publish()
        return await self.sharing(project_id)

    async def provider_sharing(self, provider_id: str):
        def read(db):
            row = one(db, "SELECT provider_id,visibility,share_scope,allow_settings FROM provider_share_policies WHERE provider_id=?", (provider_id,))
            if not row:
                return dict(provider_id=provider_id, visibility="private", share_scope="all_peers", peer_ids=[], inherited=True, allow_settings=False)
            row["allow_settings"] = bool(row["allow_settings"])
            row["peer_ids"] = [r["peer_id"] for r in rows(db, "SELECT peer_id FROM provider_peer_rules WHERE provider_id=?", (provider_id,))]
            return row
        return await self.store.call(read, transaction="read")

    async def set_provider_sharing(self, provider_id: str, visibility: Visibility, share_scope: Scope, peer_ids: list[str],
                                   allow_settings: bool = False):
        def write(db):
            require(visibility == "private" or provider_id == "*" or self.projections.supported(provider_id),
                    "PROVIDER_UNSUPPORTED", "This tool is only available locally")
            db.execute("INSERT OR REPLACE INTO provider_share_policies VALUES(?,?,?,?,?)",
                       (provider_id, visibility, share_scope, now_ms(), int(allow_settings)))
            self.rules(db, "provider", provider_id, share_scope, peer_ids)
        await self.store.call(write, transaction=True)
        await self.projections.revalidate()
        await self.publish()
        return await self.provider_sharing(provider_id)

    async def catalog(self):
        def read(db):
            items = rows(db, """SELECT r.remote_peer_id AS peer_id,p.display_name,r.remote_project_id AS project_id,r.name
                            FROM remote_projects r JOIN peers p ON p.peer_id=r.remote_peer_id""")
            for item in items:
                item["online"] = self.online(item["peer_id"])
            names = {r["peer_id"]: r["display_name"] for r in rows(db, "SELECT peer_id,display_name FROM peers WHERE state='active'")}
            providers = [dict(self.projections.remote_entry(key, p), display_name=names[key])
                         for key, conn in self.connections.items() if key in names for p in getattr(conn, "providers", [])]
            return {"items": items, "providers": providers}
        return await self.store.call(read)

    async def directory(self, peer_id):
        sequence = self.sequence
        def read(db):
            peer = device(db, peer_id)
            return {"items": [{"id": row["id"], "name": row["name"]} for row in visible(db, peer)],
                    "providers": [self.projections.advertise(db, p["id"])
                                  for p in self.host.providers.metadata()
                                  if self.projections.supported(p["id"]) and can_use_provider(db, peer, p["id"])],
                    "shares_usage": bool(one(db, "SELECT 1 FROM usage_peers WHERE peer_id=?", (peer_id,))),
                    "epoch": self.epoch, "seq": sequence}
        return await self.store.call(read, transaction="read")

    async def sync(self, connection):
        data = await connection.call("control.catalog", {})
        await self.accept_catalog(connection, data)
        await self.projections.cleanup(connection.peer_id)
        await self.outgoing.reconcile(connection)
        await self.chat.reconcile(connection)

    async def accept_catalog(self, connection, data):
        peer_id = connection.peer_id
        sequence = data["seq"]
        require(type(sequence) is int and 0 <= sequence < 2**63, "INVALID_REQUEST", "Invalid directory update")
        if sequence < connection.catalog_sequence:
            return
        connection.catalog_sequence = sequence
        def write(db):
            device(db, peer_id)
            require(self.connections.get(peer_id) is connection, "PEER_OFFLINE", "Device unavailable")
            db.execute("UPDATE peers SET last_seen_at=?, last_seq=? WHERE peer_id=?", (now_ms(), sequence, peer_id))
            missing = {r["remote_project_id"] for r in rows(db, "SELECT remote_project_id FROM remote_projects WHERE remote_peer_id=?", (peer_id,))}
            for item in data["items"]:
                missing.discard(item["id"])
                db.execute("""INSERT INTO remote_projects(remote_peer_id,remote_project_id,name,synced_at)
                              VALUES(?,?,?,?) ON CONFLICT(remote_peer_id,remote_project_id)
                              DO UPDATE SET name=excluded.name,synced_at=excluded.synced_at""",
                           (peer_id, item["id"], item["name"], now_ms()))
            revoke_projects(db, peer_id, missing)
            if getattr(connection, "providers", None) != data["providers"]:
                shared = {item["provider_id"]: item.get("adapter_revision") for item in data["providers"]
                          if item.get("workspace_protocol") == 1 and item.get("available") is True}
                db.execute("""UPDATE remote_provider_links SET state=CASE
                           WHEN workspace_json IS NOT NULL AND EXISTS (SELECT 1 FROM json_each(?) p
                               WHERE p.key=remote_provider AND p.value IS json_extract(workspace_json,'$.adapter_revision'))
                           THEN 'active' ELSE 'unavailable' END
                           WHERE remote_peer_id=? AND state!='signed_out'""", (encode(shared), peer_id))
        await self.store.call(write, transaction=True)
        if sequence != connection.catalog_sequence or self.connections.get(peer_id) is not connection:
            return
        connection.shares_usage = data.get("shares_usage") is True
        if not connection.shares_usage:
            self.host.usage.forget(peer_id)
        if getattr(connection, "providers", None) != data["providers"]:
            await self.projections.work.revalidate(peer_id)
        connection.providers = data["providers"]
        connection.epoch = data["epoch"]
        await self.handoffs.revalidate(connection)
        self.notify()

    async def publish(self, *, exclude=None):
        await self.handoffs.revalidate()
        self.sequence += 1
        async def update(conn):
            try:
                await conn.call("control.catalog_changed", await self.directory(conn.peer_id))
            except RuntimeFault:
                conn.raw.close(0, b"")
        await asyncio.gather(*(update(c) for c in tuple(self.connections.values()) if c.peer_id != exclude))
        for link in tuple(self.mobile.values()):
            if link.spec.role == "peer":
                await link.refresh_access()
        self.notify(phones=False)

    async def request(self, peer_id: str, operation: str, params: dict, idempotency_key: str | None = None):
        require(not operation.startswith(("control.", "provider.work_", "provider.handoff")) and operation != "workflows.run"
                and (not operation.startswith("agents.") or operation == "agents.list")
                and (not operation.startswith("workspace.") or operation in {"workspace.status", "workspace.detach"})
                and operation not in {"peers.bind", "peers.join_agent", "peers.workspace_grant", "peers.agent_wake_policy"},
                "PERMISSION_DENIED", "Reserved operation")
        connection = self.connections.get(peer_id)
        from oea.peer.server import READ, ASSETS
        # Per-Agent access can be revoked while the project itself remains shared.
        scope = READ.get(operation) if operation in {"sessions.list", "messages.list"} else None
        pid = params.get("project_id")
        cache_key = (peer_id, pid, scope, encode(params) if scope else None)
        if scope and pid and not connection:
            saved = await self.store.call(lambda db: one(db,
                "SELECT data_json FROM remote_cache WHERE remote_peer_id=? AND remote_project_id=? AND scope=? AND page_key=?", cache_key))
            if saved:
                return dict(json.loads(saved["data_json"]), offline=True)
        require(connection, "PEER_OFFLINE", "Device offline")
        result = await connection.call(operation, params, idempotency_key)
        if (operation in ASSETS or operation == "provider.new") and result.get("status") == "awaiting_approval":
            await self.outgoing.track(connection, operation, params, result)
        elif operation in {"inbox.cancel", "inbox.status"}:
            await self.outgoing.record(peer_id, result)
        if scope and pid:
            await self.store.call(lambda db: db.execute("""INSERT OR REPLACE INTO remote_cache
                SELECT ?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM remote_projects
                WHERE remote_peer_id=? AND remote_project_id=?)""",
                (*cache_key, encode(result), now_ms(), peer_id, pid)))
        return result

    async def dispatch(self, peer_id, operation, params, key):
        if operation == "usage.read":
            return await self.host.usage.shared(peer_id, params)
        if operation == "messages.open_target":
            return await self.chat.resolve(peer_id, params["project_id"], params["session_id"], params["message_id"])
        if operation == "group.join":
            return await self.chat.change(params["project_id"], params["session_id"], peer_id)
        if operation == "group.leave" and not params.get("member_id"):
            return await self.chat.change(params["project_id"], params["session_id"], peer_id, False)
        if operation == "provider.conversations":
            pid, sid = params["project_id"], params["session_id"]
            def read(db):
                links = self.handoffs.links(db, peer_id, pid, sid)
                peer = device(db, peer_id)
                items = rows(db, """SELECT provider AS provider_id,dir_token,provider AS display_name
                                  FROM hosted_provider_projections WHERE owner_peer_id=? AND local_project_id=?
                                  AND remote_session_id=? AND state='active'""", (peer_id, pid, sid))
                return [item for item in items if can_use_provider(db, peer, item["provider_id"])], links
            items, links = await self.store.call(read)
            return {"items": items, "handoffs": await self.handoffs.listing(peer_id, pid, sid, links)}
        if operation.startswith("handoff."):
            return await self.handoffs.dispatch(peer_id, operation.removeprefix("handoff."), params, key)
        if operation.startswith("provider.handoff"):
            return await self.handoffs.program(peer_id, operation, params, key)
        if operation == "group.leave":
            await self.store.call(lambda db: db.execute("""UPDATE remote_session_members SET left_at=? WHERE session_id=?
                AND peer_id=? AND id=? AND left_at IS NULL""", (now_ms(), params["session_id"], peer_id, params["member_id"])))
            self.chat.changed(params["session_id"])
            return {"status": "left"}
        if operation.startswith(("provider.", "mcp.")):
            return await self.projections.dispatch(peer_id, operation, params, key)
        if operation.startswith("workspace."):
            return await self.workspace.dispatch(peer_id, operation, params, key)
        if operation == "control.revoked":
            await self.store.call(lambda db: retire(db, peer_id, "revoked"), transaction=True)
            await self.projections.revalidate()
            await self.workspace.stop(peer_id)
            self.network.keys.put(peer_id, None)
            if conn := self.connections.get(peer_id):
                self.handoffs.disconnected(conn)
            await self.publish(exclude=peer_id)
            self.notify()
            return {}
        if operation == "control.decision":
            await self.outgoing.record(peer_id, params)
            return {}
        if operation == "control.left":
            await self.store.call(lambda db: db.execute("""DELETE FROM remote_cache WHERE remote_peer_id=?
                AND remote_project_id=? AND scope IN ('chat','members') AND json_extract(page_key,'$.session_id')=?""",
                (peer_id, params["project_id"], params["session_id"])))
            self.notify()
            return {}
        if operation == "control.group_result":
            return await self.chat.record_result(peer_id, params)
        if operation == "control.group_status":
            return await self.chat.results(peer_id, params["run_ids"])
        if operation == "control.changed":
            gates = self.connections[peer_id].wake_gates
            if (token := params.get("closed_token")) and (gate := gates.pop(token, None)):
                gate.signal(close=True)
            elif (token := params.get("ready_token")) and (gate := gates.get(token)):
                gate.signal()
            if params.get("projection_token"):
                self.handoffs.changed(peer_id, params["projection_token"])
            else:
                self.notify()
            return {}
        if operation == "control.ping":
            return {"epoch": self.epoch}
        if operation == "control.catalog":
            return await self.directory(peer_id)
        if operation == "control.catalog_changed":
            await self.accept_catalog(self.connections[peer_id], params)
            return {}
        return await self.server.dispatch(peer_id, operation, params, key)
