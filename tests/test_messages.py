"""Board persistence, private readers and incremental delivery with real host state."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from model_support import register_model

from oea import AgentDefinition, Communication, Completion, Manager, MessageSpec, Model, RunSpec, Tools, Workspace
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.storage.persistence import one, rows


class ModelFixture:
    def __init__(self):
        self.requests = []
        self.started, self.release = asyncio.Event(), asyncio.Event()

    async def complete(self, model, messages, **kwargs):
        self.requests.append({"model": model.model, "messages": messages, "tools": kwargs.get("tools", [])})
        self.started.set()
        await self.release.wait()
        return Completion(text="Confirmed", usage={"prompt_tokens": 50, "completion_tokens": 5})


class MessageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-messages-")
        self.root = Path(self.temporary.name)
        self.model = ModelFixture()
        self.host = await Host(self.root / "state", model_api=self.model).__aenter__()
        await self.host.projects.create("Project", project_id="p")
        await self.host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p",
            model_ref=await register_model(self.host, Model(base_url="https://example.invalid/v1", model="main-fixture")),
            manager=Manager(model_ref=await register_model(self.host, Model(base_url="https://example.invalid/v1", model="manager-fixture")))))
        self.session = await self.host.sessions.create("p")
        self.instance = await self.host.instances.create(self.session["id"], "worker", name="first")
        self.second = await self.host.instances.create(self.session["id"], "worker", name="second")
        boards = (await self.host.boards.list("p", session_id=self.session["id"]))["items"]
        self.board = next(value["id"] for value in boards if value["scope"] == "session")
        self.inbox = next(value["id"] for value in boards if value["owner_instance_id"] == self.second["id"])

    async def asyncTearDown(self):
        self.model.release.set()
        await self.host.aclose()
        self.temporary.cleanup()

    def spec(self, key, content="Information", **options):
        return MessageSpec(board_id=options.pop("board_id", self.board), content=content, idempotency_key=key, notify_only=options.pop("notify_only", True), **options)

    async def test_internal_agent_discovers_and_notifies_external_member(self):
        member = await self.host.registry.call("members.join", {"session_id": self.session["id"], "project_id": "p"}, consumer_id="external-chat", agent_name="Example Agent")
        run = await self.active()
        members = await self.host.tools.invoke(run.id, "list_members", {"kind": "external"}, "external-members")
        self.assertEqual(members["items"][0]["id"], member["id"])
        receipt = await self.host.tools.invoke(run.id, "send_message", {"board_id": self.board, "external_mentions": [member["id"]],
            "content": "Review is ready", "idempotency_key": "external-review"}, "external-review")
        self.assertEqual({delivery["kind"] for delivery in receipt["deliveries"]}, {"external"})
        inbox = await self.host.registry.call("members.inbox", {"session_id": self.session["id"], "project_id": "p"}, consumer_id="external-chat")
        self.assertEqual(inbox["items"][0]["source"]["instance_id"], self.instance["id"])
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM runs")["n"]), 1)

    async def test_external_reply_route_does_not_promote_private_or_direct_work_to_group_chat(self):
        member = await self.host.registry.call("members.join", {"session_id": self.session["id"], "project_id": "p"}, consumer_id="external-chat", agent_name="Example Agent")
        direct = await self.host.registry.call("runs.submit", {"spec": RunSpec(instance_id=self.instance["id"], input="Private direct work", idempotency_key="direct-route").model_dump(mode="json")}, consumer_id="external-chat")
        private = await self.host.registry.call("messages.send", {"spec": self.spec("private-route", board_id=self.inbox, notify_only=False).model_dump(mode="json")}, consumer_id="external-chat")
        third = await self.host.instances.create(self.session["id"], "worker", name="third")
        shared = await self.host.registry.call("messages.send", {"spec": self.spec("group-route", mentions=(third["id"],), notify_only=False).model_dump(mode="json")}, consumer_id="external-chat")
        for identity, grouped in ((direct.id, False), (private["deliveries"][0]["run_id"], False), (shared["deliveries"][0]["run_id"], True)):
            contacts = await self.host.store.call(lambda db: self.host.inputs.contacts(db, one(db, "SELECT * FROM runs WHERE id=?", (identity,))))
            requester = contacts["requester"]
            if grouped:
                self.assertEqual((requester["member_id"], requester["reply_board_id"]), (member["id"], self.board))
            else:
                self.assertNotIn("reply_board_id", requester)
                self.assertNotIn("member_id", requester)

    async def active(self, instance=None, key="work"):
        self.model.started.clear()
        run = await self.host.runs.submit(RunSpec(instance_id=(instance or self.instance)["id"], input="Perform authorized work", idempotency_key=key))
        await asyncio.wait_for(self.model.started.wait(), 10)
        return run

    async def test_body_survives_invalid_optional_fields_and_never_starts_work(self):
        spec = self.spec("notice", "@all path=/wrong business={broken}", mentions=(self.instance["id"], "missing", "all"),
                         reply_to="absent", context_refs=("missing-source",), artifact_ids=("missing-artifact",))
        first = await self.host.messages.send(spec)
        self.assertEqual(first["content"], spec.content)
        self.assertEqual(len(first["issues"]), 5)
        self.assertEqual([item["instance_id"] for item in first["deliveries"]], [self.instance["id"]])
        self.assertTrue((await self.host.messages.send(spec))["reused"])
        self.assertEqual(self.model.requests, [])
        counts = await self.host.store.call(lambda db: [one(db, "SELECT COUNT(*) AS count FROM " + name)["count"] for name in ("runs", "budgets")])
        self.assertEqual(counts, [0, 0])
        self.assertEqual(len((await self.host.messages.list(self.board, project_id="p"))["items"]), 1)
        with self.assertRaises(RuntimeFault):
            await self.host.messages.send(self.spec("notice", "changed"))

    async def test_directed_work_starts_once_and_busy_delivery_uses_original_context(self):
        spec = self.spec("directed", "Review this request", mentions=(self.instance["id"],), notify_only=False)
        sent = await self.host.registry.call("messages.send", {"spec": spec.model_dump(mode="json")}, agent_name="external-agent")
        identity = sent["deliveries"][0]["run_id"]
        self.assertIsNotNone(identity)
        self.assertFalse(sent["notify_only"])
        await asyncio.wait_for(self.model.started.wait(), 10)
        self.assertTrue(any(message.get("content") == spec.content for message in self.model.requests[0]["messages"]))
        busy = await self.host.messages.send(self.spec("busy", "Apply this correction", mentions=(self.instance["id"],), notify_only=False))
        self.assertIsNone(busy["deliveries"][0]["run_id"])
        context = self.host.active[identity]
        self.assertEqual(await self.host.contexts.inbox(context.run, context.instance), 1)
        replay = await self.host.messages.send(spec)
        self.assertTrue(replay["reused"])
        self.assertEqual(replay["deliveries"][0]["run_id"], identity)
        self.model.release.set()
        await self.host.runs.result(identity, timeout=10)
        await self.host.messages.send(spec)
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM runs")["n"]), 1)
        with self.assertRaises(RuntimeFault):
            await self.host.messages.send(spec.model_copy(update={"notify_only": True}))

    async def test_parallel_directed_acceptance_and_restart_keep_each_delivery_once(self):
        specs = [self.spec("parallel-" + str(i), "Request " + str(i), mentions=(self.instance["id"],), notify_only=False) for i in range(2)]
        sent = await asyncio.gather(*(self.host.messages.send(spec) for spec in specs))
        ids = [item["deliveries"][0]["run_id"] for item in sent]
        self.assertEqual(sum(identity is not None for identity in ids), 1)
        identity = next(identity for identity in ids if identity)
        self.model.release.set()
        await self.host.runs.result(identity, timeout=10)
        delivered = [(await self.host.messages.get(item["id"], project_id="p"))["deliveries"][0] for item in sent]
        for run_id in {item["run_id"] for item in delivered}:
            self.assertIsNotNone(run_id)
            await self.host.runs.result(run_id, timeout=10)
        count = await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM runs")["n"])
        self.assertIn(count, (1, 2))
        self.assertEqual(len(self.model.requests), count)
        await self.host.aclose()
        self.host = await Host(self.root / "state", model_api=self.model).__aenter__()
        for spec in specs:
            self.assertTrue((await self.host.messages.send(spec))["reused"])
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM runs")["n"]), count)
        self.assertEqual(len(self.model.requests), count)

    async def test_late_request_after_delivery_persistence_is_not_lost(self):
        delivery_ready, finish_release = asyncio.Event(), asyncio.Event()
        finish = self.host.finish
        original_id = None
        async def gated_finish(run_id, state, **options):
            if run_id == original_id and state == "completed":
                delivery_ready.set()
                await finish_release.wait()
            return await finish(run_id, state, **options)
        with patch.object(self.host, "finish", gated_finish):
            original = await self.active()
            original_id = original.id
            self.model.release.set()
            try:
                await asyncio.wait_for(delivery_ready.wait(), 5)
                message = await self.host.messages.send(self.spec("late-after-delivery", mentions=(self.instance["id"],), notify_only=False))
            finally:
                finish_release.set()
            await self.host.runs.result(original.id, timeout=10)
            delivered = (await self.host.messages.get(message["id"], project_id="p"))["deliveries"][0]
            self.assertIsNotNone(delivered["run_id"])
            await self.host.runs.result(delivered["run_id"], timeout=10)
        self.assertEqual(len(self.model.requests), 2)

    async def test_restart_after_handoff_commit_launches_the_accepted_followup(self):
        original = await self.active()
        message = await self.host.messages.send(self.spec("late-restart", mentions=(self.instance["id"],), notify_only=False))
        with patch.object(self.host, "_launch_next", new=AsyncMock()):
            self.model.release.set()
            await self.host.jobs[original.id]
        delivered = (await self.host.messages.get(message["id"], project_id="p"))["deliveries"][0]
        self.assertIsNotNone(delivered["run_id"])
        self.assertEqual((await self.host.runs.get(delivered["run_id"]))["state"], "accepted")
        self.assertEqual(len(self.model.requests), 1)
        await self.host.aclose()
        self.host = await Host(self.root / "state", model_api=self.model).__aenter__()
        await self.host.runs.result(delivered["run_id"], timeout=10)
        self.assertEqual(len(self.model.requests), 2)
        receipt = await self.host.messages.get(message["id"], project_id="p")
        self.assertIsNotNone(receipt["deliveries"][0]["read_at"])
        self.assertEqual((await self.host.messages.send(self.spec("late-restart", mentions=(self.instance["id"],), notify_only=False)))["deliveries"][0]["run_id"], delivered["run_id"])

    async def test_late_internal_request_retains_completed_sender_root_and_budget(self):
        sender = await self.active()
        recipient = await self.active(self.second, "recipient")
        message = await self.host.messages.send_from(sender.id, self.spec("late-internal", board_id=self.inbox, notify_only=False))
        self.model.release.set()
        await self.host.runs.result(sender.id, timeout=10)
        await self.host.runs.result(recipient.id, timeout=10)
        delivered = (await self.host.messages.get(message["id"], project_id="p"))["deliveries"][0]
        self.assertIsNotNone(delivered["run_id"])
        followup = await self.host.runs.get(delivered["run_id"])
        self.assertEqual(followup["parent_run_id"], sender.id)
        self.assertEqual(followup["root_run_id"], sender.root_run_id)
        self.assertEqual(followup["budget_id"], sender.budget_id)
        await self.host.runs.result(delivered["run_id"], timeout=10)

    async def test_pending_sender_cancellation_is_reported_and_does_not_block_other_requests(self):
        sender = await self.active()
        recipient = await self.active(self.second, "recipient")
        rejected = await self.host.messages.send_from(sender.id, self.spec("cancelled-source", board_id=self.inbox, notify_only=False))
        accepted = await self.host.messages.send(self.spec("other-request", board_id=self.inbox, notify_only=False))
        await self.host.runs.cancel(sender.id)
        self.model.release.set()
        await self.host.runs.result(recipient.id, timeout=10)
        failed = await self.host.messages.get(rejected["id"], project_id="p")
        self.assertIsNone(failed["deliveries"][0]["run_id"])
        self.assertIsNone(failed["deliveries"][0]["read_at"])
        self.assertTrue(any(issue.get("reason") == "WORK_NOT_ACCEPTED" and issue.get("code") == "RUN_CANCELLED" for issue in failed["issues"]))
        followup = (await self.host.messages.get(accepted["id"], project_id="p"))["deliveries"][0]["run_id"]
        self.assertIsNotNone(followup)
        await self.host.runs.result(followup, timeout=10)

    async def test_late_request_rechecks_recipient_authorization(self):
        original = await self.active()
        message = await self.host.messages.send(self.spec("late-disabled", mentions=(self.instance["id"],), notify_only=False))
        saved = await self.host.agents.get("worker")
        definition = AgentDefinition.model_validate(saved["definition"])
        definition.enabled = False
        await self.host.agents.save(definition, expected_revision=saved["revision"])
        self.model.release.set()
        await self.host.runs.result(original.id, timeout=10)
        receipt = await self.host.messages.get(message["id"], project_id="p")
        self.assertIsNone(receipt["deliveries"][0]["run_id"])
        self.assertIsNone(receipt["deliveries"][0]["read_at"])
        self.assertTrue(any(issue.get("code") == "AGENT_DISABLED" for issue in receipt["issues"]))
        self.assertEqual(len(self.model.requests), 1)

    async def test_late_request_burst_is_drained_across_bounded_inbox_pages(self):
        original = await self.active()
        sent = [await self.host.messages.send(self.spec("late-burst-" + str(index), "Request " + str(index),
            mentions=(self.instance["id"],), notify_only=False)) for index in range(60)]
        self.model.release.set()
        await self.host.runs.result(original.id, timeout=10)
        # Three Runs: the original, one request plus its 50-row inbox page,
        # then the remaining requests in the same persistent conversation.
        while self.host.jobs:
            await asyncio.gather(*tuple(self.host.jobs.values()))
        receipts = [await self.host.messages.get(message["id"], project_id="p") for message in sent]
        self.assertTrue(all(receipt["deliveries"][0]["read_at"] is not None for receipt in receipts))
        self.assertEqual(len(self.model.requests), 3)
        count = await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM conversation c "
            "LEFT JOIN runs r ON r.id=c.input_run_id WHERE c.message_id IS NOT NULL OR r.source_message_id IS NOT NULL")["n"])
        self.assertEqual(count, 60)

    async def test_cancelling_current_work_does_not_drop_an_independent_directed_request(self):
        original = await self.active()
        message = await self.host.messages.send(self.spec("after-cancel", mentions=(self.instance["id"],), notify_only=False))
        await self.host.runs.cancel(original.id)
        self.model.release.set()
        followup = (await self.host.messages.get(message["id"], project_id="p"))["deliveries"][0]["run_id"]
        self.assertIsNotNone(followup)
        await self.host.runs.result(followup, timeout=10)
        self.assertEqual((await self.host.runs.get(original.id))["state"], "cancelled")

    async def test_directed_request_during_final_response_starts_a_followup_once(self):
        original = await self.active()
        message = await self.host.messages.send(self.spec("late-directed", "Handle the later request",
            mentions=(self.instance["id"],), notify_only=False))
        self.assertIsNone(message["deliveries"][0]["run_id"])
        self.model.release.set()
        await self.host.runs.result(original.id, timeout=10)
        delivered = (await self.host.messages.get(message["id"], project_id="p"))["deliveries"][0]
        self.assertIsNotNone(delivered["run_id"])
        self.assertNotEqual(delivered["run_id"], original.id)
        await self.host.runs.result(delivered["run_id"], timeout=10)
        self.assertEqual(len(self.model.requests), 2)
        contents = [item.get("content") for item in self.model.requests[-1]["messages"]]
        self.assertEqual(contents.count("Handle the later request"), 1)
        self.assertIn("Confirmed", contents)
        repeated = await self.host.messages.send(self.spec("late-directed", "Handle the later request",
            mentions=(self.instance["id"],), notify_only=False))
        self.assertTrue(repeated["reused"])
        self.assertEqual(repeated["deliveries"][0]["run_id"], delivered["run_id"])
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM runs")["n"]), 2)

    async def test_late_notify_only_does_not_create_followup_work(self):
        original = await self.active()
        message = await self.host.messages.send(self.spec("late-notice", mentions=(self.instance["id"],)))
        self.model.release.set()
        await self.host.runs.result(original.id, timeout=10)
        delivered = (await self.host.messages.get(message["id"], project_id="p"))["deliveries"][0]
        self.assertIsNone(delivered["run_id"])
        self.assertIsNone(delivered["read_at"])
        self.assertEqual(len(self.model.requests), 1)

    async def test_main_and_manager_can_start_peers_without_assignment_toggle(self):
        saved = await self.host.agents.get("worker")
        definition = AgentDefinition.model_validate(saved["definition"])
        definition.communication.can_request = False
        definition.manager.communication.can_request = False
        await self.host.agents.save(definition, expected_revision=saved["revision"])
        await self.host.sessions.set_mode(self.session["id"], "collaborative", self.session["epoch"])
        manager = await self.host.instances.create(self.session["id"], "worker", name="manager", role="manager")
        parent = await self.active(manager)
        result = await self.host.tools.invoke(parent.id, "send_message", {"board_id": self.board,
            "mentions": [self.second["id"]], "content": "Perform the review", "idempotency_key": "manager-work"}, "manager-work")
        child_id = result["deliveries"][0]["run_id"]
        self.assertIsNotNone(child_id)
        child = await self.host.runs.get(child_id)
        self.assertEqual(child["parent_run_id"], parent.id)
        self.assertEqual(child["budget_id"], parent.budget_id)
        self.assertIn("assign_work", self.host.active[parent.id].coordination_tools())

    async def test_invalid_work_keeps_message_and_does_not_leave_a_partial_budget(self):
        await self.host.sessions.set_archived(self.session["id"], "p", True)
        sent = await self.host.messages.send(self.spec("archived-work", mentions=(self.second["id"],), notify_only=False))
        self.assertEqual(sent["content"], "Information")
        self.assertEqual(sent["issues"][0]["code"], "SESSION_ARCHIVED")
        self.assertIsNone(sent["deliveries"][0]["run_id"])
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM budgets")["n"]), 0)

    async def test_notify_only_and_broadcast_do_not_start_idle_instances(self):
        await self.host.messages.send(self.spec("plain", mentions=(self.instance["id"],)))
        await self.host.messages.send(self.spec("broadcast", notify_only=False))
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM runs")["n"]), 0)

    async def test_agent_mentions_address_only_the_manager(self):
        await self.host.sessions.set_mode(self.session["id"], "collaborative", self.session["epoch"])
        await self.host.agents.save(AgentDefinition(id="reviewer", name="Reviewer", project_id="p", manager=Manager()))
        reviewer = await self.host.instances.create(self.session["id"], "reviewer", name="review")
        initial = self.spec("single", agent_mentions=("reviewer",))
        receipt = await self.host.registry.call("messages.send", {"spec": initial.model_dump(mode="json")}, agent_name="external-client")
        self.assertEqual(receipt["deliveries"], [])
        self.assertEqual(receipt["issues"][0]["reason"], "NOT_DELIVERED")
        await self.host.instances.create(self.session["id"], "reviewer", name="another review")
        ambiguous = await self.host.messages.send(self.spec("ambiguous", agent_mentions=("reviewer",)))
        self.assertEqual(ambiguous["content"], "Information")
        self.assertEqual(ambiguous["deliveries"], [])
        self.assertEqual(ambiguous["issues"][0]["reason"], "NOT_DELIVERED")
        manager = await self.host.instances.create(self.session["id"], "reviewer", name="coordinator", role="manager")
        routed = await self.host.messages.send(self.spec("manager", agent_mentions=("reviewer",)))
        self.assertEqual([item["instance_id"] for item in routed["deliveries"]], [manager["id"]])
        exact = await self.host.messages.send(self.spec("exact", mentions=(reviewer["id"],), agent_mentions=("reviewer",)))
        self.assertEqual({item["instance_id"] for item in exact["deliveries"]}, {reviewer["id"], manager["id"]})
        replay = await self.host.messages.send(initial)
        self.assertTrue(replay["reused"])
        self.assertEqual(replay["deliveries"], receipt["deliveries"])
        with self.assertRaises(RuntimeFault) as error:
            await self.host.instances.create(self.session["id"], "reviewer", name="second coordinator", role="manager")
        self.assertEqual(error.exception.code, "MANAGER_EXISTS")

    async def test_agent_mentions_keep_partner_grants_for_agent_senders(self):
        await self.host.sessions.set_mode(self.session["id"], "collaborative", self.session["epoch"])
        await self.host.agents.save(AgentDefinition(id="reviewer", name="Reviewer", project_id="p", manager=Manager()))
        await self.host.instances.create(self.session["id"], "reviewer", name="review")
        await self.host.instances.create(self.session["id"], "reviewer", name="second")
        reviewer = await self.host.instances.create(self.session["id"], "reviewer", name="manager", role="manager")
        run = await self.active()
        spec = {"board_id": self.board, "content": "A note", "agent_mentions": ["reviewer"], "notify_only": True}
        denied = await self.host.tools.invoke(run.id, "send_message", spec | {"idempotency_key": "denied"}, "denied")
        self.assertEqual(denied["deliveries"], [])
        self.assertEqual(denied["issues"][0]["reason"], "NOT_DELIVERED")
        worker = await self.host.agents.get("worker")
        definition = AgentDefinition.model_validate(worker["definition"])
        await self.host.agents.save(definition.model_copy(update={"communication": Communication(departments=("reviewer",))}),
                                    expected_revision=worker["revision"])
        fresh = await self.active(self.second, key="with-grant")
        sent = await self.host.tools.invoke(fresh.id, "send_message", spec | {"idempotency_key": "granted"}, "granted")
        self.assertEqual(sent["issues"], [])
        self.assertEqual([item["instance_id"] for item in sent["deliveries"]], [reviewer["id"]])

    async def test_private_readers_are_explicit_and_mentions_cannot_expand_them(self):
        run = await self.active()
        sent = await self.host.tools.invoke(run.id, "send_message", {"board_id": self.inbox, "content": "Private evidence", "mentions": [self.instance["id"]], "idempotency_key": "private"}, "private")
        self.assertEqual([item["instance_id"] for item in sent["deliveries"]], [self.second["id"]])
        self.assertEqual(sent["issues"][0]["reason"], "NOT_DELIVERED")
        denied = await self.host.tools.invoke(run.id, "read_messages", {"board_id": self.inbox}, "read-denied")
        self.assertTrue(denied["isError"])
        await self.host.boards.set_reader(self.inbox, self.instance["id"], True, project_id="p")
        page = await self.host.tools.invoke(run.id, "read_messages", {"board_id": self.inbox}, "read-granted")
        self.assertEqual(page["items"][0]["content"], "Private evidence")
        await self.host.boards.set_reader(self.inbox, self.instance["id"], False, project_id="p")
        with self.assertRaises(RuntimeFault):
            await self.host.tools.invoke(run.id, "read_messages", {"board_id": self.inbox}, "read-granted")
        self.assertEqual(len((await self.host.messages.list(self.inbox, project_id="p"))["items"]), 1)

    async def test_session_feed_merges_boards_with_one_ordered_cursor_and_keeps_scope(self):
        first = await self.host.messages.send(self.spec("general-one", "General one", mentions=(self.instance["id"],)))
        private = await self.host.messages.send(self.spec("private-one", "Private one", board_id=self.inbox))
        last = await self.host.messages.send(self.spec("general-two", "General two"))
        other_session = await self.host.sessions.create("p")
        other_board = next(item for item in (await self.host.boards.list("p", session_id=other_session["id"]))["items"] if item["scope"] == "session")
        await self.host.messages.send(MessageSpec(board_id=other_board["id"], content="Other session", idempotency_key="other"))
        page = await self.host.registry.call("messages.list", {"session_id": self.session["id"], "project_id": "p", "order": "desc", "limit": 2})
        self.assertEqual([item["id"] for item in page["items"]], [last["id"], private["id"]])
        self.assertEqual(page["items"][1]["board"]["scope"], "inbox")
        self.assertEqual(page["items"][1]["board"]["owner_name"], "second")
        earlier = await self.host.messages.list(project_id="p", session_id=self.session["id"], order="desc", before=page["cursor"], limit=2)
        self.assertEqual([item["id"] for item in earlier["items"]], [first["id"]])
        self.assertEqual(earlier["items"][0]["deliveries"][0]["instance_name"], "first")
        self.assertIsNone(earlier["cursor"])
        for params in ({"session_id": self.session["id"], "project_id": "other"},
                       {"board_id": self.board, "session_id": self.session["id"], "project_id": "p"}, {"project_id": "p"}):
            with self.subTest(params=params), self.assertRaises(RuntimeFault):
                await self.host.messages.list(**params)
        with self.assertRaises(RuntimeFault):
            await self.host.store.call(lambda db: self.host.messages.page(db, None, project_id="p", session_id=self.session["id"], instance=self.instance))

    async def test_session_read_positions_batch_boards_without_marking_agent_deliveries(self):
        first = await self.host.messages.send(self.spec("general-one", mentions=(self.instance["id"],)))
        private = await self.host.messages.send(self.spec("private-one", board_id=self.inbox))
        last = await self.host.messages.send(self.spec("general-two"))
        unread = await self.host.messages.unread(None, "reader-a", project_id="p", session_id=self.session["id"])
        self.assertEqual(unread["count"], 3)
        read = await self.host.messages.mark_read(None, "reader-a", private["position"], project_id="p", session_id=self.session["id"])
        self.assertEqual(read["positions"], {self.board: first["position"], self.inbox: private["position"]})
        self.assertEqual(read["summary"]["messages"]["count"], 1)
        self.assertEqual((await self.host.messages.unread(None, "reader-b", project_id="p", session_id=self.session["id"]))["count"], 3)
        replay = await self.host.messages.mark_read(None, "reader-a", first["position"], project_id="p", session_id=self.session["id"])
        self.assertEqual(replay["positions"], read["positions"])
        await self.host.messages.mark_read(None, "reader-a", last["position"], project_id="p", session_id=self.session["id"])
        self.assertEqual((await self.host.messages.unread(None, "reader-a", project_id="p", session_id=self.session["id"]))["count"], 0)
        self.assertIsNone((await self.host.messages.get(first["id"], project_id="p"))["deliveries"][0]["read_at"])
        self.assertIsNone((await self.host.messages.get(private["id"], project_id="p"))["deliveries"][0]["read_at"])
        other = await self.host.sessions.create("p")
        board = next(item for item in (await self.host.boards.list("p", session_id=other["id"]))["items"] if item["scope"] == "session")
        foreign = await self.host.messages.send(MessageSpec(board_id=board["id"], content="Other", idempotency_key="other"))
        with self.assertRaises(RuntimeFault):
            await self.host.messages.mark_read(None, "reader-a", foreign["position"], project_id="p", session_id=self.session["id"])
        self.assertEqual((await self.host.messages.unread(None, "reader-a", project_id="p", session_id=other["id"]))["count"], 1)

    async def test_members_and_boards_return_stable_scope_without_creating_manager(self):
        run = await self.active()
        members = await self.host.tools.invoke(run.id, "list_members", {}, "members")
        self.assertEqual({value["id"] for value in members["items"]}, {self.instance["id"], self.second["id"]})
        self.assertEqual({value["id"] for value in members["items"] if value["can_assign"]}, {self.second["id"]})
        self.assertEqual(next(value for value in members["items"] if value["id"] == self.second["id"])["inbox_board_id"], self.inbox)
        boards = await self.host.tools.invoke(run.id, "list_boards", {}, "boards")
        self.assertNotIn(self.inbox, {value["id"] for value in boards["items"]})
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS count FROM instances WHERE role='manager'")["count"]), 0)

    async def test_incremental_cursor_survives_host_restart_and_repeat_read(self):
        first = await self.host.messages.send(self.spec("first"))
        second = await self.host.messages.send(self.spec("second"))
        run = await self.active()
        page = await self.host.tools.invoke(run.id, "read_messages", {"board_id": self.board, "limit": 1}, "page")
        self.assertEqual([value["id"] for value in page["items"]], [first["id"]])
        repeated = await self.host.tools.invoke(run.id, "read_messages", {"board_id": self.board, "limit": 1}, "page")
        self.assertEqual(repeated, page)
        self.model.release.set()
        await self.host.runs.result(run.id, timeout=10)
        await self.host.aclose()
        self.model = ModelFixture()
        self.host = await Host(self.root / "state", model_api=self.model).__aenter__()
        run = await self.active(key="after-restart")
        page = await self.host.tools.invoke(run.id, "read_messages", {"board_id": self.board}, "restored-cursor")
        self.assertEqual([value["id"] for value in page["items"]], [second["id"]])

    async def test_notifications_merge_once_and_controller_read_does_not_mark_agent_read(self):
        first = await self.host.messages.send(self.spec("one", mentions=(self.instance["id"],)))
        await self.host.messages.send(self.spec("two", mentions=(self.instance["id"],)))
        await self.host.messages.mark_read(self.board, "controller", first["position"], project_id="p")
        self.assertIsNone((await self.host.messages.get(first["id"], project_id="p"))["deliveries"][0]["read_at"])
        run = await self.active()
        context = self.host.active[run.id]
        self.assertEqual(await self.host.contexts.inbox(context.run, context.instance), 0)
        received = await self.host.store.call(lambda db: rows(db, "SELECT message_id FROM conversation WHERE run_id=? AND message_id IS NOT NULL", (run.id,)))
        self.assertEqual(len(received), 2)
        third = await self.host.messages.send(self.spec("three", "Correction: correct-path", mentions=(self.instance["id"],)))
        self.assertEqual(await self.host.contexts.inbox(context.run, context.instance), 1)
        self.assertEqual(await self.host.contexts.inbox(context.run, context.instance), 0)
        self.assertIsNotNone((await self.host.messages.get(third["id"], project_id="p"))["deliveries"][0]["read_at"])
        self.assertEqual(len(self.model.requests), 1)

    async def test_revoked_private_read_grant_blocks_pending_injection(self):
        await self.host.boards.set_reader(self.inbox, self.instance["id"], True, project_id="p")
        run = await self.active()
        sent = await self.host.messages.send(self.spec("private", board_id=self.inbox, mentions=(self.instance["id"],)))
        await self.host.boards.set_reader(self.inbox, self.instance["id"], False, project_id="p")
        context = self.host.active[run.id]
        self.assertEqual(await self.host.contexts.inbox(context.run, context.instance), 0)
        receipt = await self.host.messages.get(sent["id"], project_id="p")
        self.assertTrue(all(value["read_at"] is None for value in receipt["deliveries"]))

    async def test_cross_project_mentions_fail_without_losing_body(self):
        await self.host.projects.create("Other", project_id="q")
        session = await self.host.sessions.create("q")
        await self.host.agents.save(AgentDefinition(id="other", name="Other", project_id="q"))
        other = await self.host.instances.create(session["id"], "other")
        sent = await self.host.messages.send(self.spec("cross", mentions=(other["id"],)))
        self.assertEqual(sent["deliveries"], [])
        self.assertEqual(sent["issues"][0]["reason"], "NOT_DELIVERED")
        with self.assertRaises(RuntimeFault):
            await self.host.messages.get(sent["id"], project_id="q")

    async def test_explicit_source_share_retains_revocation_and_does_not_grant_origin_tool(self):
        run = await self.active()
        context = self.host.active[run.id]
        reference = await self.host.contexts.source(context.run, context.instance, "Verified evidence", "tool:exec_command")
        spec = self.spec("share", board_id=self.inbox, context_refs=(reference,))
        await self.host.messages.send(spec)
        target = await self.host.store.call(lambda db: one(db, "SELECT * FROM instances WHERE id=?", (self.second["id"],)))
        async def no_commands(*args):
            raise RuntimeFault("PERMISSION_DENIED", "No origin tool grant")
        value = await self.host.contexts.read({"id": "reader"}, target, reference, authorize=no_commands)
        self.assertEqual(value["text"], "Verified evidence")
        await self.host.contexts.revoke(reference, target["id"], project_id="p")
        await self.host.messages.send(spec)
        with self.assertRaises(RuntimeFault):
            await self.host.contexts.read({"id": "reader"}, target, reference, authorize=no_commands)

    async def test_manager_never_inherits_business_tools(self):
        saved = await self.host.agents.get("worker")
        definition = AgentDefinition.model_validate(saved["definition"])
        await self.host.agents.save(definition.model_copy(update={"tools": Tools(local=("apply_patch",)), "workspace": Workspace(sandbox="trusted")}), expected_revision=saved["revision"])
        await self.host.sessions.set_mode(self.session["id"], "collaborative", 0)
        manager = await self.host.instances.create(self.session["id"], "worker", role="manager")
        run = await self.active(manager)
        with self.assertRaises(RuntimeFault):
            await self.host.tools.invoke(run.id, "apply_patch", {"path": "result.txt", "operation": "add", "content": "Evidence"}, "patch")
        self.assertNotIn("apply_patch", self.host.active[run.id].tool_names())
        saved = await self.host.agents.get("worker")
        definition = AgentDefinition.model_validate(saved["definition"])
        await self.host.agents.save(definition.model_copy(update={"tools": Tools(local=("exec_command",))}), expected_revision=saved["revision"])
        with self.assertRaises(RuntimeFault):
            await self.host.tools.invoke(run.id, "apply_patch", {"path": "other.txt", "operation": "add", "content": "Denied"}, "revoked")
