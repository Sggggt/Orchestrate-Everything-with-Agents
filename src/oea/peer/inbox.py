"""Durable approval snapshots. Decisions use the same transaction as catalog mutations."""

from __future__ import annotations

import json
from typing import Literal

from oea.contracts.errors import RuntimeFault, require
from oea.peer.remote_workspace import GrantDuration, effective_policy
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

    async def list(self, before: int | None = None, limit: int = 50, cursor: str | None = None,
                   status: Literal["all", "pending", "processed"] = "all",
                   kind: Literal["all", "approval", "workspace", "message", "notice", "messages"] = "all",
                   binding: list[str] | None = None):
        return await self.page(None, before, limit, cursor=cursor, status=status, kind=kind, binding=binding)

    async def page(self, phone, before=None, limit=50, *, cursor=None, status="all", kind="all", binding=None):
        require(type(limit) is int and 1 <= limit <= 100, "INVALID_REQUEST", "Choose a smaller page")
        require(status in ("all", "pending", "processed") and kind in
                ("all", "approval", "workspace", "message", "notice", "messages"), "INVALID_REQUEST", "Invalid filter")
        require(binding is None or isinstance(binding, list) and len(binding) == 3
                and all(isinstance(key, str) and key for key in binding), "INVALID_REQUEST", "Invalid binding")
        require(before is None or type(before) is int and 0 <= before < 2**63, "INVALID_REQUEST", "Invalid time")
        if cursor is not None:
            require(before is None and isinstance(cursor, str), "INVALID_REQUEST", "Invalid inbox cursor")
            stamp, _, identity = cursor.partition(":")
            require(identity and stamp.isascii() and stamp.isdigit() and len(stamp) <= 19 and int(stamp) < 2**63,
                    "INVALID_REQUEST", "Invalid inbox cursor")

        def read(db):
            scope = self.scope(db, phone)
            params = []
            where = "1"
            if scope is not None:
                where = """EXISTS (SELECT 1 FROM projects p JOIN json_each(?) j
                           ON j.key=p.id AND j.value=p.created_at WHERE p.id=i.project_id)"""
                params.append(encode(scope))
            query = """SELECT id,peer_id,project_id,kind,title,summary,status,payload_json,created_at FROM inbox_items
                       UNION ALL SELECT id,peer_id,project_id,'workspace','即时执行确认',summary,status,payload_json,created_at
                       FROM remote_workspace_approvals"""
            unread = one(db, f"SELECT COUNT(*) n FROM ({query}) i WHERE {where} AND status IN ('unread','pending')", params)["n"]
            if status == "pending":
                where += " AND i.status='pending'"
            elif status == "processed":
                where += " AND i.status NOT IN ('pending','unread')"
            if kind == "messages":
                where += " AND i.kind IN ('message','notice')"
            elif kind != "all":
                where += " AND i.kind=?"
                params.append(kind)
            if binding:
                where += """ AND i.kind='workspace' AND i.peer_id=? AND i.project_id=?
                             AND json_extract(i.payload_json,'$.agent_id')=?"""
                params.extend(binding)
            if cursor is not None:
                where += " AND (i.created_at,i.id)<(?,?)"
                params.extend((int(stamp), identity))
            elif before is not None:
                where += " AND i.created_at<?"
                params.append(before)
            # Keep the original action and unredacted arguments in storage. Only
            # load display data and resolve permission details for this page.
            items = rows(db, f"""WITH page AS (
                           SELECT i.*,p.display_name FROM ({query}) i JOIN peers p ON p.peer_id=i.peer_id
                           WHERE {where} ORDER BY i.created_at DESC,i.id DESC LIMIT ?)
                         SELECT i.id,i.peer_id,i.project_id,i.kind,i.title,i.summary,i.status,i.created_at,i.display_name,
                                json_extract(i.payload_json,'$.diff') diff_json,
                                json_extract(i.payload_json,'$.preview') preview_json,
                                json_extract(i.payload_json,'$.agent_id') agent_id,
                                j.name project_name,b.agent_name,b.revision binding_revision,b.workspace_policy_json,b.expires_at
                         FROM page i LEFT JOIN projects j ON j.id=i.project_id
                         LEFT JOIN hosted_agent_bindings b ON i.kind='workspace' AND b.peer_id=i.peer_id
                            AND b.project_id=i.project_id AND b.agent_id=json_extract(i.payload_json,'$.agent_id')
                         ORDER BY i.created_at DESC,i.id DESC""", [*params, limit+1])
            more = len(items) > limit
            del items[limit:]
            for item in items:
                item["diff"] = json.loads(item.pop("diff_json") or "[]")
                details = item.pop("preview_json")
                if item["kind"] == "workspace":
                    preview = item["preview"] = json.loads(details or "{}")
                    item["agent_name"] = preview.get("agent_name") or item["agent_name"] or item["agent_id"]
                    item["project_name"] = preview.get("project_name") or item["project_name"]
                    item["policy"] = effective_policy(item) if item["binding_revision"] else "revoke"
                del item["workspace_policy_json"]
            last = items[-1] if more else None
            return {"items": items, "unread": unread, "cursor": f"{last['created_at']}:{last['id']}" if last else None}
        return await self.store.call(read, transaction="read")

    async def read(self, request_id: str):
        return await self.decide(None, request_id, None)

    async def resolve(self, request_id: str, approve: bool, always: bool = False,
                      duration: GrantDuration | None = None, approve_ids: list[str] | None = None):
        return await self.decide(None, request_id, approve, always=always, duration=duration, approve_ids=approve_ids)

    async def decide(self, phone, request_id, approve, *, always=False, duration=None, approve_ids=None):
        require((always or duration is None and not approve_ids) and
                (approve_ids is None or isinstance(approve_ids, list) and all(isinstance(i, str) for i in approve_ids)),
                "INVALID_REQUEST", "Invalid approval selection")
        if request_id.startswith("workspace_"):
            return await self.service.workspace.resolve(phone, request_id, approve, always=always, duration=duration, approve_ids=approve_ids)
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
