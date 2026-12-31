"""Continue an existing projection without exporting its program or workspace credentials."""

import asyncio
from dataclasses import dataclass
import json
import re
import secrets
from weakref import WeakValueDictionary

from oea.contracts.errors import RuntimeFault, require
from oea.peer import provider_assets
from oea.peer.server import check_fields, fingerprint, receipt
from oea.peer.store import can_use_provider, device, require_host_session
from oea.storage.persistence import now_ms, one, rows


SCOPE = {"project_id", "session_id", "link_id"}
FIELDS = {"history": {"cursor"}, "take": {"revision"}, "release": {"revision"},
          "send": {"revision", "text"}, "answer": {"revision", "request_id", "answers"},
          "stop": {"revision"}, "review": {"revision", "section", "path"}}
PROGRAM = {"provider.send", "provider.answer", "provider.stop", "provider.history", "provider.delivery"}


@dataclass
class Holder:
    connection: object
    program: object
    name: str
    project_id: str
    session_id: str
    token: str


class Handoffs:
    def __init__(self, service):
        self.peers, self.store, self.projections = service, service.store, service.projections
        self.holders, self.revisions, self.watchers = {}, {}, {}
        self.locks = WeakValueDictionary()
        service.host.registry.register("peers.reclaim_provider", self.reclaim)

    def lock(self, link_id):
        # A handoff and a local submission cannot pass one another between authorization and dispatch.
        return self.locks.setdefault(link_id, asyncio.Lock())

    def controller(self, link_id):
        if holder := self.holders.get(link_id):
            return holder.name

    async def local(self, link_id, action, params, key):
        invoke = self.projections._provider_action
        if action in {"history", "children", "child_history", "controls", "update_workspace"}:
            return await invoke(link_id, action, params, key)
        async with self.lock(link_id):
            require(link_id not in self.holders, "PROVIDER_BUSY", "Reclaim this conversation first")
            link = None
            if action in {"logout", "delete"} and self.watchers:
                link = await self.store.call(lambda db: one(db, """SELECT remote_peer_id,remote_dir_token
                    FROM remote_provider_links WHERE id=?""", (link_id,)))
            result = await invoke(link_id, action, params, key)
            if link:
                self.changed(link["remote_peer_id"], link["remote_dir_token"])
            return result

    async def reclaim(self, link_id: str):
        async with self.lock(link_id):
            self.drop(link_id)
        return {"status": "released"}

    def drop(self, link_id, request=None):
        if holder := self.holders.pop(link_id, None):
            self.revisions[link_id] = secrets.token_hex(16), request
            self.changed(holder.program.peer_id, holder.token)

    def changed(self, program, token):
        self.peers.notify()
        self.refresh_watchers(program, token)

    def disconnected(self, connection):
        self.watchers.pop(connection, None)
        self.refresh_watchers(connection.peer_id)
        for link_id, holder in tuple(self.holders.items()):
            if connection in (holder.connection, holder.program):
                self.drop(link_id)

    def refresh_watchers(self, program, token=None):
        if self.peers.network and not self.peers.network.closing:
            for conn, watched in self.watchers.items():
                if (program, token) in watched or token is None and any(source == program for source, _ in watched):
                    self.peers.network.task(conn.call("control.changed", {}))

    def check_program(self, db, row, controller):
        """The program owner checks both its original binding and the actual requesting desktop."""
        require(not row["local_project_id"], "NOT_FOUND", "Projection unavailable")
        if controller != str(self.peers.network.endpoint.id()):
            peer = device(db, controller)
            require(peer["kind"] == "desktop" and can_use_provider(db, peer, row["provider"]),
                    "NOT_FOUND", "Projection unavailable")

    async def program(self, owner, op, params, key):
        """Private B → A requests. A derives the provider and owner from its own native binding."""
        controller = params["controller"]
        require(isinstance(controller, str) and re.fullmatch("[0-9a-f]{64}", controller),
                "INVALID_REQUEST", "Invalid controller")
        if op == "provider.handoff_access":
            check_fields(params, {"controller", "tokens"})
            tokens = params["tokens"]
            require(isinstance(tokens, list), "INVALID_REQUEST", "Invalid bindings")
            def visible(db):
                allowed = []
                for token in tokens:
                    try:
                        row = self.projections.hosted(db, owner, token)
                        self.check_program(db, row, controller)
                    except RuntimeFault as error:
                        if error.code not in {"PERMISSION_DENIED", "NOT_FOUND", "PROVIDER_UNSUPPORTED"}:
                            raise
                    else:
                        allowed.append(token)
                return {"tokens": allowed}
            return await self.store.call(visible)
        check_fields(params, {"controller", "operation", "params"})
        require(op == "provider.handoff" and params["operation"] in PROGRAM,
                "PERMISSION_DENIED", "Operation unavailable")
        return await self.projections.dispatch(owner, params["operation"], params["params"], key, controller=controller)

    def link(self, db, peer_id, pid, sid, link_id, *, write=True):
        require_host_session(db, sid)
        self.projections.group(db, peer_id, pid, sid, write=write)
        link = one(db, """SELECT remote_peer_id,remote_provider,remote_dir_token,workspace_json,
                   (SELECT display_name FROM peers WHERE peer_id=?) AS controller_name
                   FROM remote_provider_links WHERE id=? AND local_project_id=? AND local_session_id=?
                   AND state='active' AND workspace_json IS NOT NULL""", (peer_id, link_id, pid, sid))
        require(link, "NOT_FOUND", "Projection unavailable")
        return link

    def links(self, db, peer_id, pid, sid):
        require_host_session(db, sid)
        self.projections.group(db, peer_id, pid, sid, write=False)
        return rows(db, """SELECT id,remote_peer_id,remote_provider,remote_dir_token,display_name,created_at
            FROM remote_provider_links WHERE local_project_id=? AND local_session_id=? AND state='active'
            AND workspace_json IS NOT NULL ORDER BY created_at""", (pid, sid))

    async def allowed(self, program, peer_id, tokens):
        try:
            result = await program.call("provider.handoff_access", {"controller": peer_id, "tokens": tokens})
            return set(result["tokens"])
        except RuntimeFault as error:
            # An older program host does not opt into forwarding.
            if error.code not in {"PERMISSION_DENIED", "NOT_FOUND", "PEER_OFFLINE", "PROVIDER_UNSUPPORTED"}:
                raise
            return set()

    async def listing(self, peer_id, pid, sid, links):
        conn = self.peers.connections[peer_id]
        programs = {}
        for link in links:
            source = link["remote_peer_id"]
            if self.projections.remote_tool(source, link["remote_provider"])["available"]:
                programs.setdefault(self.peers.connections[source], []).append(link["remote_dir_token"])
        authorizations = await asyncio.gather(*(self.allowed(program, peer_id, tokens)
                                                for program, tokens in programs.items()))
        if programs:
            # Directory reads can race with project revocation or removal of an individual conversation.
            links = await self.store.call(lambda db: self.links(db, peer_id, pid, sid))
        require(self.peers.connections.get(peer_id) is conn, "PEER_OFFLINE", "Device offline")
        watched = {(program.peer_id, token)
            for program, allowed in zip(programs, authorizations)
            if self.peers.connections.get(program.peer_id) is program
            for token in programs[program] if token in allowed}
        # Keep the reconnect notification for a previously visible program without serving offline history.
        offline = {(source, token) for source, token in self.watchers.get(conn, ()) if source not in self.peers.connections}
        self.watchers[conn] = watched | offline
        result = []
        for link in links:
            source, provider = link["remote_peer_id"], link["remote_provider"]
            if (source, link["remote_dir_token"]) in watched:
                tool = self.projections.remote_tool(source, provider)
                result.append({"id": link["id"], "provider_id": provider, "display_name": link["display_name"],
                               "program_peer_id": source, "created_at": link["created_at"],
                               "can_stop": "stop" in tool.get("capabilities", ())})
        return result

    async def revalidate(self, program=None):
        """A policy change may concern a controller even if A still shares the program with B."""
        for link_id, holder in tuple(self.holders.items()):
            if program and holder.program is not program:
                continue
            try:
                if program:
                    allowed = await self.allowed(program, holder.connection.peer_id, [holder.token])
                    if holder.token in allowed:
                        continue
                else:
                    await self.store.call(lambda db: self.link(db, holder.connection.peer_id, holder.project_id,
                                                               holder.session_id, link_id))
                    continue
            except RuntimeFault as error:
                if error.code not in {"NOT_FOUND", "PERMISSION_DENIED", "SESSION_ARCHIVED"}:
                    raise
            if self.holders.get(link_id) is holder:
                self.drop(link_id)
        if program:
            self.refresh_watchers(program.peer_id)

    def state(self, link_id, conn):
        holder = self.holders.get(link_id)
        return {"control": "available" if not holder else "self" if holder.connection is conn else "other",
                "revision": self.revisions.get(link_id, (self.peers.epoch, None))[0]}

    async def dispatch(self, peer_id, action, params, key):
        require(action in FIELDS, "PERMISSION_DENIED", "Operation unavailable")
        check_fields(params, SCOPE | FIELDS[action])
        pid, sid, link_id = params["project_id"], params["session_id"], params["link_id"]
        require(isinstance(link_id, str), "INVALID_REQUEST", "Choose a conversation")
        conn = self.peers.connections[peer_id]
        if action in {"history", "review"}:
            return await self.execute(conn, action, pid, sid, link_id, params, key)
        require(isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key),
                "INVALID_REQUEST", "Use a stable request key")
        async with self.lock(link_id):
            return await self.execute(conn, action, pid, sid, link_id, params, key)

    async def execute(self, conn, action, pid, sid, link_id, params, key):
        def lookup(db):
            require(self.peers.connections.get(conn.peer_id) is conn, "NOT_FOUND", "Projection unavailable")
            link = self.link(db, conn.peer_id, pid, sid, link_id, write=action != "history")
            if action == "review":
                provider_assets.authorized_settings(self.peers.host, db, pid, json.loads(link["workspace_json"]))
            return link

        link = await self.store.call(lookup)
        source, token = link["remote_peer_id"], link["remote_dir_token"]
        program = self.peers.connections.get(source)
        require(program and self.projections.remote_tool(source, link["remote_provider"])["available"],
                "NOT_FOUND", "Program unavailable")

        def current():
            require(self.peers.connections.get(source) is program and self.peers.connections.get(conn.peer_id) is conn,
                    "PEER_OFFLINE", "Device offline")
            state = self.state(link_id, conn)
            if action == "history":
                return
            require(params.get("revision") == state["revision"], "REVISION_CONFLICT", "Control changed")
            require(state["control"] == ("available" if action == "take" else "self"),
                    "PROVIDER_BUSY", "Conversation controlled elsewhere")

        if action != "history":
            transition = (conn.peer_id, action, key, params.get("revision"))
            if action not in {"take", "release"}:
                current()
            allowed = await self.allowed(program, conn.peer_id, [token])
            require(token in allowed, "NOT_FOUND", "Projection unavailable")
            link = await self.store.call(lookup)
            if action in {"take", "release"} and self.revisions.get(link_id, (None, None))[1] == transition:
                return self.state(link_id, conn)
            current()
        if action == "take":
            self.holders[link_id] = Holder(conn, program, link["controller_name"], pid, sid, token)
            self.revisions[link_id] = secrets.token_hex(16), transition
            self.changed(source, token)
            return self.state(link_id, conn)
        if action == "release":
            self.drop(link_id, transition)
            return self.state(link_id, conn)

        async def forward(peer, operation, payload, request_key):
            require(peer == source and operation in PROGRAM and payload["dir_token"] == token,
                    "PERMISSION_DENIED", "Operation unavailable")
            if action != "history":
                await self.store.call(lookup)
            current()
            return await program.call("provider.handoff", {"controller": conn.peer_id, "operation": operation,
                                                           "params": payload}, request_key)

        if action == "review":
            result = await self.peers.host.projects.git_review(pid, section=params.get("section"), path=params.get("path"))
            require(token in await self.allowed(program, conn.peer_id, [token]), "NOT_FOUND", "Projection unavailable")
        else:
            # Namespace the original intent by actual sender. A retry after reconnect still asks for the same receipt.
            intent = fingerprint([conn.peer_id, link_id, key])[:32] if action != "history" else None
            payload = {k: v for k, v in params.items() if k not in SCOPE and k != "revision"}
            if action == "stop":
                # B cancels workspace actions before contacting A. Replaying an old stop must never cancel a later turn.
                def reserve(db):
                    lookup(db)
                    saved = receipt(db, conn.peer_id, "handoff.stop", key, {"link_id": link_id})
                    if not saved:
                        db.execute("""INSERT INTO peer_receipts(peer_id,op,key,request_hash,status,created_at,project_id)
                            VALUES(?,'handoff.stop',?,?,'started',?,?)""",
                            (conn.peer_id, key, fingerprint({"link_id": link_id}), now_ms(), pid))
                    return saved
                if saved := await self.store.call(reserve, transaction=True):
                    return saved
                current()
            result = await self.projections._provider_action(link_id, action, payload, intent, request=forward)
            if action == "stop":
                await self.store.call(lambda db: self.projections.finish(db, conn.peer_id, "handoff.stop", key, result))
        await self.store.call(lookup)
        current()
        if action == "history":
            require(not result.get("offline"), "PEER_OFFLINE", "Live authorization required")
            self.watchers.setdefault(conn, set()).add((source, token))
            page = {k: result[k] for k in ("items", "cursor", "state", "live", "pending", "waiting_for_owner")}
            return dict(page, **self.state(link_id, conn))
        if action != "review":
            self.changed(source, token)
        return result
