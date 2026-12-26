"""Wait for a specific conversation to accept a not-yet-sent group mention."""

import asyncio
import json

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, event, one


class WakeGate:
    """One exact worker/thread, or one peer connection/projection."""

    def __init__(self):
        self.serial = asyncio.Lock()
        self.changed = asyncio.Event()
        self.closed = False

    def signal(self, *, close=False):
        self.closed |= close
        self.changed.set()
        self.changed = asyncio.Event()

    async def deliver(self, attempt, pending, *, external=False):
        # Keep waiting outside the normal conversation lock. Approval and stop
        # must still be usable, and subsequent mentions must stay in order.
        queued = self.serial.locked()
        if queued:
            await pending()
        async with self.serial:
            delay = 1
            while True:
                require(not self.closed, "LOGIN_CHANGED", "Conversation disconnected")
                signal = self.changed
                result = await attempt()
                if result != "busy":
                    return result
                if not queued:
                    await pending()
                    queued = True
                if external:
                    # An independent Codex window cannot emit completion events
                    # to this worker. Recheck only while there is a waiting @.
                    try:
                        await asyncio.wait_for(signal.wait(), delay)
                    except TimeoutError:
                        delay = min(delay * 2, 30)
                else:
                    await signal.wait()


def update_receipt(db, message_id, member_id, status, code=None):
    row = one(db, "SELECT project_id,session_id,issues_json FROM messages WHERE id=?", (message_id,))
    if not row:
        return
    issues = [i for i in json.loads(row["issues_json"])
              if not (i.get("target") == member_id and i["reason"] == "WAKE_PENDING")]
    if status != "delivered":
        issue = {"field": "external_mentions", "target": member_id, "reason": status}
        if code:
            issue["code"] = code
        issues.append(issue)
    db.execute("UPDATE messages SET issues_json=? WHERE id=?", (encode(issues), message_id))
    event(db, "message.wake_changed", project_id=row["project_id"], session_id=row["session_id"],
          data={"message_id": message_id, "member_id": member_id})
