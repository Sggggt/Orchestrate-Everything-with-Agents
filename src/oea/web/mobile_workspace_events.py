"""Observe one platform view and its current transient model attempt."""

import asyncio
from contextlib import aclosing

from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import one, rows
from oea.web.mobile_activity import activities, summary


ENDINGS = {"run.completed", "run.cancelled", "run.failed", "run.waiting", "run.needs_review"}
EVENT_PAGE = 128


async def stop_task(task):
    # Keep cancellation of the caller distinct from stopping its child.
    task.cancel()
    await asyncio.wait({task})
    if not task.cancelled():
        task.result()


class Subscription:
    def __init__(self, host, emit, active, request, board, run, cursor, *, message_view, peer_id=None):
        self.host, self.emit, self.active = host, emit, active
        self.project_id, self.session_id = request.project_id, request.session_id
        self.instance_id, self.board = request.instance_id, board
        self.peer_id = peer_id
        self.group = request.group and not self.instance_id
        self.message_view = message_view
        self.cursor = cursor
        self.run_id = run["id"] if run and run["state"] in {"accepted", "running"} else None
        self.listener = asyncio.create_task(self._listen())

    async def close(self):
        await stop_task(self.listener)

    async def _changed(self, area):
        if self.active():
            event = {"kind": "changed", "area": area, "project_id": self.project_id, "session_id": self.session_id}
            if area == "history":
                event["instance_id"] = self.instance_id
            await self.emit(event)

    async def _progress(self, run_id):
        pending = set()
        wake = asyncio.Event()

        def output(identity):
            pending.add(identity)
            wake.set()

        async def forward():
            while self.active() and self.run_id == run_id:
                await wake.wait()
                await asyncio.sleep(0.08)  # Coalesce bursts without backpressuring the process.
                batch = tuple(pending)
                pending.clear()
                wake.clear()
                items = await self.host.store.call(lambda db: activities(db, self.host, [run_id], action_ids=batch))
                for item in items:
                    if self.run_id == run_id:
                        await self._activity(item)

        observers = self.host.command_sessions.output_observers
        observers.setdefault(run_id, set()).add(output)
        forwarding = asyncio.create_task(forward())
        try:
            async with aclosing(self.host.events(run_id)) as stream:
                async for frame in stream:
                    if not self.active() or self.run_id != run_id:
                        return
                    if frame["kind"] == "model.delta":
                        await self.emit({"kind": "delta", "project_id": self.project_id, "session_id": self.session_id,
                            "instance_id": self.instance_id, "run_id": run_id,
                            "attempt_id": frame["attempt_id"], "sequence": frame["sequence"], "text": frame["text"]})
                    elif frame["kind"] == "model.summary":
                        first = frame["sequence"] == 1
                        await self._activity(summary(frame["action_id"], frame["text"] if first else "",
                                                     "running", frame["sequence"]), None if first else frame["text"])
                    elif frame["kind"] == "resync":
                        await self._changed("history")
                    elif frame["kind"] == "run.snapshot":
                        # A model may have started between accepting the work and subscribing.
                        live = self.host.models.streams.active.get(run_id)
                        if live and (live["sequence"] or live["attempt_id"] in self.host.models.public_summaries):
                            await self._changed("history")
        except (OSError, asyncio.TimeoutError):
            return
        except RuntimeFault as error:
            if error.code not in {"NOT_FOUND", "STORE_CLOSED"}:
                raise
        finally:
            observers[run_id].discard(output)
            if not observers[run_id]:
                observers.pop(run_id)
            await stop_task(forwarding)

    async def _activity(self, item, delta=None):
        if self.active():
            frame = {"kind": "activity", "project_id": self.project_id, "session_id": self.session_id,
                     "instance_id": self.instance_id, "activity": self.host.redact(item)}
            if delta is not None:
                frame["delta"] = delta
            await self.emit(frame)

    def _read(self, db):
        # Advance past unrelated notifications too. Only take the event fields
        # needed for invalidation, never project business payloads onto the wire.
        end = one(db, "SELECT COALESCE(MAX(position),0) AS pos FROM events")["pos"]
        events = rows(db, """SELECT position,kind,session_id,instance_id,run_id,
            CASE WHEN kind GLOB 'action.*' THEN json_extract(data_json,'$.action_id')
                 WHEN kind='command.settled' THEN json_extract(data_json,'$.command_session_id') END AS action_id,
            CASE WHEN kind='message.accepted' THEN json_extract(data_json,'$.board_id') END AS board_id,
            CASE WHEN kind='message.accepted' THEN json_extract(data_json,'$.message_id') END AS message_id
            FROM events e WHERE position>? AND position<=? AND source='platform'
            AND ((project_id=? AND (session_id=? OR kind GLOB 'session.*' OR kind GLOB 'agent.*' OR kind='project.deleted'))
                 OR (project_id IS NULL AND (kind GLOB 'agent.*' OR kind IN ('model.saved','model.removed')
                OR (kind IN ('plugin.saved','plugin.removed') AND json_extract(data_json,'$.id') GLOB 'provider-*'))))
            AND (instance_id IS NULL OR EXISTS(SELECT 1 FROM instances i WHERE i.id=e.instance_id AND i.purpose='work'))
            AND (run_id IS NULL OR EXISTS(SELECT 1 FROM runs r WHERE r.id=e.run_id
                AND r.workflow_run_id IS NULL AND r.root_workflow_run_id IS NULL
                AND (? IS NULL OR (r.origin_peer_id=? AND r.source_message_id IS NULL AND r.parent_run_id IS NULL))))
            ORDER BY position LIMIT ?""", (self.cursor, end, self.project_id, self.session_id,
                                            self.peer_id, self.peer_id, EVENT_PAGE))
        if self.instance_id:
            actions = {e["action_id"]: e for e in events if e["instance_id"] == self.instance_id and e["action_id"]}
            if actions:
                for item in activities(db, self.host, {e["run_id"] for e in actions.values()}, action_ids=actions):
                    actions[item["id"]]["activity"] = item
        if self.group:
            # Only committed public board messages can cross into group chat. An
            # individual run's model stream may contain private work or tool input.
            for event in events:
                if event["board_id"] == self.board:
                    row = one(db, """SELECT * FROM messages WHERE id=? AND board_id=? AND project_id=?
                              AND session_id=? AND root_workflow_run_id IS NULL""",
                              (event["message_id"], self.board, self.project_id, self.session_id))
                    if row:
                        event["message"] = self.message_view(self.host.messages.receipt(db, row))
        return events, end

    async def _broadcast(self, message):
        body = self.host.redact(message)
        text = body.pop("text")
        for offset in range(0, len(text), 2048):
            if not self.active():
                return
            await self.emit({"kind": "chat.delta", "project_id": self.project_id,
                             "session_id": self.session_id, "message": body,
                             "sequence": offset // 2048 + 1, "text": text[offset:offset + 2048],
                             "final": offset + 2048 >= len(text)})

    def _apply(self, event, areas):
        kind, run_id = event["kind"], event["run_id"]
        if kind.startswith("session.") or kind == "project.deleted":
            areas.add("sessions")
        if kind in {"plugin.saved", "plugin.removed"}:
            areas.add("provider.list")
        if kind.startswith("agent.") or kind in {"model.saved", "model.removed"}:
            areas.add("agents")
            if self.instance_id:
                areas.add("history")
        if event["session_id"] != self.session_id:
            return
        if kind in {"member.left", "member.joined", "member.login_changed", "member.account_changed", "provider.changed"}:
            areas.add("provider.threads")
        if self.board and (event["board_id"] == self.board or kind.startswith(("member.", "message.wake_", "message.work_"))):
            areas.add("chat")
        if kind in {"instance.created", "instance.removed", "instance.model_changed", "session.mode_changed"}:
            areas.add("instances")
        if kind.startswith("run."):
            areas.add("instances")
            if kind in ENDINGS:
                areas.add("chat")
        if not self.instance_id or event["instance_id"] != self.instance_id:
            return
        if kind.startswith(("run.", "input.")) or kind in {"model.started", "model.completed", "model.failed", "instance.model_changed"}:
            areas.add("history")
        if kind in {"run.started", "run.resume_requested"} or kind == "run.accepted" and not self.run_id:
            self.run_id = run_id
        elif kind in ENDINGS and self.run_id == run_id:
            self.run_id = None

    async def _listen(self):
        progress = None
        try:
            while self.active() and self.host.opened and not self.host.closing:
                changed = self.host.changed
                events, end = await self.host.store.call(self._read)
                areas, previous = set(), self.run_id
                stop = False
                for event in events:
                    self._apply(event, areas)
                    if event.get("message"):
                        await self._broadcast(event["message"])
                    if event.get("activity"):
                        await self._activity(event["activity"])
                    if event["kind"] == "project.deleted" or (
                        event["session_id"] == self.session_id and event["kind"] == "session.deleted"
                    ):
                        stop = True
                        break
                if previous != self.run_id and progress:
                    await stop_task(progress)
                    progress = None
                if not progress and self.run_id and not stop:
                    progress = asyncio.create_task(self._progress(self.run_id))
                for area in sorted(areas):
                    await self._changed(area)
                if stop:
                    return
                self.cursor = events[-1]["position"] if len(events) == EVENT_PAGE else end
                if self.cursor == end:
                    await changed.wait()
        except (OSError, asyncio.TimeoutError):
            # The TLS connection owns reconnection and will hydrate the next view.
            return
        finally:
            if progress:
                await stop_task(progress)
