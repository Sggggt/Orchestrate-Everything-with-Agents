"""Local echo adapter. Its conversations live only in this project worker."""

from uuid import uuid4

from oea import RuntimeFault
from oea.plugins.providers.api import AgentProvider


class Provider(AgentProvider):
    def __init__(self, **context):
        super().__init__(**context)
        self.threads = {}

    async def new(self, context_window=None):
        # Replace this with native creation in self.directory.
        thread_id = uuid4().hex
        self.threads[thread_id] = []
        return await self.resolve(thread_id)

    def _items(self, thread_id):
        if thread_id not in self.threads:
            raise RuntimeFault("NOT_FOUND", "Conversation unavailable in this project.")
        return self.threads[thread_id]

    async def resolve(self, thread_id):
        self._items(thread_id)
        return {"thread_id": thread_id, "state": "idle"}

    async def prepare(self, thread_id):
        # Acquire the exact native writer here before the Host sends any text.
        return await self.resolve(thread_id)

    async def history(self, thread_id, cursor=None):
        items = self._items(thread_id)
        end = len(items)
        if cursor is not None:
            if not (cursor.isascii() and cursor.isdigit() and len(cursor) <= 18
                    and 0 < int(cursor) <= end):
                raise RuntimeFault("INVALID_REQUEST", "Invalid history cursor.")
            end = int(cursor)
        start = max(0, end - 20)
        return {"thread_id": thread_id, "state": "idle", "items": items[start:end],
                "cursor": str(start) if start else None}

    async def _record(self, thread_id, source, text):
        items = self._items(thread_id)
        items.append({"id": uuid4().hex, "role": "user", "text": text})
        items.append({"id": uuid4().hex, "role": "assistant",
                      "text": f"[demo] {source}"})
        await self.emit({"kind": "provider", "thread_id": thread_id})
        return {"state": "idle"}

    async def send(self, thread_id, text):
        return await self._record(thread_id, "private", text)

    async def wake(self, thread_id, message):
        # Record the mention privately. Only the Agent can decide to post a reply.
        return await self._record(thread_id, "group mention", message["content"])
