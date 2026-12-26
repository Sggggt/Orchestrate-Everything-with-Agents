"""Read-only app-server views. A thread name, folder or fork is never a parent grant."""

from pathlib import Path

from oea.contracts.errors import require
from oea.plugins.providers.cli import messages
from oea.plugins.providers.api import HISTORY_CHARACTERS
from .activity import codex_activity


def parent(data):
    if data.get("forkedFromId"):
        return None
    source = data.get("source")
    agent = source.get("subAgent") if isinstance(source, dict) else None
    spawn = agent.get("thread_spawn") if isinstance(agent, dict) else None
    prior = spawn.get("parent_thread_id") if isinstance(spawn, dict) else None
    current = data.get("parentThreadId")
    if current and prior and current != prior:
        return None
    return current or prior


def summary(data):
    state = {"active": "running", "idle": "completed", "systemError": "failed"}
    return {"id": data["id"], "parent_id": parent(data),
            "title": (data.get("agentNickname") or data.get("agentRole") or "Agent")[:120],
            "state": state.get(data["status"]["type"], "unknown")}


class ChildViews:
    def __init__(self, client):
        self.client = client
        self.roots = {}
        self.live = {}

    async def verify(self, root, identity):
        """Walk the lineage using metadata, before fetching any turns."""
        seen, selected = set(), None
        while True:
            require(isinstance(identity, str) and 0 < len(identity) <= 256 and identity not in seen,
                    "NOT_FOUND", "Child conversation unavailable")
            seen.add(identity)
            response = await self.client.rpc.request("thread/read", {"threadId": identity, "includeTurns": False})
            current = self.client.check_codex(response, identity)
            selected = selected or current
            if identity == root:
                break
            identity = parent(current)
        for child in seen - {root}:
            self.roots[child] = root
        return selected

    async def children(self, thread_id, parent_id=None, cursor=None):
        await self.client.connect()
        target = parent_id or thread_id
        await self.verify(thread_id, target)
        params = {"sourceKinds": ["subAgentThreadSpawn"], "cwd": str(self.client.directory), "limit": 100}
        if cursor:
            params["cursor"] = cursor
        page = await self.client.rpc.request("thread/list", params)
        items = []
        for row in page["data"]:
            if (parent(row) == target and row["id"] not in {target, thread_id} and row.get("cwd")
                    and Path(row["cwd"]) == self.client.directory):
                self.roots[row["id"]] = thread_id
                items.append(summary(row))
        return {"thread_id": thread_id, "items": items, "cursor": page.get("nextCursor")}

    async def history(self, thread_id, child_id, cursor=None):
        require(child_id != thread_id, "NOT_FOUND", "Child conversation unavailable")
        await self.client.connect()
        data = await self.verify(thread_id, child_id)
        params = {"threadId": child_id, "itemsView": "full", "limit": 8, "sortDirection": "desc"}
        if cursor:
            params["cursor"] = cursor
        page = await self.client.rpc.request("thread/turns/list", params)
        entries = []
        live = self.live.get(child_id) if not cursor else None
        for turn in reversed(page["data"]):
            for item in turn["items"]:
                key = f"{turn['id']}-{item['id']}"
                if item["type"] in {"userMessage", "agentMessage"}:
                    role, text = self.client.visible_message(item)
                    if text:
                        for part in messages(role, text, key, item.get("startedAtMs")):
                            entries.append(dict(part, phase=item.get("phase")))
                    if live and live[0] == item["id"]:
                        live = None
                elif step := codex_activity(turn["id"], item, thread_id=child_id):
                    if step["kind"] != "reasoning" or step["text"]:
                        entries.append(step)
        result = summary(data)
        if not cursor and page["data"] and result["state"] != "running":
            result["state"] = {"inProgress": "running", "completed": "completed", "failed": "failed",
                               "interrupted": "interrupted"}.get(page["data"][0]["status"], result["state"])
        return dict(result, thread_id=thread_id, items=entries, cursor=page.get("nextCursor"),
                    live=live[1] if live else "", read_only=True)

    async def event(self, method, params):
        if method == "thread/started":
            data = params["thread"]
            target = parent(data)
            root = self.roots.get(target, target)
            if root not in self.client.threads or not data.get("cwd") or Path(data["cwd"]) != self.client.directory:
                return
            child = data["id"]
            self.roots[child] = root
        else:
            child = params.get("threadId")
            root = self.roots.get(child)
            if not root:
                return
            if method == "item/agentMessage/delta":
                key, text = self.live.get(child, (None, ""))
                key2 = params["itemId"]
                self.live[child] = key2, ((text if key == key2 else "") + params["delta"])[-HISTORY_CHARACTERS:]
            elif method == "turn/completed" or method == "item/completed" and params["item"]["type"] == "agentMessage":
                self.live.pop(child, None)
            elif method not in {"turn/started", "item/started", "item/completed", "thread/status/changed"}:
                return
        await self.client.emit({"kind": "provider", "thread_id": root, "child_id": child})
