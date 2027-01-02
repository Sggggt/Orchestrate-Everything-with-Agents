"""Deterministic Provider v2 example. Each worker holds only its own conversations."""

from base64 import b64decode

from oea import RuntimeFault
from oea.plugins.providers.activity import activity
from oea.plugins.providers.api import AgentProvider
from oea.plugins.providers.cli import Thread, identity
from oea.plugins.providers.options import BaseControls, selection
from oea.plugins.providers.prompts import Prompt


class Provider(AgentProvider):
    native_id_field = "thread_id"
    controls_type = BaseControls
    chunked_messages = False
    closed = False

    def __init__(self, **context):
        super().__init__(**context)
        self.threads = {}

    async def new(self, context_window=None):
        thread = Thread(self, identity(), "Text review")
        thread.window = context_window
        thread.effort = "brief"
        thread.children = {}
        self.threads[thread.id] = thread
        return thread.summary()

    def _thread(self, thread_id):
        if thread_id not in self.threads:
            raise RuntimeFault("NOT_FOUND", "This conversation is not in this worker.")
        return self.threads[thread_id]

    async def resolve(self, thread_id):
        thread = self._thread(thread_id)
        return dict(thread.summary(), empty=not thread.items)

    async def prepare(self, thread_id):
        if self._thread(thread_id).running:
            raise RuntimeFault("PROVIDER_BUSY", "Finish or stop the previous review.")
        return await self.resolve(thread_id)

    async def history(self, thread_id, cursor=None):
        return await self._thread(thread_id).history(cursor)

    async def controls(self, thread_id):
        thread = self._thread(thread_id)
        sizes = {"": "All text", "256": "256", "1024": "1024"}
        value = str(thread.window or "")
        sizes.setdefault(value, value)
        return {
            "editable": not thread.running,
            "can_resume": True,
            "effort": selection(thread.effort, {"brief": "Brief", "detailed": "Detailed"}),
            "window": selection(value, sizes),
            "context_window": thread.window,
            "notice": "One character per token. A smaller window counts the end of the text.",
        }

    async def configure(self, thread_id, option, value):
        thread = self._thread(thread_id)
        if thread.running:
            raise RuntimeFault("PROVIDER_BUSY", "Finish the current review first.")
        # Desktop offers presets. Android also accepts a numeric window or a blank default.
        if option == "window":
            if value and not (value.isascii() and value.isdecimal() and 0 < int(value) < 2**31
                              and value == str(int(value))):
                raise RuntimeFault("INVALID_REQUEST", "Choose a positive window size.")
            thread.window = int(value) if value else None
        elif option == "effort" and value in ("brief", "detailed"):
            thread.effort = value
        else:
            raise RuntimeFault("INVALID_REQUEST", "Choose an available setting.")
        await self.emit({"kind": "provider.controls", "thread_id": thread_id})
        return await self.controls(thread_id)

    async def send(self, thread_id, text, images=()):
        thread = self._thread(thread_id)
        thread.image_bytes = sum(len(b64decode(image["data"], validate=True)) for image in images)
        thread.items.append({"id": identity(), "role": "user", "text": text,
                             "image_ids": [image["artifact_id"] for image in images]})
        request = identity()
        thread.pending[request] = Prompt(request, "Choose a measurement.", {}, {}, business_input=True,
                                         questions=[{"id": "unit", "label": "Unit", "required": True, "secret": False,
                                                     "choices": [{"id": "lines", "name": "Lines"},
                                                                 {"id": "characters", "name": "Characters"}]}])
        thread.state, thread.running = "waiting", True
        await thread.changed()
        return {"state": thread.state}

    async def wake(self, thread_id, message, images=()):
        # Keep the review in the original conversation. Do not publish it to the group.
        return await self.send(thread_id, message["content"], images)

    async def stop(self, thread_id):
        thread = self._thread(thread_id)
        if not thread.pending:
            raise RuntimeFault("NOT_FOUND", "No review is waiting.")
        await thread.finish("interrupted")
        return {"state": thread.state}

    async def approve(self, thread_id, request_id, allow, session, answers):
        thread = self._thread(thread_id)
        if request_id not in thread.pending:
            raise RuntimeFault("NOT_FOUND", "This question is no longer active.")
        result = thread.pending[request_id].reply(allow, session, answers)
        if not allow:
            return await self.stop(thread_id)
        del thread.pending[request_id]
        thread.state = "running"
        unit = result["answers"]["unit"]["answers"][0]
        text = thread.items[-1]["text"]
        sample = text[-thread.window:] if thread.window else text
        count = len(sample.splitlines()) if unit == "lines" else len(sample)
        report = f"{unit}: {count}"
        if thread.effort == "detailed":
            report += f" · input characters: {len(text)} · image bytes: {thread.image_bytes}"

        child_id = identity()
        thread.children[child_id] = {"id": child_id, "parent_id": thread_id, "title": f"Count {unit}",
                                     "state": "completed", "items": [
                                         {"id": identity(), "role": "user", "text": f"Count {unit}."},
                                         {"id": identity(), "role": "assistant", "text": report}]}
        step = activity(child_id, "tool", "Local counter", report, state="completed")
        await thread.progress(dict(step, child_ids=[child_id]))
        await thread.changed(report)
        await thread.finish("idle")
        return {"state": thread.state}

    async def children(self, thread_id, parent_id=None, cursor=None):
        rows = self._thread(thread_id).children
        if parent_id and parent_id != thread_id:
            if parent_id not in rows:
                raise RuntimeFault("NOT_FOUND", "Unknown parent.")
            return {"thread_id": thread_id, "items": []}
        if cursor is not None and cursor not in rows:
            raise RuntimeFault("INVALID_REQUEST", "Unknown child cursor.")
        keys = list(rows)
        end = len(keys) if cursor is None else keys.index(cursor)
        start = max(0, end - 20)
        return {"thread_id": thread_id, "cursor": keys[start] if start else None,
                "items": [{k: v for k, v in rows[key].items() if k != "items"} for key in keys[start:end]]}

    async def child_history(self, thread_id, child_id, cursor=None):
        rows = self._thread(thread_id).children
        if child_id not in rows or cursor is not None:
            raise RuntimeFault("NOT_FOUND", "Unknown child or page.")
        return dict(rows[child_id], thread_id=thread_id, read_only=True, cursor=None)
