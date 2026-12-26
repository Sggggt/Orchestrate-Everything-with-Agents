"""Initiator-side decisions. Only read status on reconnect, never resubmit a change."""

import json

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, now_ms, rows


class Outgoing:
    def __init__(self, service):
        self.service, self.store = service, service.store
        service.host.registry.register("peers.outgoing", self.list, read_only=True)
        service.host.registry.register("peers.acknowledge", self.acknowledge)

    async def list(self, cursor: int = 0, limit: int = 100):
        require(0 <= cursor < 2**63 and 1 <= limit <= 100, "INVALID_REQUEST", "Choose a bounded page")
        page = await self.store.call(lambda db: rows(db,
            "SELECT rowid AS pos,* FROM peer_outgoing WHERE rowid>? ORDER BY rowid LIMIT ?", (cursor, limit+1)))
        items = []
        for row in page[:limit]:
            result = json.loads(row.pop("result_json"))
            if row["provider_id"]:
                result.update(session_id=row["session_id"], provider_id=row["provider_id"])
            items.append(dict(row, result=result))
        return {"items": items, "cursor": page[limit-1]["pos"] if len(page) > limit else None}

    async def acknowledge(self, peer_id: str, request_id: str):
        def remove(db):
            db.execute("DELETE FROM peer_outgoing WHERE peer_id=? AND request_id=? AND status!='awaiting_approval'",
                       (peer_id, request_id))
            return {"acknowledged": bool(db.changes())}
        result = await self.store.call(remove, transaction=True)
        if result["acknowledged"]:
            self.service.notify()
        return result

    async def track(self, conn, operation, params, response):
        pid = params.get("project_id") or params.get("definition", {}).get("project_id")
        identity = response["request_id"]
        def insert(db):
            db.execute("""INSERT OR IGNORE INTO peer_outgoing(peer_id,project_id,request_id,operation,session_id,
                          provider_id,status,result_json,created_at)
                          SELECT ?,?,?,?,?,?,'awaiting_approval',?,? WHERE EXISTS
                          (SELECT 1 FROM remote_projects WHERE remote_peer_id=? AND remote_project_id=?)""",
                       (conn.peer_id, pid, identity, operation, params.get("session_id"), params.get("provider_id"),
                        encode(response), now_ms(), conn.peer_id, pid))
            return db.changes()
        if await self.store.call(insert, transaction=True):
            self.service.notify()
            # The owner can decide before the original request reaches this side.
            self.service.network.task(self.refresh(conn, identity))

    async def record(self, peer_id, decision):
        if decision.get("status") not in {"approved", "rejected", "cancelled", "conflict"}:
            return
        def update(db):
            db.execute("""UPDATE peer_outgoing SET status=?,result_json=?
                          WHERE peer_id=? AND request_id=? AND status='awaiting_approval'""",
                       (decision["status"], encode(decision), peer_id, decision["request_id"]))
            return db.changes()
        if await self.store.call(update):
            self.service.notify()

    async def refresh(self, conn, identity):
        try:
            response = await conn.call("inbox.status", {"request_id": identity})
        except RuntimeFault as error:
            if error.code != "NOT_FOUND":
                raise
            response = {"request_id": identity, "status": "cancelled"}
        await self.record(conn.peer_id, response)

    async def reconcile(self, conn):
        pending = await self.store.call(lambda db: rows(db,
            "SELECT request_id FROM peer_outgoing WHERE peer_id=? AND status='awaiting_approval'", (conn.peer_id,)))
        for item in pending:
            await self.refresh(conn, item["request_id"])
