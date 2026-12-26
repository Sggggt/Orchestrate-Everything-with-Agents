"""Durable approval snapshots. Decisions use the same transaction as catalog mutations."""

import json

from oea.contracts.errors import RuntimeFault, require
from oea.peer.store import allowed_projects, device, is_owner, project
from oea.storage.persistence import encode, new_id, now_ms, one, rows


class Inbox:
    def __init__(self, service):
        self.service, self.store = service, service.store

    async def send(self, peer_id: str, content: str, idempotency_key: str):
        return await self.service.request(peer_id, "inbox.send", {"content": content}, idempotency_key)

    def insert(self, db, peer, key, summary, *, payload=None):
        kind = "approval" if payload else "message"
        identity, stamp = new_id("inbox"), now_ms()
        status = "pending" if payload else "unread"
        db.execute("""INSERT INTO inbox_items(id,peer_id,source_kind,kind,project_id,title,summary,payload_json,
                      status,idempotency_key,created_at,updated_at,operation) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (identity, peer["peer_id"], peer["kind"], kind, payload and payload["project_id"],
                    "项目变更申请" if payload else "协作消息", summary, encode(payload) if payload else None,
                    status, key, stamp, stamp, payload["op"] if payload else "inbox.send"))
        return {"request_id": identity, "status": "awaiting_approval" if payload else status}

    @staticmethod
    def scope(db, phone):
        if phone is None:
            return None
        peer = device(db, phone)
        require(is_owner(peer), "PERMISSION_DENIED", "Inbox unavailable")
        return allowed_projects(peer)

    async def list(self, before: int | None = None, limit: int = 50):
        return await self.page(None, before, limit)

    async def page(self, phone, before=None, limit=50):
        require(type(limit) is int and 1 <= limit <= 100, "INVALID_REQUEST", "Choose a smaller page")
        def read(db):
            scope = self.scope(db, phone)
            params = []
            where = "1"
            if scope is not None:
                where = """EXISTS (SELECT 1 FROM projects p JOIN json_each(?) j
                           ON j.key=p.id AND j.value=p.created_at WHERE p.id=i.project_id)"""
                params.append(encode(scope))
            query = """SELECT id,peer_id,project_id,kind,title,summary,status,payload_json,created_at FROM inbox_items
                       UNION ALL SELECT id,peer_id,project_id,'workspace','即时执行确认',summary,status,json_object('preview',json_extract(payload_json,'$.preview')),created_at
                       FROM remote_workspace_approvals"""
            unread = one(db, f"SELECT COUNT(*) n FROM ({query}) i WHERE {where} AND status IN ('unread','pending')", params)["n"]
            items = rows(db, f"""SELECT i.*,p.display_name FROM ({query}) i JOIN peers p ON p.peer_id=i.peer_id
                         WHERE {where} AND i.created_at<? ORDER BY i.created_at DESC,i.id DESC LIMIT ?""",
                         [*params, before or 2**63-1, limit])
            for item in items:
                payload = json.loads(item.pop("payload_json") or "{}")
                item["diff"] = payload.get("diff", [])
                if item["kind"] == "workspace":
                    item["preview"] = payload.get("preview")
            return {"items": items, "unread": unread}
        return await self.store.call(read, transaction="read")

    async def read(self, request_id: str):
        return await self.decide(None, request_id, None)

    async def resolve(self, request_id: str, approve: bool, always: bool = False):
        return await self.decide(None, request_id, approve, always=always)

    async def decide(self, phone, request_id, approve, *, always=False):
        if request_id.startswith("workspace_"):
            return await self.service.workspace.resolve(phone, request_id, approve, always=always)
        require(not always, "INVALID_REQUEST", "Select one workspace request")
        def write(db):
            scope = self.scope(db, phone)
            item = one(db, "SELECT * FROM inbox_items WHERE id=?", (request_id,))
            require(item, "NOT_FOUND", "Request unavailable")
            if scope is not None:
                project(db, device(db, phone), item["project_id"])
            status, change = item["status"], None
            if approve is None and status == "unread":
                status = "read"
            elif approve is not None and status == "pending":
                status = "rejected"
                if approve:
                    payload = json.loads(item["payload_json"])
                    try:
                        peer = device(db, item["peer_id"])
                        current = project(db, peer, item["project_id"])
                        require(current["revision"] == payload["project_revision"], "REVISION_CONFLICT", "Project changed")
                        if payload["op"] == "provider.new":
                            self.service.projections.check_local(db, item["peer_id"], payload)
                            change = dict(payload, provider_request=request_id, key=item["idempotency_key"])
                        else:
                            change = self.service.server.apply(db, payload)
                        status = "approved"
                    except RuntimeFault as error:
                        if error.code not in {"REVISION_CONFLICT", "PERMISSION_DENIED", "NOT_FOUND", "AGENT_REMOVED"}:
                            raise
                        status = "conflict" if error.code == "REVISION_CONFLICT" else "cancelled"
            result = {"request_id": request_id, "status": status}
            if status != item["status"]:
                stamp = now_ms()
                db.execute("UPDATE inbox_items SET status=?,updated_at=?,resolved_at=? WHERE id=?",
                           (status, stamp, stamp, request_id))
                starting = change and change.get("provider_request")
                db.execute("UPDATE peer_receipts SET status=?,result_json=? WHERE peer_id=? AND op=? AND key=? AND json_extract(result_json,'$.request_id')=?",
                           ("started" if starting else "done", None if starting else encode(result),
                            item["peer_id"], item["operation"], item["idempotency_key"], request_id))
            return result, change, item["peer_id"]
        result, change, peer_id = await self.store.call(write, transaction=True)
        if change and change.get("provider_request"):
            result = await self.service.projections.open_local(peer_id, change, change["key"])
        elif change:
            await self.service.server.committed(change)
        self.notify()
        connection = self.service.connections.get(peer_id)
        if connection and approve is not None:
            self.service.network.task(connection.call("control.decision", result))
        return result

    def notify(self):
        self.service.notify()
        for link in tuple(self.service.mobile.values()):
            if link.spec.role == "owner" and link.active and link.projects is not None:
                self.service.network.task(link.emit({"kind": "peer_changed"}))
