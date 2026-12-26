"""Wait for a specific conversation to accept a not-yet-sent group mention."""

import asyncio
import json

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, event, now_ms, one, rows


class WakeGate:
    """One exact worker/thread, or one peer connection/projection."""

    def __init__(self):
        self.queue = {}
        self.closed = False

    def signal(self, *, close=False):
        self.closed |= close
        first = next(iter(self.queue.values()), None)
        if first:
            first.set()

    def acknowledge(self, key):
        signal = self.queue.get(key)
        if signal:
            self.queue[key] = None
            signal.set()

    async def deliver(self, key, attempt, pending):
        # Each waiter can be acknowledged independently, even behind a busy head.
        queued = bool(self.queue)
        signal = self.queue[key] = asyncio.Event()
        try:
            if queued and not await pending():
                return "delivered"
            while self.queue[key] is not None:
                require(not self.closed, "LOGIN_CHANGED", "Conversation disconnected")
                signal.clear()
                if next(iter(self.queue)) == key:
                    result = await attempt()
                    if result != "busy":
                        return result
                    if not queued:
                        if not await pending():
                            return "delivered"
                        queued = True
                await signal.wait()
            return "delivered"
        finally:
            head = next(iter(self.queue)) == key
            del self.queue[key]
            if head:
                self.signal()


def unread(db, message_id, member_id):
    return one(db, """SELECT 1 FROM participant_deliveries
        WHERE message_id=? AND member_id=? AND read_at IS NULL""", (message_id, member_id)) is not None


def acknowledge(db, member, *, position=None, message_id=None):
    """Update the exact deliveries and their notices in the caller's transaction."""
    if member.get("registration_no"):
        recipients = "SELECT id FROM external_members WHERE registration_no=? AND session_id=?"
        params = (member["registration_no"], member["session_id"])
    else:
        recipients, params = "SELECT ?", (member["member_id"],)
    if message_id is None:
        match = "message_id IN (SELECT id FROM messages WHERE session_id=? AND position<=?)"
        params += (member["session_id"], position)
    else:
        match = "message_id=?"
        params += (message_id,)
    changed = rows(db, f"""UPDATE participant_deliveries SET read_at=? WHERE read_at IS NULL
        AND member_id IN ({recipients}) AND {match} RETURNING message_id,member_id""", (now_ms(), *params))
    if not changed:
        return []
    notices = rows(db, """SELECT m.id,json_extract(d.value,'$.member_id') AS member_id
        FROM json_each(?) d JOIN messages m ON m.id=json_extract(d.value,'$.message_id')
        WHERE EXISTS (SELECT 1 FROM json_each(m.issues_json) i
          WHERE json_extract(i.value,'$.target')=json_extract(d.value,'$.member_id')
          AND json_extract(i.value,'$.reason') IN ('WAKE_PENDING','WAKE_EXTERNAL'))""", (encode(changed),))
    for item in notices:
        update_receipt(db, item["id"], item["member_id"], "delivered")
    return [(d["message_id"], d["member_id"]) for d in changed]


def update_receipt(db, message_id, member_id, status, code=None):
    row = one(db, "SELECT project_id,session_id,issues_json FROM messages WHERE id=?", (message_id,))
    if not row or status in ("WAKE_PENDING", "WAKE_EXTERNAL") and not unread(db, message_id, member_id):
        return False
    issues = [i for i in json.loads(row["issues_json"])
              if not (i.get("target") == member_id and i["reason"] in ("WAKE_PENDING", "WAKE_EXTERNAL"))]
    if status != "delivered":
        issue = {"field": "external_mentions", "target": member_id, "reason": status}
        if code:
            issue["code"] = code
        issues.append(issue)
    db.execute("UPDATE messages SET issues_json=? WHERE id=?", (encode(issues), message_id))
    event(db, "message.wake_changed", project_id=row["project_id"], session_id=row["session_id"],
          data={"message_id": message_id, "member_id": member_id})
    return True
