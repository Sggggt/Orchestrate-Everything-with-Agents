"""Read-only ACP child sessions announced by the current native connection."""

from hashlib import sha256
from pathlib import Path

from oea.contracts.errors import require
from oea.plugins.providers.activity import activity
from oea.plugins.providers.api import HISTORY_ROWS, history_window
from oea.plugins.providers.cli import identity, messages
from oea.storage.persistence import encode


def state(update):
    if update.get("state") == "idle":
        return {"end_turn": "completed", "cancelled": "interrupted", "error": "failed"}.get(
            update.get("stopReason"), "unknown")
    return {"running": "running", "requires_action": "waiting"}.get(update.get("state"), "unknown")


class ACPChildren:
    """The parent owns the writer. Never load, resume or prompt a child directly."""

    def __init__(self, **options):
        super().__init__(**options)
        self.child_sessions = {}

    def _inside(self, child):
        directories = child.get("additionalDirectories") or []
        if not isinstance(directories, list):
            return False
        if child.get("cwd") is not None:
            directories = [child["cwd"], *directories]
        root = self.directory.resolve()
        return all(isinstance(p, str) and Path(p).is_absolute() and Path(p).resolve().is_relative_to(root)
                   for p in directories)

    def _root(self, sid):
        # A parent must be known before a child is registered. An existing ID can
        # never acquire another parent, so a valid chain cannot contain a cycle.
        while sid in self.child_sessions:
            child = self.child_sessions[sid]
            if not child["allowed"]:
                return None
            sid = child["parent_id"]
        return sid if sid in self.threads else None

    @staticmethod
    def _summary(child):
        return {"id": child["id"], "parent_id": child["parent_id"],
                "title": (child.get("title") or "Agent")[:120], "state": state(child.get("state") or {})}

    async def children(self, thread_id, parent_id=None, cursor=None):
        parent_id = parent_id or thread_id
        require(self._root(parent_id) == thread_id, "NOT_FOUND", "Group unavailable")
        offset = int(cursor) if cursor else 0
        require(offset >= 0, "INVALID_REQUEST", "Invalid cursor")
        available = [item for item in self.child_sessions.values() if item["parent_id"] == parent_id and item["allowed"]]
        end = offset + HISTORY_ROWS
        return {"thread_id": thread_id, "items": [self._summary(item) for item in available[offset:end]],
                "cursor": str(end) if end < len(available) else None}

    async def child_history(self, thread_id, child_id, cursor=None):
        child = self.child_sessions.get(child_id)
        require(child and self._root(child_id) == thread_id, "NOT_FOUND", "Child unavailable")
        entries = child["items"]
        end = int(cursor) if cursor else len(entries)
        require(0 <= end <= len(entries), "INVALID_REQUEST", "Invalid cursor")
        items, offset = history_window((i + 1, entries[i]) for i in range(end - 1, -1, -1))
        return dict(self._summary(child), thread_id=thread_id, read_only=True, items=items,
                    cursor=str(offset) if offset else None)

    async def child_update(self, sid, update, tool_view):
        kind = update["sessionUpdate"]
        root = self._root(sid)
        if kind == "subagent_update":
            if root is None:
                return True
            target = update.get("sessionId")
            if not isinstance(target, str) or not 0 < len(target) <= 256 or target == sid or target in self.threads:
                return True
            entry = self.child_sessions.setdefault(target, {"id": target, "parent_id": sid, "items": [],
                                                          "records": {}, "allowed": False})
            if entry["parent_id"] != sid:
                return True
            for key in ("title", "state", "cwd", "additionalDirectories"):
                if key in update:
                    entry[key] = update[key]
            entry["allowed"] = self._inside(entry)
            if entry["allowed"] and "activity" not in entry:
                step = activity("child:" + target, "tool", "Agent")
                parent = self.threads[sid].items if sid == root else self.child_sessions[sid]["items"]
                parent.append(step)
                entry["activity"] = step
            if step := entry.get("activity"):
                step.update(child_ids=[target] if entry["allowed"] else [], state=state(entry.get("state") or {}))
            sid = target
        elif sid in self.child_sessions:
            if root is None:
                return True
            entry = self.child_sessions[sid]
            if kind in ("tool_call", "tool_call_update"):
                key = update["toolCallId"]
                prior = entry["records"].get(key)
                step = tool_view(key, update, prior or {})
                if prior is None:
                    entry["items"].append(step)
                    entry["records"][key] = step
                else:
                    prior.update(step)
            elif kind in ("agent_message_chunk", "user_message_chunk", "session_message", "session_message_chunk"):
                self._message(entry, kind, update)
            else:
                return True  # Never expose thought chunks, control data or approval prompts.
        else:
            return False
        await self.emit({"kind": "provider", "thread_id": root, "child_id": sid})
        return True

    @staticmethod
    def _message(child, kind, update):
        blocks = update.get("content") or []
        if isinstance(blocks, dict):
            blocks = [blocks]
        text = "".join(b["text"] for b in blocks if b.get("type") == "text" and b.get("text"))
        if not text:
            return
        directed = kind.startswith("session_message")
        public = (directed and update.get("senderSessionId") == child["id"]
                  and update.get("recipientSessionId") == child["parent_id"])
        role = "assistant" if public or kind == "agent_message_chunk" else "user"
        phase = "final_answer" if public else None
        entries = child["items"]
        key = update.get("messageId") or (identity() if directed else kind)
        offset = 0
        if entries and entries[-1].get("source") == key and entries[-1].get("phase") == phase:
            prior = entries.pop()
            stamp, tail = prior["id"].rsplit("-", 1)
            if kind.endswith("_chunk"):
                text = prior["text"] + text
                offset = int(tail)
            else:
                while entries and entries[-1]["id"].startswith(stamp + "-"):
                    entries.pop()
        elif directed and update.get("messageId"):
            # The same native report can be replayed on a new ACP connection.
            scope = [child["parent_id"], child["id"], phase, key]
            stamp = sha256(encode(scope).encode()).hexdigest()[:32]
        else:
            stamp = identity()
        for item in messages(role, text, stamp):
            if offset:
                item["id"] = f"{stamp}-{offset}"
                offset += len(item["text"])
            entries.append(dict(item, source=key, phase=phase))

    async def disconnected(self):
        self.child_sessions.clear()
        await super().disconnected()
