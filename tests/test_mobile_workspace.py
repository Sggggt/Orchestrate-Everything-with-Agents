"""Paired user operations on an isolated Host, graphs and deterministic model."""

import asyncio
import base64
from io import BytesIO

from PIL import Image
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from oea import AgentDefinition, ApplicationBinding, Completion, Instructions, Manager, MessageSpec, Model, Tools, WorkflowBuilder
from oea.contracts.applications import ApplicationRun, ConversationCreate
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.web.mobile_workspace import PAGE_SIZE, Workspace


class MobileModel:
    def __init__(self):
        self.calls = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.question = False
        self.answer = "Done"

    async def complete(self, model, messages, *, emit, **kwargs):
        self.messages = messages
        self.calls += 1
        usage = {"prompt_tokens": 30, "completion_tokens": 10}
        if self.question and self.calls == 1:
            tool = {"id": "format", "type": "function", "function": {"name": "wait_for_input",
                    "arguments": json.dumps({"mode": "human", "prompt": "Choose a format"})}}
            return Completion(tool_calls=(tool,), finish_reason="tool_calls", usage=usage)
        await emit({"kind": "model.delta", "text": self.answer[:2]})
        self.started.set()
        await self.release.wait()
        await emit({"kind": "model.delta", "text": self.answer[2:]})
        return Completion(text=self.answer, usage=usage)


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = MobileModel()
        self.host = await self.enterAsyncContext(Host(Path(tmp.name) / "host", model_api=self.model))
        self.addCleanup(self.model.release.set)
        self.events = asyncio.Queue()
        self.connected = True
        self.phone = self.connect()
        self.call = self.phone.call
        self.project = {"project_id": "p"}
        folder = Path(tmp.name) / "project"
        folder.mkdir()
        await self.host.projects.create("Sample", folder=folder, **self.project)
        profile = await self.host.model_profiles.save("Example", Model(base_url="https://example.invalid", model="fixture"))
        self.model_ref = profile["id"]
        self.agent = AgentDefinition(**self.project, id="worker", name="Editor", description="Review",
            instructions=Instructions(system="Private configuration"), tools=Tools(loading="eager"),
            manager=Manager(model_ref=self.model_ref), model_ref=self.model_ref)
        await self.host.agents.save(self.agent)
        session = await self.call("session.create", {**self.project, "key": uuid4().hex, "name": "General"})
        self.chat = dict(self.project, session_id=session["id"])
        instance = await self.call("instance.create", dict(self.chat, agent_id="worker", name="First", key=uuid4().hex))
        self.thread = dict(self.chat, instance_id=instance["id"])

    async def test_images_reach_private_and_directed_group_model_inputs(self):
        data = BytesIO()
        Image.new("RGB", (16, 24)).save(data, format="PNG")
        raw, key = data.getvalue(), uuid4().hex
        async def chunk(offset, value, final):
            return await self.call("image.upload", dict(self.chat, key=key, offset=offset,
                data=base64.b64encode(value).decode(), final=final))
        await chunk(0, raw[:20], False)
        with self.assertRaises(RuntimeFault):
            await chunk(21, raw[20:], True)
        image = (await chunk(20, raw[20:], True))["id"]
        self.assertEqual((await self.call("image.read", dict(self.chat, image_id=image)))["data"],
                         base64.b64encode(raw).decode())
        preview = await self.call("image.read", dict(self.chat, image_id=image, thumbnail=True))
        with Image.open(BytesIO(base64.b64decode(preview["data"]))) as thumb:
            self.assertEqual(thumb.format, "PNG")
        other = await self.call("session.create", dict(self.project, name="Other", key=uuid4().hex))
        with self.assertRaises(RuntimeFault):
            await self.call("image.read", dict(self.project, session_id=other["id"], image_id=image))
        with self.assertRaises(RuntimeFault):
            await chunk(0, b"invalid", True)
        for group in (False, True):
            params = dict(text="", key=uuid4().hex, image_ids=[image])
            if group:
                receipt = await self.call("chat.send", dict(self.chat, **params, mentions=[self.thread["instance_id"]]))
                row = (await self.call("chat", self.chat))["items"][-1]
                self.assertEqual(row["image_ids"], [image])
                run_id = (await self.host.store.call(lambda db: db.execute(
                    "SELECT run_id FROM deliveries WHERE message_id=?", (receipt["id"],)).fetchone()))["run_id"]
            else:
                run_id = (await self.call("run.send", dict(self.thread, **params)))["id"]
            await self.host.runs.result(run_id, timeout=15)
            images = [block["image_url"]["url"] for msg in self.model.messages if isinstance(msg["content"], list)
                      for block in msg["content"] if block["type"] == "image_url"]
            self.assertEqual(images, ["data:image/png;base64," + base64.b64encode(raw).decode()])
            history = await self.call("history", self.thread)
            self.assertNotIn("base64", json.dumps(history))
            self.assertTrue(any(row.get("image_ids") == [image] for row in history["items"]))

    def connect(self):
        phone = Workspace(self.host, "mobile_test", self.events.put, lambda: self.connected)
        self.addAsyncCleanup(phone.close)
        return phone

    async def event(self, **expected):
        async with asyncio.timeout(10):
            while True:
                event = await self.events.get()
                if all(event.get(key) == value for key, value in expected.items()):
                    return event

    async def test_scoped_pages_and_reconnect_creation_receipts(self):
        self.assertEqual((await self.call("projects", {}))["items"], [{"id": "p", "name": "Sample"}])
        self.assertEqual((await self.call("models", {}))["items"], [{"id": self.model_ref, "name": "Example"}])
        for index in range(PAGE_SIZE):
            await self.host.sessions.create("p", str(index))
        page = await self.call("sessions", self.project)
        rest = await self.call("sessions", dict(self.project, cursor=page["cursor"]))
        self.assertEqual(len(page["items"]) + len(rest["items"]), PAGE_SIZE + 1)
        self.assertIsNone(rest["cursor"])
        other = self.connect()
        for action, args in (
            ("session.create", dict(self.project, key=uuid4().hex, name="New")),
            ("instance.create", dict(self.chat, key=uuid4().hex, agent_id="worker")),
        ):
            first, replay = await asyncio.gather(self.call(action, args), other.call(action, args))
            self.assertEqual(first, replay)
            with self.assertRaises(RuntimeFault) as conflict:
                await other.call(action, dict(args, name="Different"))
            self.assertEqual(conflict.exception.code, "IDEMPOTENCY_CONFLICT")
        self.assertEqual(len((await self.call("instances", self.chat))["items"]), 2)

    async def test_model_override_is_scoped_to_one_instance_and_preserves_usage(self):
        original = (await self.call("history", self.thread))["model"]
        self.assertEqual((original["model_ref"], original["model_name"]), (None, "Example"))
        profile = await self.host.model_profiles.save("Second", Model(
            base_url="https://example.invalid", model="other", context_window_tokens=131072))
        args = dict(self.thread, revision=original["revision"], model_ref=profile["id"])
        selected = await self.call("instance.model", args)
        self.assertEqual((selected["model_name"], selected["window"]), ("Second", 131072))
        with self.assertRaises(RuntimeFault) as stale:
            await self.call("instance.model", args)
        self.assertEqual(stale.exception.code, "REVISION_CONFLICT")
        another = await self.host.sessions.create("p")
        with self.assertRaises(RuntimeFault):
            await self.call("instance.model", dict(args, session_id=another["id"], revision=selected["revision"]))
        self.assertEqual((await self.call("agents", self.project))["items"][0]["model_ref"], self.model_ref)
        run = await self.call("run.send", dict(self.thread, text="Hello", key=uuid4().hex))
        await self.host.runs.result(run["id"], timeout=10)
        page = await self.call("history", self.thread)
        self.assertEqual(page["context_usage"]["context_window_tokens"], 131072)
        self.assertEqual(page["context_usage"]["input_tokens"], 30)
        device, = (await self.host.registry.call("usage.summary", {}))["devices"]
        usage, = device["items"]
        self.assertEqual((device["id"], usage["provider"], usage["count"], usage["input_tokens"]),
                         ("local", "oea", 1, 30))
        self.assertEqual(page["usage_summary"]["items"][0]["input_tokens"], usage["input_tokens"])
        default = await self.call("instance.model", dict(args, model_ref=None, revision=selected["revision"]))
        self.assertEqual(default["model_name"], "Example")

    async def test_group_stream_only_includes_public_messages_on_the_selected_board(self):
        await self.call("watch", dict(self.chat, group=True))
        inbox = next(board for board in (await self.host.boards.list("p", session_id=self.chat["session_id"]))["items"]
                     if board["scope"] == "inbox")
        await self.host.messages.send(MessageSpec(board_id=inbox["id"], content="Private",
            notify_only=True, idempotency_key="private"))
        text = "分片" * 2100
        receipt = await self.call("chat.send", dict(self.chat, text=text, key=uuid4().hex))
        parts = [await self.event(kind="chat.delta", **self.chat) for _ in range(3)]
        self.assertEqual({p["message"]["id"] for p in parts}, {receipt["id"]})
        self.assertEqual([p["sequence"] for p in parts], [1, 2, 3])
        self.assertEqual([p["final"] for p in parts], [False, False, True])
        self.assertEqual("".join(p["text"] for p in parts), text)
        self.assertEqual([m["text"] for m in (await self.call("chat", self.chat))["items"]], [text])

    async def test_archive_and_restore_respect_scope_and_revision(self):
        session = await self.call("session.archive", dict(self.chat, archived=True))
        self.assertTrue(session["archived"])
        with self.assertRaises(RuntimeFault):
            await self.call("run.send", dict(self.thread, key=uuid4().hex, text="Skip"))
        await self.call("session.archive", dict(self.chat, archived=False))
        agent = dict(self.project, agent_id="worker", revision=1, archived=True)
        with self.assertRaises(RuntimeFault):
            await self.call("agent.archive", dict(agent, revision=8))
        saved = await self.call("agent.archive", agent)
        self.assertTrue(saved["archived"])
        self.assertFalse((await self.call("agents", self.project))["items"])
        archived = await self.call("agents", dict(self.project, archived=True))
        self.assertTrue(archived["items"][0]["archived"])
        await self.call("agent.archive", dict(agent, revision=saved["revision"], archived=False))
        self.assertTrue((await self.call("agents", self.project))["items"][0]["enabled"])
        await self.call("history", self.thread)

    async def test_settings_apply_only_displayed_changes_at_original_revision(self):
        await self.call("watch", self.chat)
        item = (await self.call("agents", self.project))["items"][0]
        self.assertEqual(set(item), {"id", "name", "description", "enabled", "revision", "model_name", "model_ref"})
        args = dict(self.project, agent_id="worker", revision=item["revision"])
        saved = await self.call("agent.update", dict(args, name="Writer", description="", enabled=False, model_ref=None))
        self.assertIsNone(saved["model_ref"])
        self.assertFalse(saved["enabled"])
        await self.event(area="agents", **self.chat)
        with self.assertRaises(RuntimeFault) as stale:
            await self.call("agent.update", dict(args, name="Stale"))
        self.assertEqual(stale.exception.code, "REVISION_CONFLICT")
        await self.host.projects.create("Other", project_id="other")
        with self.assertRaises(RuntimeFault):
            await self.call("agent.update", dict(args, project_id="other", revision=saved["revision"], enabled=True))
        restored = await self.call("agent.update", dict(args, revision=saved["revision"], model_ref=self.model_ref))
        self.assertEqual(restored["model_name"], "Example")
        actual = (await self.host.agents.get("worker"))["definition"]
        self.assertEqual(actual, self.agent.model_dump(mode="json") | {"name": "Writer", "description": "", "enabled": False})

    async def test_chat_only_public_board_delivery_routes_and_stable_older_pages(self):
        sid = self.chat["session_id"]
        await self.host.instances.create(sid, "worker", name="Second")
        await self.host.sessions.set_mode(sid, "collaborative", (await self.host.sessions.get(sid))["epoch"])
        await self.host.instances.create(sid, "worker", role="manager", name="Lead")
        member = await self.host.registry.call("members.join", self.chat, consumer_id="outside", agent_name="Peer")
        members = (await self.call("members", self.chat))["items"]
        self.assertEqual([x["id"] for x in members if x["kind"] == "manager"], ["worker"])
        self.assertIn("Editor · First", [x["name"] for x in members])
        self.assertIn(f"Peer #{member['registration_no']}", [x["name"] for x in members])
        inbox = next(board for board in (await self.host.boards.list("p", session_id=sid))["items"] if board["scope"] == "inbox")
        private = await self.host.messages.send(MessageSpec(board_id=inbox["id"], content="Private",
            notify_only=True, idempotency_key="private"))
        self.assertEqual((await self.call("chat", self.chat))["items"], [])
        await self.call("watch", self.chat)
        original = await self.call("chat.send", dict(self.chat, text="Announcement", key=uuid4().hex))
        self.assertEqual(original["delivered"], 0)
        await self.event(area="chat", **self.chat)
        args = dict(self.chat, text="Read this", key=uuid4().hex, notify_only=True,
            mentions=[self.thread["instance_id"]], external_mentions=[member["id"]], agent_mentions=["worker"],
            reply_to=original["id"])
        sent = await self.call("chat.send", args)
        self.assertEqual(sent, await self.connect().call("chat.send", args))
        self.assertEqual((sent["issues"], sent["delivered"]), ([], 3))
        rows = (await self.call("chat", self.chat))["items"]
        self.assertTrue(rows[0]["user"])
        self.assertEqual(rows[1]["reply_to"], original["id"])
        broken = await self.call("chat.send", dict(self.chat, text="Saved", key=uuid4().hex,
                                                  mentions=["missing"], reply_to=private["id"]))
        self.assertEqual((broken["delivered"], len(broken["issues"])), (0, 2))
        self.assertEqual(self.model.calls, 0)
        for index in range(5):
            await self.call("chat.send", dict(self.chat, text=str(index) * 65000, key=uuid4().hex))
        recent = await self.call("chat", self.chat)
        older = await self.call("chat", dict(self.chat, cursor=recent["cursor"]))
        entries = older["items"] + recent["items"]
        self.assertEqual(len(entries), 8)
        self.assertEqual([row["text"][0] for row in entries[-5:]], list("01234"))
        self.assertIsNone(entries[2]["reply_to"])
        self.assertEqual({issue["reason"] for issue in entries[2]["issues"]}, {"REFERENCE_UNAVAILABLE", "NOT_DELIVERED"})
        self.assertNotIn(private["id"], str(entries[2]))
        directed = await self.call("chat.send", dict(self.chat, text="Respond", key=uuid4().hex,
                                                     mentions=[self.thread["instance_id"]]))
        self.assertEqual(directed["delivered"], 1)
        run = (await self.call("history", self.thread))["run"]
        await self.host.runs.result(run["id"], timeout=10)
        last = (await self.call("chat", self.chat))["items"][-1]
        self.assertEqual(last["read"], 1)
        self.assertTrue(last["deliveries"][0]["work_accepted"])
        self.assertEqual(last["deliveries"][0]["run_state"], "completed")

    async def test_reopened_chat_preserves_delivery_and_failed_work_separately(self):
        identity = self.thread["instance_id"]
        with patch.object(self.host.runs, "_submit", side_effect=RuntimeFault("PERMISSION_DENIED", "Not accepted")):
            sent = await self.call("chat.send", dict(self.chat, text="Review", key=uuid4().hex,
                                                    mentions=[identity, "missing"]))
        view, = (await self.connect().call("chat", self.chat))["items"]
        self.assertEqual(view["issues"], sent["receipt_issues"])
        self.assertEqual(view["deliveries"], sent["deliveries"])
        self.assertEqual(view["delivered"], 1)
        delivery, = view["deliveries"]
        self.assertEqual((delivery["instance_id"], delivery["status"], delivery["work_accepted"]),
                         (identity, "delivered", False))
        issues = {issue["target"]: issue for issue in view["issues"]}
        self.assertEqual((issues[identity]["reason"], issues[identity]["code"]), ("WORK_NOT_ACCEPTED", "PERMISSION_DENIED"))
        self.assertEqual(issues["missing"]["reason"], "NOT_DELIVERED")

    async def test_stream_snapshot_reconnect_final_history_and_cancel(self):
        self.model.release.clear()
        self.model.answer = "Done" * 3000
        await self.call("watch", self.thread)
        args = dict(self.thread, text="Begin", key=uuid4().hex)
        run = await self.call("run.send", args)
        await asyncio.wait_for(self.model.started.wait(), timeout=10)
        delta = await self.event(kind="delta", instance_id=self.thread["instance_id"], run_id=run["id"])
        self.assertEqual((delta["sequence"], delta["text"]), (1, "Do"))
        await self.phone.close()
        self.assertFalse(self.host.subscribers)
        other = self.connect()
        await other.call("watch", self.thread)
        self.assertEqual((await other.call("run.send", args))["id"], run["id"])
        live = await other.call("history", self.thread)
        self.assertEqual((live["attempt_id"], live["sequence"], live["live"]), (delta["attempt_id"], 1, "Do"))
        self.assertEqual(live["items"][-1]["role"], "user")
        while not self.events.empty():
            self.events.get_nowait()
        self.model.release.set()
        await self.host.runs.result(run["id"], timeout=10)
        await self.event(area="history", **self.thread)
        history = await other.call("history", self.thread)
        self.assertNotIn("live", history)
        self.assertEqual(history["run"], {"id": run["id"], "state": "completed"})
        self.assertEqual(history["items"][-1]["text"], self.model.answer)
        self.assertEqual(self.model.calls, 1)
        self.model.release.clear()
        self.model.started.clear()
        next_run = await other.call("run.send", dict(args, key=uuid4().hex))
        await asyncio.wait_for(self.model.started.wait(), timeout=10)
        result = await other.call("run.cancel", dict(self.thread, run_id=next_run["id"]))
        self.assertEqual(result, {"id": next_run["id"], "state": "cancelled"})

    async def test_only_public_summary_streams_and_rehydrates_with_the_instance(self):
        async def complete(model, messages, *, emit, **kwargs):
            await emit({"kind": "model.summary", "text": "Part "})
            await emit({"kind": "model.summary", "text": "two"})
            self.model.started.set()
            await self.model.release.wait()
            return Completion(text="Ready", usage={"prompt_tokens": 30, "completion_tokens": 10},
                continuation={"reasoning_content": "hidden", "reasoning_details": [
                    {"type": "reasoning.encrypted", "data": "hidden"},
                    {"type": "reasoning.summary", "summary": "Part two"}]})

        self.model.release.clear()
        self.model.complete = complete
        await self.call("watch", self.thread)
        sent = await self.call("run.send", dict(self.thread, text="Check", key=uuid4().hex))
        await asyncio.wait_for(self.model.started.wait(), 10)
        first = await self.event(kind="activity")
        second = await self.event(kind="activity")
        self.assertEqual((first["activity"]["text"], second["delta"]), ("Part ", "two"))
        self.assertEqual(first["activity"]["id"], second["activity"]["id"])
        live = (await self.call("history", self.thread))["items"][-1]
        self.assertEqual((live["state"], live["text"], live["sequence"]), ("running", "Part two", 2))
        self.model.release.set()
        await self.host.runs.result(sent["id"], timeout=10)
        page = await self.call("history", self.thread)
        self.assertEqual([row["text"] for row in page["items"]], ["Check", "Part two", "Ready"])
        self.assertNotIn("hidden", json.dumps(page))

    async def test_human_reply_continues_original_graph_once(self):
        self.model.question = True
        run = await self.call("run.send", dict(self.thread, text="Ask me", key=uuid4().hex))
        async with asyncio.timeout(10):
            while True:
                signal = self.host.run_signal(run["id"])
                waiting = (await self.call("history", self.thread))["run"]
                if waiting["state"] == "waiting":
                    break
                self.assertIn(waiting["state"], {"accepted", "running"}, waiting)
                await signal.wait()
        self.assertEqual(waiting["prompt"], "Choose a format")
        args = dict(self.thread, run_id=run["id"], request_id=waiting["request_id"], text="CSV", key=uuid4().hex)
        with self.assertRaises(RuntimeFault):
            await self.call("input.reply", dict(args, request_id="unknown"))
        self.assertEqual((await self.call("input.reply", args))["id"], run["id"])
        await self.host.runs.result(run["id"], timeout=10)
        replay = await self.connect().call("input.reply", args)
        self.assertEqual(replay, {"id": run["id"], "state": "completed"})
        history = await self.call("history", self.thread)
        self.assertEqual([row["text"] for row in history["items"] if row["role"] != "activity"],
                         ["Ask me", "CSV", self.model.answer])
        tools = [row for row in history["items"] if row["role"] == "activity"]
        self.assertEqual([(row["title"], row["state"]) for row in tools], [("wait_for_input", "completed")])

    async def test_foreign_oap_workflow_and_session_ids_cannot_read_control_or_subscribe(self):
        await self.call("watch", self.thread)
        app = (await self.host.applications.create("Sample app"))["application"]["id"]
        binding = await self.host.applications.bind(ApplicationBinding(app_id=app, project_id="p", agent_id="worker"))
        conversation = await self.host.oap.create_conversation(app, ConversationCreate(binding_id=binding["id"]), "create")
        application = await self.host.oap.submit(app, conversation["id"], ApplicationRun(input="App only"), "work")
        await self.host.runs.result(application.id, timeout=10)
        graph = (WorkflowBuilder().node("start", "start").node("work", "agent", agent_id="worker", input="Private")
            .node("end", "end", outputs={"answer": "{{nodes.work.text}}"}).connect("start", "work").connect("work", "end"))
        workflow = await self.host.workflows.create("p", "Isolated", graph.build())
        execution = await self.host.workflows.run(workflow["id"], {}, "work", project_id="p")
        await self.host.workflows.result(execution["id"], project_id="p", timeout=10)
        worker = (await self.host.instances.directory("p", session_id=execution["session_id"]))["items"][0]
        self.assertEqual([s["id"] for s in (await self.call("sessions", self.project))["items"]], [self.chat["session_id"]])
        self.assertTrue(self.events.empty())
        for instance in [await self.host.instances.get(application.instance_id), worker]:
            forbidden = dict(self.project, session_id=instance["session_id"])
            for action in ("chat", "members", "instances", "watch"):
                with self.subTest(action=action), self.assertRaises(RuntimeFault):
                    await self.call(action, forbidden)
            for scope in (self.chat, forbidden):
                thread = dict(scope, instance_id=instance["id"])
                with self.assertRaises(RuntimeFault):
                    await self.call("history", thread)
                with self.assertRaises(RuntimeFault):
                    await self.call("run.send", dict(thread, key=uuid4().hex, text="Work"))
        with self.assertRaises(RuntimeFault):
            await self.call("run.cancel", dict(self.thread, run_id=application.id))
        with self.assertRaises(RuntimeFault):
            await self.call("history", dict(self.thread, project_id="unknown"))
        # A legacy migration may retain both kinds of work under one ordinary
        # instance. Its run ownership still excludes workflow turns.
        def mix_legacy_turns(db):
            for table in ("runs", "conversation"):
                db.execute(f"UPDATE {table} SET instance_id=? WHERE instance_id=?",
                           (self.thread["instance_id"], worker["id"]))
        await self.host.store.call(mix_legacy_turns, transaction=True)
        mixed = await self.call("history", self.thread)
        self.assertIsNone(mixed["run"])
        self.assertEqual(mixed["items"], [])

    async def test_switch_and_archive_remove_write_authority(self):
        await self.call("watch", self.thread)
        new = await self.host.sessions.create("p", "Second")
        await self.call("watch", dict(self.project, session_id=new["id"]))
        await self.call("chat.send", dict(self.chat, text="Elsewhere", key=uuid4().hex))
        await self.host.sessions.set_archived(**self.chat, archived=True)
        await self.event(area="sessions", session_id=new["id"])
        selection = await self.call("watch", self.chat)
        self.assertEqual(selection["session"], {"id": self.chat["session_id"], "name": "General", "archived": True})
        self.assertEqual((await self.call("chat", self.chat))["items"][0]["text"], "Elsewhere")
        await self.call("watch", {})
        for action, args in [
            ("chat.send", dict(self.chat, key=uuid4().hex, text="Write")),
            ("instance.create", dict(self.chat, key=uuid4().hex, agent_id="worker")),
            ("run.send", dict(self.thread, text="Run", key=uuid4().hex)),
            ("agent.update", dict(self.project, agent_id="worker", revision=1, workspace={})),
            ("chat", dict(self.chat, board_id="private")),
            ("runs.submit", {}), ("projects", {"cursor": True}), ("watch", {"session_id": "unknown"}),
        ]:
            with self.subTest(action=action), self.assertRaises(RuntimeFault):
                await self.call(action, args)
        self.connected = False
        with self.assertRaises(RuntimeFault):
            await self.call("projects", {})
