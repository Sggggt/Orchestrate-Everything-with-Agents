"""Native delegation and read-only views. A folder or fork is never a parent grant."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.cli import Thread, messages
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


@dataclass
class ChildTurn:
    root: Thread
    parent_turn: str
    model: str | None
    turn: str | None = None
    verified: asyncio.Task | None = None


class Delegation:
    """Bind each native child to the parent turn that actually spawned it."""

    def __init__(self, client):
        self.client = client
        self.children = {}
        self.interactions = {}
        self.finishing = {}

    def activity(self, root, item):
        child = item["agentThreadId"]
        if item["kind"] == "interacted" and child not in self.children:
            # Both a message and a follow-up task produce this event. A message
            # alone must not open a work turn or keep its sender waiting.
            self.interactions[child] = ChildTurn(root, root.turn, item.get("model"))
        if item["kind"] != "started":
            return
        require(child != root.id and child not in self.children, "PROVIDER_ERROR", "Unexpected child identity")
        self.children[child] = ChildTurn(root, root.turn, item.get("model"))
        self.client.child_views.roots[child] = root.id

    async def verify(self, child, work):
        # The protocol reader must remain free to receive the thread/read response.
        try:
            row = await self.client.rpc.request("thread/read", {"threadId": child, "includeTurns": False})
            data = self.client.check_codex(row, child, child=True)
            return parent(data) == work.root.id
        except (RuntimeFault, TimeoutError, KeyError, ValueError):
            return False

    async def allows(self, child, turn=None):
        work = self.children.get(child)
        if not work or not work.verified or turn is not None and work.turn != turn:
            return False
        verified = await asyncio.shield(work.verified)
        root = work.root
        return (verified and self.children.get(child) is work and root.running and not root.stopping
                and root.turn == work.parent_turn and not self.client.closed)

    async def event(self, method, params):
        child = params.get("threadId")
        if method == "turn/started" and child in self.interactions:
            self.children[child] = self.interactions.pop(child)
        work = self.children.get(child)
        if not work:
            return
        if method == "turn/started":
            work.turn = params["turn"]["id"]
            work.verified = asyncio.create_task(self.verify(child, work))
            if work.root.stopping:
                await self.client.rpc.begin("turn/interrupt", {"threadId": child, "turnId": work.turn})
        elif method == "turn/completed" and work.turn == params["turn"]["id"]:
            del self.children[child]
            if work.root.id in self.finishing and not self.pending(work.root):
                state, detail = self.finishing.pop(work.root.id)
                await work.root.finish("interrupted" if work.root.stopping else state, detail)
        elif method == "thread/tokenUsage/updated":
            await self.client.report_usage(work.root.id, child, work.model, params["tokenUsage"])

    def pending(self, root):
        return any(work.root is root for work in self.children.values())

    async def complete(self, root, state, detail):
        # Codex can report the parent's final answer before the first child turn starts.
        self.interactions = {child: work for child, work in self.interactions.items() if work.root is not root}
        if self.pending(root):
            self.finishing[root.id] = (state, detail)
        else:
            await root.finish(state, detail)

    async def interrupt(self, root):
        targets = [(key, child.turn) for key, child in self.children.items() if child.root is root and child.turn]
        if root.id not in self.finishing:
            targets.append((root.id, root.turn))
        await asyncio.gather(*(self.client.rpc.request("turn/interrupt", {"threadId": tid, "turnId": turn})
                               for tid, turn in targets))

    def clear(self):
        for child in self.children.values():
            if child.verified and not child.verified.done():
                child.verified.cancel()
        self.children.clear()
        self.interactions.clear()
        self.finishing.clear()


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
            current = self.client.check_codex(response, identity, metadata=True, child=identity != root)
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
        params = {"sourceKinds": ["subAgentThreadSpawn"], "limit": 100}
        if self.client.executor:
            # The native V2 listing hides spawned tasks unless the parent is selected.
            params["parentThreadId"] = target
        else:
            params["cwd"] = str(self.client.directory)
        if cursor:
            params["cursor"] = cursor
        page = await self.client.rpc.request("thread/list", params)
        items = []
        for row in page["data"]:
            if (parent(row) == target and row["id"] not in {target, thread_id} and row.get("cwd")
                    and self.client.child_directory(row)):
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
