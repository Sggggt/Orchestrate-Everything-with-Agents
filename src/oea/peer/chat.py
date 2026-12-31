"""Project-host group membership and public-message projection."""

import json
import re

from oea.collaboration import chat_threads
from oea.collaboration.wakes import update_receipt
from oea.contracts.domain import MessageSpec
from oea.contracts.errors import RuntimeFault, require
from oea.peer.access import allowed_agents
from oea.peer.store import device, project, require_host_session
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows


class PeerChat:
    def __init__(self, service):
        self.peers, self.host = service, service.host
        self.host.registry.register("peers.group_member", self.group_member)
        self.host.registry.register("messages.open_target", self.open_target, read_only=True)

    async def open_target(self, project_id: str, session_id: str, message_id: str):
        """Resolve a public sender against the current conversation and login."""
        return await self.resolve(None, project_id, session_id, message_id)

    async def resolve(self, peer_id, project_id, session_id, message_id):
        def read(db):
            session = self.host.members.scope(db, session_id, project_id)
            require(session["archived"] != 2, "NOT_FOUND", "Group unavailable")
            if peer_id:
                self.member(db, peer_id, session_id)
            message = one(db, """SELECT m.source_json FROM messages m JOIN boards b ON m.board_id=b.id
                          WHERE m.id=? AND m.session_id=? AND m.project_id=? AND b.scope='session'
                          AND m.root_workflow_run_id IS NULL""", (message_id, session_id, project_id))
            require(message, "NOT_FOUND", "Message unavailable")
            source = json.loads(message["source_json"])
            name = source.get("name", "")
            member_id = source.get("member_id")
            contact = {"kind": "contact", "id": member_id, "name": name, "peer_id": source.get("peer_id")}
            if source["kind"] == "instance":
                item = one(db, """SELECT id,name,agent_id,role,chat_peer_id FROM instances WHERE id=? AND session_id=?
                     AND project_id=? AND purpose='work' AND removed_at IS NULL AND workflow_run_id IS NULL""",
                     (source["instance_id"], session_id, project_id))
                if item:
                    owner = item.pop("chat_peer_id")
                    if not peer_id or owner == peer_id and item["agent_id"] in allowed_agents(
                            project(db, device(db, peer_id), project_id), "allow_chat"):
                        return dict(item, kind="instance")
            if source["kind"] == "remote_provider" and not peer_id:
                link = one(db, """SELECT l.* FROM remote_session_members m JOIN remote_provider_links l
                     ON l.remote_peer_id=m.peer_id AND l.remote_dir_token=m.remote_ref_id
                     WHERE m.id=? AND m.session_id=? AND m.left_at IS NULL AND l.local_project_id=?
                     AND l.local_session_id=m.session_id AND l.state='active'""", (member_id, session_id, project_id))
                if link:
                    return dict(self.peers.projections.summary(link), kind="projected", name=name,
                                provider=link["remote_provider"], login_id=link["id"])
            if source["kind"] != "external" or not member_id:
                return contact
            binding = one(db, """SELECT t.provider,t.thread_id,t.worker FROM chat_threads t
                          JOIN provider_conversations c ON c.provider=t.provider AND c.folder=t.folder
                           AND c.thread_id=t.thread_id AND c.registration_no=t.registration_no
                          WHERE t.member_id=? AND c.session_id=? AND c.id=COALESCE(?,c.id)""",
                          (member_id, session_id, source.get("provider_conversation")))
            if not binding:
                return contact
            routes = chat_threads.routes(db, project_id, session_id, binding["provider"], binding["thread_id"])
            route = next((r for r in routes if r["member_id"] == member_id
                          and r["registration_no"] == source.get("registration_no")), None)
            if not route:
                return contact
            if peer_id:
                shared = one(db, """SELECT dir_token,provider FROM hosted_provider_projections
                         WHERE dir_token=? AND owner_peer_id=? AND local_project_id=? AND remote_session_id=?
                         AND state='active' AND thread_id=?""",
                         (route["worker"], peer_id, project_id, session_id, route["thread_id"]))
                if not shared:
                    return contact
                self.peers.projections.hosted(db, peer_id, shared["dir_token"])
                return dict(shared, kind="shared", id=shared["dir_token"], name=name, provider_id=shared["provider"])
            return {"kind": "provider", "id": route["thread_id"], "provider": route["provider"],
                    "registration_no": route["registration_no"], "login_id": route["route"],
                    "name": name, "title": name, "logged_in": True}
        return await self.host.store.call(read, transaction="read")

    async def group_member(self, project_id: str, session_id: str, peer_id: str, join: bool = True):
        return await self.change(project_id, session_id, peer_id, join)

    async def change(self, project_id, session_id, peer_id, join=True, *, first_access=False):
        def change(db):
            peer = device(db, peer_id, active=join)
            if join:
                project(db, peer, project_id)
            session = self.host.members.scope(db, session_id, project_id)
            require_host_session(db, session_id)
            if first_access:
                prior = one(db, """SELECT left_at FROM remote_session_members WHERE session_id=? AND peer_id=?
                                   AND member_kind='remote_user'""", (session_id, peer_id))
                if prior:
                    require(prior["left_at"] is None, "NOT_FOUND", "Group unavailable")
                    return None
            require(not session["archived"], "SESSION_ARCHIVED", "Chat unavailable")
            if join:
                db.execute("""INSERT INTO remote_session_members(id,project_id,session_id,peer_id,member_kind,
                            remote_ref_id,display_name,joined_at) VALUES(?,?,?,?,'remote_user','user',?,?)
                            ON CONFLICT(session_id,peer_id,member_kind,remote_ref_id)
                            DO UPDATE SET left_at=NULL,display_name=excluded.display_name""",
                           (new_id("remote"), project_id, session_id, peer_id, peer["display_name"], now_ms()))
            else:
                db.execute("""UPDATE remote_session_members SET left_at=? WHERE peer_id=? AND session_id=?
                              AND member_kind='remote_user' AND left_at IS NULL""", (now_ms(), peer_id, session_id))
            result = one(db, """SELECT * FROM remote_session_members WHERE peer_id=? AND session_id=?
                                AND member_kind='remote_user'""", (peer_id, session_id))
            require(result, "NOT_FOUND", "Member unavailable")
            event(db, "member.joined" if join else "member.left", project_id=project_id, session_id=session_id,
                  data={"member_id": result["id"]})
            return result
        member = await self.host.store.call(change, transaction=True)
        if member:
            if not join:
                await self.left(peer_id, project_id, session_id)
            self.host.notify()
            self.changed(session_id)
        return member

    async def left(self, peer_id, project_id, session_id):
        phone = self.peers.mobile.get(peer_id)
        workspace = getattr(phone, "workspace", None)
        if workspace and workspace.subscription and workspace.subscription.session_id == session_id:
            await workspace.call("watch", {})
            await phone.emit({"kind": "peer_changed"})
        connection = self.peers.connections.get(peer_id)
        if connection:
            self.peers.network.task(connection.call("control.left", {"project_id": project_id, "session_id": session_id}))

    @staticmethod
    def member(db, peer_id, session_id, member_id=None):
        row = one(db, """SELECT m.* FROM remote_session_members m JOIN sessions s ON s.id=m.session_id
                         WHERE m.session_id=? AND m.peer_id=? AND m.left_at IS NULL AND s.source='platform'
                         AND s.archived<>2 AND """ + ("m.id=?" if member_id else "m.member_kind='remote_user'"),
                  (session_id, peer_id, member_id) if member_id else (session_id, peer_id))
        require(row, "NOT_FOUND", "Group unavailable")
        peer = device(db, peer_id)
        if row["member_kind"] == "remote_provider" and one(db, """
                SELECT 1 FROM remote_provider_links WHERE remote_peer_id=? AND remote_dir_token=?
                AND local_project_id=? AND local_session_id=? AND state='active' AND workspace_json IS NOT NULL""",
                (peer_id, row["remote_ref_id"], row["project_id"], session_id)):
            return row
        project(db, peer, row["project_id"])
        return row

    async def send_as(self, peer_id, member_id, spec):
        spec = MessageSpec.model_validate(spec)
        require(not spec.context_refs and not spec.artifact_ids, "PERMISSION_DENIED", "Use uploaded group attachments")
        def check(db):
            board = one(db, "SELECT * FROM boards WHERE id=? AND scope='session'", (spec.board_id,))
            require(board, "NOT_FOUND", "Group unavailable")
            member = self.member(db, peer_id, board["session_id"], member_id)
            return {"name": member["display_name"], "kind": member["member_kind"],
                    "peer_id": peer_id, "member_id": member["id"]}
        return await self.host.messages.send_public(spec, check)

    def recipient(self, db, board, target):
        if board["scope"] != "session":
            return
        member = one(db, """SELECT m.id,m.display_name AS name,m.peer_id,m.member_kind,l.state FROM remote_session_members m
                            LEFT JOIN remote_provider_links l ON l.remote_peer_id=m.peer_id AND l.remote_dir_token=m.remote_ref_id
                            WHERE m.id=? AND m.session_id=? AND m.left_at IS NULL""", (target, board["session_id"]))
        if member and member["member_kind"] == "remote_agent":
            return None
        if member:
            member["online"] = self.peers.online(member["peer_id"]) and (
                member["member_kind"] != "remote_provider" or member["state"] == "active")
        return member

    def changed(self, session_id):
        if not self.peers.connections or not self.peers.network:
            return
        async def signal():
            targets = await self.host.store.call(lambda db: rows(db, """SELECT DISTINCT peer_id FROM remote_session_members
                WHERE session_id=? AND left_at IS NULL AND member_kind='remote_user'""", (session_id,)))
            for row in targets:
                conn = self.peers.connections.get(row["peer_id"])
                if conn and self.peers.network:
                    self.peers.network.task(conn.call("control.changed", {}))
        self.peers.network.task(signal())

    async def results(self, peer_id, run_ids):
        """Only a room's project host can read its own accepted calls."""
        from oea.peer.remote_workspace import digest
        require(isinstance(run_ids, list) and len(run_ids) <= 100, "INVALID_REQUEST", "Invalid receipt page")
        def read(db):
            device(db, peer_id)
            results = rows(db, """SELECT r.id run_id,r.state,json_extract(r.error_json,'$.code') code,
                         json_extract(r.input_json,'$.message_id') message_id,g.member_id,g.session_id,r.idempotency_key
                         FROM runs r JOIN instances i ON i.id=r.instance_id
                         JOIN remote_agent_bindings b ON b.agent_id=i.agent_id
                         JOIN remote_agent_rooms g ON g.agent_id=b.agent_id AND g.instance_id=i.id
                         WHERE r.id IN (SELECT value FROM json_each(?)) AND b.remote_peer_id=?
                         AND r.origin_peer_id IS NOT NULL AND g.board_id=json_extract(r.input_json,'$.board_id')""",
                         (encode(run_ids), peer_id))
            return [item for item in results if item.pop("idempotency_key") ==
                    digest(peer_id, digest(item["member_id"], item["message_id"]))]
        return await self.host.store.call(read)

    async def publish_result(self, peer_id, run_id):
        connection = self.peers.connections.get(peer_id)
        if connection:
            for result in await self.results(peer_id, [run_id]):
                await connection.call("control.group_result", result)

    async def record_result(self, peer_id, result):
        state, run_id, code = result["state"], result["run_id"], result.get("code")
        require(state in {"accepted", "running", "waiting", "completed", "failed", "cancelled", "needs_review"}
                and re.fullmatch(r"run_[0-9a-f]{32}", run_id)
                and (code is None or re.fullmatch(r"[A-Z0-9_]{1,128}", code)),
                "INVALID_REQUEST", "Invalid run receipt")
        def write(db):
            device(db, peer_id)
            member = one(db, """SELECT * FROM remote_session_members WHERE session_id=? AND peer_id=?
                         AND id=? AND member_kind='remote_agent'""", (result["session_id"], peer_id, result["member_id"]))
            require(member, "NOT_FOUND", "Receipt unavailable")
            # Retired rooms can only report work with a previously accepted identity.
            db.execute("""UPDATE participant_deliveries SET remote_run_id=?,run_state=?,run_error_code=?
                       WHERE message_id=? AND member_id=? AND kind='remote_agent' AND status='delivered'
                       AND remote_run_id=? AND run_state NOT IN ('completed','cancelled')
                       AND ?<>'accepted' AND (run_state<>? OR run_error_code IS NOT ?)
                       AND EXISTS(SELECT 1 FROM messages WHERE id=? AND session_id=? AND notify_only=0)""",
                       (run_id, state, code, result["message_id"], member["id"], run_id, state, state, code,
                        result["message_id"], member["session_id"]))
            if not db.changes():
                return
            event(db, "message.work_accepted" if state == "accepted" else "message.work_updated",
                  project_id=member["project_id"], session_id=member["session_id"],
                  data={"message_id": result["message_id"], "member_id": member["id"]})
            return True
        if await self.host.store.call(write, transaction=True):
            self.host.notify()
            self.changed(result["session_id"])
        return {}

    async def reconcile(self, connection):
        cursor = ""
        while self.peers.connections.get(connection.peer_id) is connection:
            pending = await self.host.store.call(lambda db: rows(db, """SELECT d.remote_run_id FROM participant_deliveries d
                  JOIN remote_session_members m ON m.id=d.member_id
                  JOIN hosted_agent_bindings b ON b.peer_id=m.peer_id AND b.project_id=m.project_id AND b.agent_id=m.remote_ref_id
                  WHERE d.remote_run_id>? AND d.run_state NOT IN ('completed','cancelled')
                  AND m.peer_id=? AND m.member_kind='remote_agent' ORDER BY d.remote_run_id LIMIT 100""", (cursor, connection.peer_id)))
            if not pending:
                return
            ids = [row["remote_run_id"] for row in pending]
            results = await connection.call("control.group_status", {"run_ids": ids})
            for item in results:
                require(item["run_id"] in ids, "INVALID_REQUEST", "Unrequested receipt")
                await self.record_result(connection.peer_id, item)
            if len(ids) < 100:
                return
            cursor = ids[-1]

    async def deliver(self, receipt):
        origin = receipt["source"].get("peer_id")
        for delivery in receipt["deliveries"]:
            if delivery["kind"] != "remote_provider" or delivery.get("status") == "queued_offline":
                continue
            member = await self.host.store.call(lambda db: one(db,
                "SELECT * FROM remote_session_members WHERE id=? AND session_id=? AND left_at IS NULL",
                (delivery["member_id"], receipt["session_id"])))
            if not member:
                continue
            if not self.peers.online(member["peer_id"]):
                continue
            owner = str(self.peers.network.endpoint.id())
            try:
                result = await self.peers.projections.wake(member, receipt, origin or owner)
                status = result["status"]
            except (RuntimeFault, TimeoutError, OSError):
                status = "WAKE_UNCONFIRMED"
            if status != "delivered":
                issue = {"field": "external_mentions", "target": member["id"], "reason": status}
                receipt["issues"].append(issue)
                if status in ("WAKE_PENDING", "WAKE_EXTERNAL"):
                    continue  # The provider has already recorded this notice.
                if await self.host.store.call(lambda db: update_receipt(db, receipt["id"], member["id"], status),
                                              transaction=True):
                    self.changed(receipt["session_id"])
