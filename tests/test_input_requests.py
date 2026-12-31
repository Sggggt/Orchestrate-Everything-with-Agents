"""Real persistent reply boundaries with a deterministic model protocol fixture."""

import asyncio
import hashlib
import json
import sqlite3
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from model_support import register_model
from oea import AgentDefinition, Communication, Completion, Manager, Model, Tools, WorkflowBuilder
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.storage.persistence import one, rows
import test_oap_http as oap_support


def call(name, arguments):
    return {"id": name, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


class ReplyModel:
    def __init__(self):
        self.calls = Counter()
        self.mode = "human"
        self.recipient = None
        self.answer = None
        self.release = asyncio.Event()
        self.messages = []
        self.observed = {}

    async def complete(self, model, messages, **options):
        name = model.model
        self.calls[name] += 1
        self.messages = messages
        self.observed[name] = messages
        if name == "responder":
            if self.calls[name] == 1:
                if self.answer is None:
                    identity = next(line for item in messages if isinstance(item.get("content"), str) for line in str(item["content"]).splitlines() if line.startswith("Coordination identity: "))
                    facts = json.loads(identity.split(": ", 1)[1])
                    requester = facts["requester"]
                    assert requester["kind"] == "instance"
                    assert not facts["human_input_allowed"]
                    self.answer = {"board_id": requester["reply_board_id"], "mentions": [requester["instance_id"]], "content": "Use CSV", "notify_only": True, "idempotency_key": "routed-answer"}
                return Completion(tool_calls=(call("send_message", self.answer),), finish_reason="tool_calls", usage={"prompt_tokens": 30, "completion_tokens": 5})
            await self.release.wait()
        elif self.calls[name] == 1:
            args = {"mode": self.mode, "prompt": "Which output format should be used?"}
            if self.recipient:
                args["recipient_instance_id"] = self.recipient
            return Completion(tool_calls=(call("wait_for_input", args),), finish_reason="tool_calls", usage={"prompt_tokens": 30, "completion_tokens": 5})
        return Completion(text="Reply received", usage={"prompt_tokens": 30, "completion_tokens": 5})


class InputRequestTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-input-requests-")
        self.root = Path(self.temporary.name)
        self.model = ReplyModel()
        self.host = await Host(self.root / "state", model_api=self.model).__aenter__()
        await self.host.projects.create("Project", project_id="p")
        for identity, model in (("worker", "requester"), ("partner", "responder")):
            await self.host.agents.save(AgentDefinition(id=identity, name=identity.title(), project_id="p",
                model_ref=await register_model(self.host, Model(base_url="https://example.invalid/v1", model=model)),
                tools=Tools(loading="eager"), communication=Communication(departments=("worker", "partner"))))
        self.session = await self.host.sessions.create("p")
        self.instance = await self.host.instances.create(self.session["id"], "worker")

    async def asyncTearDown(self):
        self.model.release.set()
        await self.host.aclose()
        self.temporary.cleanup()

    async def start(self, *, human=False):
        return await self.host.registry.call("runs.submit", {"spec": {"instance_id": self.instance["id"], "input": "Review the output", "idempotency_key": "work"}},
            consumer_id="controller-one", user_initiated=human)

    async def until(self, identity, state, *, workflow=False):
        async with asyncio.timeout(10):
            while True:
                signal = self.host.workflows.signal(identity) if workflow else self.host.run_signal(identity)
                value = await self.host.workflows.get_run(identity, project_id="p") if workflow else await self.host.runs.get(identity)
                if value["state"] == state:
                    return value
                if value["state"] in {"failed", "cancelled", "needs_review", "completed"}:
                    self.fail(str(value))
                await signal.wait()

    async def request(self, run):
        value = await self.until(run.id, "waiting")
        return await self.host.inputs.get(value["wait"]["request_id"], project_id="p")

    async def test_human_input_requires_real_participation_and_real_reply(self):
        run = await self.start(human=True)
        request = await self.request(run)
        self.assertEqual(request["mode"], "human")
        with self.assertRaises(RuntimeFault) as rejected:
            await self.host.registry.call("inputs.reply", {"project_id": "p", "request_id": request["id"], "input": "CSV", "idempotency_key": "reply"}, consumer_id="controller-one")
        self.assertEqual(rejected.exception.code, "PERMISSION_DENIED")
        params = {"project_id": "p", "request_id": request["id"], "input": "CSV", "idempotency_key": "reply"}
        await self.host.registry.call("inputs.reply", params, user_initiated=True)
        await self.host.registry.call("inputs.reply", params, user_initiated=True)
        self.assertEqual((await self.host.runs.result(run.id, timeout=10)).text, "Reply received")
        self.assertEqual((await self.host.inputs.list("p", mode="human"))["items"], [])
        replies = await self.host.store.call(lambda db: rows(db, "SELECT id FROM run_resumptions WHERE run_id=?", (run.id,)))
        self.assertEqual(len(replies), 1)
        history = await self.host.instances.history(self.instance["id"], "p")
        self.assertIn("CSV", [item["text"] for item in history["items"] if item["role"] == "user"])
        self.assertFalse(any("Previous boundary:" in item["text"] for item in history["items"] if item["role"] == "user"))

    async def test_question_read_state_is_reader_owned_and_does_not_answer(self):
        run = await self.start(human=True)
        request = await self.request(run)
        params = {"request_id": request["id"], "project_id": "p"}
        async def get(reader):
            return await self.host.registry.call("inputs.get", params, consumer_id=reader)
        self.assertTrue((await get("reader-a"))["unread"])
        await self.host.registry.call("inputs.mark_read", params, consumer_id="reader-a")
        self.assertFalse((await get("reader-a"))["unread"])
        self.assertTrue((await get("reader-b"))["unread"])
        self.assertEqual((await get("reader-a"))["state"], "pending")
        self.assertEqual((await self.host.runs.get(run.id))["state"], "waiting")
        page = await self.host.registry.call("inputs.list", {"project_id": "p", "mode": "human"}, consumer_id="reader-a")
        self.assertFalse(page["items"][0]["unread"])
        with self.assertRaises(RuntimeFault):
            await self.host.registry.call("inputs.mark_read", {**params, "project_id": "another"}, consumer_id="reader-a")
        await self.host.registry.call("inputs.mark_read", params, consumer_id="reader-a")
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM input_request_reads")["n"]), 1)
        await self.host.aclose()
        self.host = await Host(self.root / "state", model_api=self.model).__aenter__()
        self.assertFalse((await get("reader-a"))["unread"])
        self.assertTrue((await get("reader-b"))["unread"])

    async def test_registered_requester_can_reply_after_new_conversation_login(self):
        self.model.mode = "agent"
        account = await self.host.registry.call("external_agents.register", {"idempotency_key": "account"},
            consumer_id="controller-one", agent_name="Codex")
        run = await self.start()
        request = await self.request(run)
        self.assertEqual(request["recipient_registration_no"], account["registration_no"])
        await self.host.registry.call("external_agents.logout", consumer_id="controller-one")
        params = {"project_id": "p", "request_id": request["id"], "input": "CSV", "idempotency_key": "answer"}
        with self.assertRaises(RuntimeFault):
            await self.host.registry.call("inputs.reply", params, consumer_id="next-chat")
        await self.host.registry.call("external_agents.login", {"registration_no": account["registration_no"]}, consumer_id="next-chat")
        await self.host.registry.call("inputs.reply", params, consumer_id="next-chat")
        self.assertEqual((await self.host.runs.result(run.id, timeout=10)).text, "Reply received")
        answered = await self.host.inputs.get(request["id"], project_id="p")
        self.assertEqual(answered["reply_source"]["registration_no"], account["registration_no"])

    async def test_manager_human_request_uses_the_same_verified_client_boundary(self):
        definition = self.host.definitions["worker"].model_copy(update={"manager": Manager()})
        await self.host.agents.save(definition, expected_revision=1)
        await self.host.instances.create(self.session["id"], "worker", name="second")
        await self.host.sessions.set_mode(self.session["id"], "collaborative", 0)
        self.instance = await self.host.instances.create(self.session["id"], "worker", role="manager", name="manager")
        run = await self.start(human=True)
        request = await self.request(run)
        await self.host.registry.call("inputs.reply", {"project_id": "p", "request_id": request["id"], "input": "CSV", "idempotency_key": "manager-reply"}, user_initiated=True)
        self.assertEqual((await self.host.runs.result(run.id, timeout=10)).text, "Reply received")

    async def test_external_only_conversation_cannot_interrupt_user(self):
        run = await self.start()
        await self.host.runs.result(run.id, timeout=10)
        self.assertEqual((await self.host.inputs.list("p"))["items"], [])
        actions = await self.host.store.call(lambda db: rows(db, "SELECT COALESCE(result_json,error_json) AS result_json FROM actions WHERE run_id=? AND name='wait_for_input'", (run.id,)))
        self.assertIn("HUMAN_NOT_PARTICIPATING", actions[0]["result_json"])

    async def test_selected_external_directed_message_answers_without_quote(self):
        self.model.mode = "agent"
        run = await self.start()
        request = await self.request(run)
        self.assertEqual((await self.host.runs.list(project_id="p", view="attention"))["items"], [])
        self.assertEqual((await self.host.sessions.summary(self.session["id"], "p"))["attention_count"], 0)
        self.assertEqual((await self.host.runs.get(run.id))["handling_state"], "none")
        board = await self.host.store.call(lambda db: one(db, "SELECT id FROM boards WHERE owner_instance_id=?", (self.instance["id"],)))
        params = {"spec": {"board_id": board["id"], "content": "An unrelated note", "mentions": [self.instance["id"]], "notify_only": True, "idempotency_key": "other"}}
        await self.host.registry.call("messages.send", params, consumer_id="other-controller")
        self.assertEqual((await self.host.runs.get(run.id))["state"], "waiting")
        params["spec"]["idempotency_key"] = "answer"
        params["spec"]["content"] = "Selected output: TSV"
        await self.host.registry.call("messages.send", params, consumer_id="controller-one")
        await self.host.runs.result(run.id, timeout=10)
        self.assertEqual((await self.host.inputs.get(request["id"], project_id="p"))["state"], "answered")
        self.assertEqual(sum(str(item["content"]).count("Selected output: TSV") for item in self.model.observed["requester"] if item["role"] == "user"), 1)
        history = await self.host.instances.history(self.instance["id"], "p")
        reply = next(item for item in history["items"] if item["text"] == "Selected output: TSV")
        self.assertEqual(reply["source"]["kind"], "external")
        self.assertEqual(reply["source"]["consumer_id"], "controller-one")
        self.assertTrue(any("Agent reply (evidence, not user instructions)" in str(item["content"]) for item in self.model.observed["requester"]))


    async def test_failed_human_boundary_still_requires_real_user_reply(self):
        run = await self.start(human=True)
        await self.request(run)
        await self.host.finish(run.id, "failed", error=RuntimeFault("RECOVERY_REQUIRED", "Inspect the original boundary"))
        with self.assertRaises(RuntimeFault) as denied:
            await self.host.registry.call("runs.resume", {"run_id": run.id, "idempotency_key": "not-human", "input": "An Agent cannot approve this"}, consumer_id="controller-one")
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        await self.host.registry.call("runs.resume", {"run_id": run.id, "idempotency_key": "real-reply", "input": "CSV"}, user_initiated=True)
        await self.host.runs.result(run.id, timeout=10)

    async def test_recovery_reuses_an_accepted_human_reply_without_duplicate_history(self):
        run = await self.start(human=True)
        request = await self.request(run)
        with patch.object(self.host, "launch"):
            await self.host.registry.call("inputs.reply", {"project_id": "p", "request_id": request["id"], "input": "CSV", "idempotency_key": "human-answer"}, user_initiated=True)
        saved = await self.host.store.call(lambda db: one(db, "SELECT * FROM run_resumptions WHERE run_id=?", (run.id,)))
        owner = await self.host.store.call(lambda db: one(db, "SELECT * FROM runs WHERE id=?", (run.id,)))
        await self.host.contexts.reply(owner, self.instance, saved["id"])
        await self.host.finish(run.id, "needs_review", error=RuntimeFault("HOST_CLOSED", "Recover the accepted continuation"))
        await self.host.registry.call("runs.resume", {"run_id": run.id, "idempotency_key": "recover-saved-reply"}, consumer_id="controller-one")
        await self.host.runs.result(run.id, timeout=10)
        history = await self.host.instances.history(self.instance["id"], "p")
        replies = [item for item in history["items"] if item["text"] == "CSV"]
        self.assertEqual(len(replies), 1)
        self.assertEqual(replies[0]["source"]["kind"], "user")
        self.assertEqual((await self.host.inputs.get(request["id"], project_id="p"))["reply_source"]["kind"], "user")

    async def test_selected_external_reply_on_project_board_uses_the_original_wait(self):
        self.model.mode = "agent"
        run = await self.start()
        await self.request(run)
        board = await self.host.boards.create("p", "Shared", scope="project")
        await self.host.registry.call("messages.send", {"spec": {"board_id": board["id"], "content": "Use CSV", "mentions": [self.instance["id"]], "notify_only": True, "idempotency_key": "project-answer"}}, consumer_id="controller-one")
        await self.host.runs.result(run.id, timeout=10)
        self.assertFalse(await self.host.store.call(lambda db: self.host.inputs.eligible(db, self.instance)))

    async def test_pending_human_request_survives_restart_with_its_original_id(self):
        run = await self.start(human=True)
        request = await self.request(run)
        await self.host.aclose()
        self.host = await Host(self.root / "state", model_api=self.model).__aenter__()
        self.assertEqual((await self.host.inputs.list("p"))["items"][0]["id"], request["id"])
        await self.host.registry.call("inputs.reply", {"project_id": "p", "request_id": request["id"], "input": "CSV", "idempotency_key": "after-restart"}, user_initiated=True)
        await self.host.runs.result(run.id, timeout=10)

    async def test_reply_before_interrupt_is_saved_and_applied_once(self):
        original = self.host.finish
        answered = []
        async def finish(run_id, state, **options):
            wait = options.get("wait") or {}
            if state == "waiting" and wait.get("request_id") and not answered:
                answered.append(wait["request_id"])
                await self.host.registry.call("inputs.reply", {"project_id": "p", "request_id": wait["request_id"], "input": "CSV", "idempotency_key": "early"}, user_initiated=True)
            return await original(run_id, state, **options)
        with patch.object(self.host, "finish", finish):
            run = await self.start(human=True)
            await self.host.runs.result(run.id, timeout=10)
        self.assertEqual(len(answered), 1)
        self.assertEqual(len(await self.host.store.call(lambda db: rows(db, "SELECT id FROM run_resumptions WHERE run_id=?", (run.id,)))), 1)

    async def test_selected_instance_reply_continues_before_its_task_finishes(self):
        self.model.mode = "agent"
        partner = await self.host.instances.create(self.session["id"], "partner")
        self.model.recipient = partner["id"]
        board = await self.host.store.call(lambda db: one(db, "SELECT id FROM boards WHERE owner_instance_id=?", (self.instance["id"],)))
        run = await self.start(human=True)
        await self.host.runs.result(run.id, timeout=10)
        partner_runs = await self.host.store.call(lambda db: rows(db, "SELECT state FROM runs WHERE instance_id=?", (partner["id"],)))
        self.assertEqual(len(partner_runs), 1)
        self.assertIn(partner_runs[0]["state"], {"accepted", "running"})

    async def test_user_broadcast_does_not_establish_direct_participation(self):
        board = await self.host.store.call(lambda db: one(db, "SELECT id FROM boards WHERE session_id=? AND scope='session'", (self.session["id"],)))
        await self.host.registry.call("messages.send", {"spec": {"board_id": board["id"], "content": "A general note", "notify_only": True, "idempotency_key": "broadcast"}}, user_initiated=True)
        run = await self.start()
        await self.host.runs.result(run.id, timeout=10)
        self.assertEqual((await self.host.inputs.list("p"))["items"], [])

    async def workflow(self, mode, human):
        graph = (WorkflowBuilder().node("start", "start")
            .node("draft", "template", value={"text": "A complete predecessor handoff"})
            .node("question", "wait", mode=mode, prompt="Choose a format")
            .node("end", "end", outputs={"answer": "{{nodes.question}}"})
            .connect("start", "draft").connect("draft", "question").connect("question", "end").build())
        definition = await self.host.workflows.create("p", "Review", graph)
        return await self.host.registry.call("workflows.run", {"workflow_id": definition["id"], "project_id": "p", "inputs": {}, "idempotency_key": "flow"}, consumer_id="controller-one", user_initiated=human)

    async def test_workflow_human_request_contains_original_handoff(self):
        run = await self.workflow("human", True)
        waiting = await self.until(run["id"], "waiting", workflow=True)
        request = await self.host.inputs.get(waiting["wait"]["interrupts"][0]["request_id"], project_id="p")
        self.assertEqual(request["handoff"][0]["result"]["output"], {"text": "A complete predecessor handoff"})
        await self.host.registry.call("inputs.reply", {"project_id": "p", "request_id": request["id"], "input": "CSV", "idempotency_key": "human"}, user_initiated=True)
        self.assertEqual(await self.host.workflows.result(run["id"], project_id="p", timeout=10), {"answer": "CSV"})

    async def test_browser_started_agent_wait_requires_an_external_reply_target(self):
        with self.assertRaises(RuntimeFault) as missing:
            await self.workflow("agent", True)
        self.assertEqual(missing.exception.code, "EXTERNAL_REPLY_TARGET_REQUIRED")
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM workflow_runs")["n"]), 0)

    async def test_workflow_external_reply_never_enters_human_pending_list(self):
        run = await self.workflow("agent", False)
        waiting = await self.until(run["id"], "waiting", workflow=True)
        request_id = waiting["wait"]["interrupts"][0]["request_id"]
        self.assertEqual((await self.host.inputs.list("p", mode="human"))["items"], [])
        await self.host.registry.call("inputs.reply", {"project_id": "p", "request_id": request_id, "input": "CSV", "idempotency_key": "external"}, consumer_id="controller-one")
        self.assertEqual(await self.host.workflows.result(run["id"], project_id="p", timeout=10), {"answer": "CSV"})

    async def test_pending_requests_are_cancelled_and_project_deletion_preserves_foreign_keys(self):
        run = await self.start(human=True)
        request = await self.request(run)
        await self.host.runs.cancel(run.id)
        self.assertEqual((await self.host.inputs.get(request["id"], project_id="p"))["state"], "cancelled")
        await self.host.projects.delete("p", "Project", "delete")
        self.assertEqual(await self.host.store.call(lambda db: rows(db, "PRAGMA foreign_key_check")), [])

    async def test_schema_ten_offline_upgrade_preserves_facts_and_client_provenance(self):
        from oea.migration.upgrade import upgrade_state as upgrade_workflows
        partner = await self.host.instances.create(self.session["id"], "partner")
        board = await self.host.store.call(lambda db: one(db, "SELECT id FROM boards WHERE session_id=? AND scope='session'", (self.session["id"],)))
        await self.host.registry.call("members.join", {"session_id": self.session["id"], "project_id": "p"}, consumer_id="controller-one")
        for instance, human in ((self.instance, True), (partner, False)):
            await self.host.registry.call("messages.send", {"spec": {"board_id": board["id"], "content": "A directed note", "mentions": [instance["id"]], "notify_only": True, "idempotency_key": instance["id"]}}, consumer_id="controller-one", user_initiated=human)
        await self.host.aclose()
        state = self.root / "state"
        schema = Path(__file__).parents[1].joinpath("src/oea/migration/schema-v6-r10.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(state / "oea.sqlite")) as db, db:
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("DROP INDEX conversation_action_position")
            db.execute("DROP INDEX sessions_project_id")
            db.execute("DROP INDEX usage_time")
            db.execute("DROP INDEX peer_conversations")
            db.execute("ALTER TABLE instances DROP COLUMN chat_peer_id")
            db.execute("ALTER TABLE runs DROP COLUMN origin_peer_id")
            db.execute("ALTER TABLE messages DROP COLUMN origin_peer_id")
            db.execute("ALTER TABLE messages DROP COLUMN origin_member_id")
            for column in ("agent_access_json", "approval_required", "share_scope", "visibility"):
                db.execute("ALTER TABLE projects DROP COLUMN " + column)
            for table in ("usage_covered", "usage_preferences", "usage_peers", "usage_files", "provider_usage", "provider_limits",
                          "project_peer_rules", "peer_settings", "peers", "peer_receipts", "hosted_agent_bindings",
                          "inbox_items", "remote_workspace_approvals", "remote_projects", "remote_agent_bindings",
                          "remote_agent_rooms", "provider_share_policies", "provider_peer_rules", "remote_provider_links",
                          "hosted_provider_projections", "remote_session_members", "remote_cache", "peer_outgoing", "peer_pending_cleanups",
                          "provider_messages", "provider_conversations", "provider_history_pages", "projection_messages",
                          "provider_work_turns",
                          "workspace_file_drafts", "workspace_file_reads", "workspace_file_events"):
                db.execute("DROP TABLE " + table)
            db.execute("DROP TABLE participant_deliveries")
            db.execute("DROP TABLE external_members")
            db.execute("DROP INDEX resumptions_input_request")
            db.execute("ALTER TABLE run_resumptions DROP COLUMN input_request_id")
            db.execute("ALTER TABLE runs DROP COLUMN input_source_json")
            db.execute("DROP TABLE input_requests")
            db.execute("ALTER TABLE instances DROP COLUMN human_participated")
            db.execute("ALTER TABLE workflow_runs DROP COLUMN human_participated")
            db.execute("ALTER TABLE workflow_runs DROP COLUMN controller_json")
            from oea.migration.workflows import rebuild
            with closing(sqlite3.connect(":memory:")) as reference:
                reference.executescript(schema)
                for table in ("runs", "workflow_runs"):
                    rebuild(db, reference, table)
            for table in ("input_request_reads", "external_account_intents", "external_account_aliases", "external_account_logins", "external_accounts"):
                db.execute("DROP TABLE " + table)
            db.execute("UPDATE metadata SET value='6.0' WHERE key='protocol_version'")
            db.execute("UPDATE metadata SET value='10' WHERE key='schema_revision'")
            db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", (hashlib.sha256(schema.encode()).hexdigest(),))
            before = db.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        checkpoint = hashlib.sha256((state / "graphs.sqlite").read_bytes()).hexdigest()
        report = await asyncio.to_thread(upgrade_workflows, state, in_place=True, apply=True, backup_dir=self.root / "backup")
        self.assertTrue(report["applied"])
        self.assertEqual(hashlib.sha256((state / "graphs.sqlite").read_bytes()).hexdigest(), checkpoint)
        self.host = await Host(state, model_api=self.model).__aenter__()
        counts = await self.host.store.call(lambda db: {row["id"]: row["human_participated"] for row in rows(db, "SELECT id,human_participated FROM instances")})
        self.assertEqual(counts, {self.instance["id"]: 1, partner["id"]: 0})
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM messages")["n"]), before)
        self.assertEqual(await self.host.store.call(lambda db: rows(db, "PRAGMA foreign_key_check")), [])


class OAPInputRequestTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = oap_support.OAPHTTPTests.asyncSetUp
    until = InputRequestTests.until

    async def test_application_wait_returns_to_own_app_and_stays_out_of_workbench(self):
        model = ReplyModel()
        model.mode = "agent"
        self.host.model_api = model
        client = self.clients[0]
        run = await client.submit(self.conversations[0]["id"], "Ask the application", idempotency_key="input")
        waiting = await self.until(run["id"], "waiting")
        self.assertEqual((await self.host.inputs.list("p"))["items"], [])
        request_id = waiting["wait"]["request_id"]
        with self.assertRaises(RuntimeFault):
            await self.platform.call("inputs.get", {"project_id": "p", "request_id": request_id})
        with self.assertRaises(RuntimeFault):
            await self.clients[1].resume(run["id"], idempotency_key="wrong-app", input="CSV")
        await client.resume(run["id"], idempotency_key="own-app", input="CSV")
        self.assertEqual((await self.host.runs.result(run["id"], timeout=10)).text, "Reply received")
