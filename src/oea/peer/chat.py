"""Project-host group membership and public-message projection."""

import json

from oea.collaboration import chat_threads
from oea.contracts.domain import MessageSpec
from oea.contracts.errors import RuntimeFault, require
from oea.peer.store import device, project, require_host_session
from oea.storage.persistence import event, new_id, now_ms, one, rows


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
                item = one(db, """SELECT id,name,agent_id,role FROM instances WHERE id=? AND session_id=?
                     AND project_id=? AND purpose='work' AND removed_at IS NULL AND workflow_run_id IS NULL""",
                     (source["instance_id"], session_id, project_id))
                if item and not (peer_id and self.host.definitions[item["agent_id"]].remote_workspace):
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
        project(db, device(db, peer_id), row["project_id"])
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

    async def deliver(self, receipt):
        origin = receipt["source"].get("peer_id")
        for delivery in receipt["deliveries"]:
            if delivery["kind"] not in {"remote_agent", "remote_provider"} or delivery.get("status") == "queued_offline":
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
                target = self.peers.projections if member["member_kind"] == "remote_provider" else self.peers.workspace
                result = await target.wake(member, receipt, origin or owner)
                status = result["status"]
            except (RuntimeFault, TimeoutError, OSError):
                status = "WAKE_UNCONFIRMED"
            if status != "delivered":
                issue = {"field": "external_mentions", "target": member["id"], "reason": status}
                receipt["issues"].append(issue)
                if status in ("WAKE_PENDING", "WAKE_EXTERNAL"):
                    continue  # The provider has already recorded this notice.
                from oea.storage.persistence import encode
                await self.host.store.call(lambda db: db.execute(
                    "UPDATE messages SET issues_json=json_insert(issues_json,'$[#]',json(?)) WHERE id=?",
                    (encode(issue), receipt["id"])))
