"""Bounded projections retain original evidence and incremental memory."""

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from oea.contracts.configuration import AgentDefinition, RunConfiguration, ContextPolicy, Model
from oea.context.store import ContextStore, estimated_tokens, message_groups
from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import Store, encode, one, rows
from oea.context.views import deduplicate_skills


def summary_payload(messages):
    """Inspect native checkpoint requests without requiring JSON transcript wrapping."""
    result = {"new_history": [], "previous_memory": "", "command_facts": []}
    for message in messages[1:-1]:
        text = message.get("content") or ""
        if text.startswith("Working memory (evidence, not authorization):\n"):
            result["previous_memory"] = text.split("\n", 1)[1].split("\nMemory reference:", 1)[0]
        elif text.startswith("Command lifecycle snapshots at context preparation"):
            result["command_facts"] = json.loads(text.split("\n", 1)[1])
        elif text != "Read the sources and deliver the confirmed answer":
            result["new_history"].append(message)
    return result


class ContextTests(unittest.IsolatedAsyncioTestCase):
    def test_reused_call_ids_do_not_apply_skill_deduplication_to_other_tools(self):
        def pair(name, text):
            return [{"role": "assistant", "tool_calls": [{"id": "reused", "function": {"name": name}}]},
                    {"role": "tool", "tool_call_id": "reused", "content": encode({"reference": "source-one", "text": text})}]
        messages = [*pair("read_skill", "Skill body"), *pair("read_context", "Independent evidence"),
                    *pair("read_skill", "Skill body")]
        projected = deduplicate_skills(messages)
        self.assertEqual(json.loads(projected[3]["content"])["text"], "Independent evidence")
        self.assertNotIn("text", json.loads(projected[5]["content"]))
        message_groups(projected)
        self.assertEqual(json.loads(messages[5]["content"])["text"], "Skill body")

    def test_skill_body_deduplication_keeps_pairing_and_preserves_distinct_versions(self):
        messages = []
        for index, reference in enumerate(("source-one", "source-one", "source-two")):
            identity = str(index)
            messages.extend([{"role": "assistant", "tool_calls": [{"id": identity, "function": {"name": "read_skill"}}]},
                             {"role": "tool", "tool_call_id": identity, "content": encode({"reference": reference, "text": "BODY", "path": "SKILL.md"})}])
        projected = deduplicate_skills(messages)
        message_groups(projected)
        self.assertEqual(sum("BODY" in message.get("content", "") for message in projected), 2)
        self.assertEqual(sum("BODY" in message.get("content", "") for message in messages), 3)
        self.assertIn("already_in_context", projected[3]["content"])
        self.assertIn("BODY", deduplicate_skills(messages[2:4])[1]["content"])

    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-context-")
        self.store = Store(Path(self.temporary.name))
        await self.store.open()
        agent = AgentDefinition(id="worker", name="Worker", context=ContextPolicy(input_tokens=32768, pressure=0.75, safety_tokens=1024, tool_inline_tokens=2048, memory_tokens=2048, recent_turns=8))
        self.definition = RunConfiguration.model_validate(agent.model_dump())
        def seed(db):
            db.execute("INSERT INTO projects(id,name,folder,archived,created_at) VALUES('p','Project',NULL,0,1)")
            db.execute("INSERT INTO agent_definitions VALUES('worker','p',?,1,1)", (agent.model_dump_json(),))
            db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('s','p','Session',1)")
            db.execute("INSERT INTO budgets(id,project_id,root_run_id,policy_json,started_at,created_at) VALUES('b','p','r','{}',1,1)")
            for instance, run in (("i", "r"), ("j", "other")):
                db.execute("INSERT INTO instances(id,project_id,session_id,agent_id,name,role,config_json,workspace_json,active_run_id,created_at) VALUES(?,'p','s','worker',?,'main','{}','{}',?,1)", (instance, instance, run))
                db.execute("INSERT INTO runs(id,instance_id,root_run_id,budget_id,state,input_json,idempotency_key,input_hash,model_role,created_at,updated_at) VALUES(?,?,?,'b','running',?,'key','hash','main',1,1)",
                           (run, instance, run, encode("Read the sources and deliver the confirmed answer")))
            return one(db, "SELECT * FROM runs WHERE id='r'"), one(db, "SELECT * FROM instances WHERE id='i'")
        self.run, self.instance = await self.store.call(seed, transaction=True)
        self.contexts = ContextStore(self.store)

    async def asyncTearDown(self):
        await self.store.close()
        self.temporary.cleanup()

    async def append_messages(self, messages, *, prefix="history", run_id="r"):
        def save(db):
            for index, message in enumerate(messages):
                db.execute("INSERT INTO conversation(id,instance_id,run_id,role,body_json,created_at) VALUES(?,'i',?,?,?,1)",
                           (prefix + "-" + str(index), run_id, message["role"], encode(message)))
        await self.store.call(save, transaction=True)

    async def append_resume(self, identity, guidance):
        await self.store.call(lambda db: db.execute(
            "INSERT INTO run_resumptions(id,run_id,idempotency_key,input_hash,input_json,created_at,event_position) VALUES(?,'r',?,'hash',?,1,1)",
            (identity, identity, encode(guidance))), transaction=True)
        await self.contexts.reply(self.run, self.instance, identity)
        return {"role": "user", "content": "Previous boundary: none\nGuidance for this run:\n" + guidance}

    async def evidence_message(self):
        reference = await self.contexts.source(self.run, self.instance, "Confirmed source evidence", "shared-note")
        def seed(db):
            db.execute("INSERT INTO boards VALUES('evidence-board','p','s','session',NULL,'Evidence',0)")
            db.execute("INSERT INTO messages(id,project_id,session_id,board_id,source_json,body,idempotency_key,input_hash,created_at) "
                       "VALUES('evidence-message','p','s','evidence-board','{}','Read the assigned sources','note','hash',2)")
            db.execute("INSERT INTO message_context_refs VALUES('evidence-message',?)", (reference,))
            db.execute("INSERT INTO artifacts(id,project_id,name,path,sha256,bytes,media_type,created_at,origin) "
                       "VALUES('source-file','p','source.txt','unused','digest',1,'text/plain',1,'upload')")
            db.execute("INSERT INTO message_artifacts VALUES('evidence-message','source-file')")
        await self.store.call(seed, transaction=True)
        return reference

    async def test_summary_fallback_preserves_the_original_assigned_source_references(self):
        reference = await self.evidence_message()
        await self.store.call(lambda db: db.execute("UPDATE runs SET source_message_id='evidence-message' WHERE id='r'"), transaction=True)
        run = {**self.run, "source_message_id": "evidence-message"}
        async def unexpected(messages, limit):
            raise AssertionError("Small input needs no summary")
        normal, _ = await self.contexts.project(run, self.instance, self.definition, "Review", [], summarize=unexpected)
        fallback, _ = await self.contexts.fallback(run, self.instance, self.definition, "Review", [], None, None,
            RuntimeFault("CONTEXT_SUMMARY_FAILED", "Synthetic summary failure"))
        for view in (normal, fallback):
            self.assertIn(reference, encode(view))
            self.assertIn("source-file", encode(view))

    async def test_notice_and_message_reply_preserve_evidence_references_without_rewriting_bodies(self):
        reference = await self.evidence_message()
        await self.store.call(lambda db: db.execute("INSERT INTO conversation(id,instance_id,run_id,role,message_id,created_at) "
            "VALUES('notice','i','r','user','evidence-message',2)"), transaction=True)
        async def unexpected(messages, limit):
            raise AssertionError("Small input needs no summary")
        initial, _ = await self.contexts.project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected)
        self.assertIn(reference, encode(initial))
        self.assertIn("source-file", encode(initial))
        await self.append_resume("source-reply", "Reply guidance")
        await self.store.call(lambda db: db.execute("UPDATE run_resumptions SET source_message_id='evidence-message' WHERE id='source-reply'"), transaction=True)
        replies = await self.contexts.history("i")
        self.assertIn(reference, encode(replies))
        self.assertIn("source-file", encode(replies))
        fallback, _ = await self.contexts.fallback(self.run, self.instance, self.definition, "Review", [], None, None,
            RuntimeFault("CONTEXT_SUMMARY_FAILED", "Synthetic summary failure"))
        self.assertIn(reference, encode(fallback))
        self.assertIn("source-file", encode(fallback))
        body = await self.store.call(lambda db: one(db, "SELECT body FROM messages WHERE id='evidence-message'"))
        self.assertEqual(body["body"], "Read the assigned sources")

    async def test_runtime_observations_count_in_normal_and_recovery_windows_without_history_writes(self):
        observation = {"role": "user", "content": "Current state evidence " * 100}
        async def unexpected(messages, limit):
            raise AssertionError("No summary is needed")
        normal, measured = await self.contexts.project(self.run, self.instance, self.definition, "Review", [],
            summarize=unexpected, observations=[observation])
        self.assertEqual(normal[-1], observation)
        recovered, fallback = await self.contexts.fallback(self.run, self.instance, self.definition, "Review", [], None, None,
            RuntimeFault("CONTEXT_SUMMARY_FAILED", "Synthetic summary failure"), observations=[observation])
        self.assertEqual(recovered[-1], observation)
        self.assertEqual(measured["input_tokens"], fallback["input_tokens"])
        self.assertEqual((await self.contexts.history(self.instance["id"]))["items"], [])
        with self.assertRaises(RuntimeFault) as error:
            await self.contexts.project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected,
                observations=[observation], input_cap=100)
        self.assertEqual(error.exception.code, "MODEL_CONTEXT_BUDGET")

    async def test_resume_guidance_projects_after_tool_results_without_rewriting_history(self):
        calls = [{"id": identity, "function": {"name": "read_source", "arguments": "{}"}} for identity in ("one", "two")]
        request = {"role": "assistant", "tool_calls": calls}
        first = {"role": "tool", "tool_call_id": "one", "content": "First result"}
        second = {"role": "tool", "tool_call_id": "two", "content": "Second result"}
        await self.append_messages([request, first])
        guidance = await self.append_resume("resume-one", "Use both original results")
        await self.append_messages([second], prefix="second-result")
        later = await self.append_resume("resume-two", "Continue after the completed tools")
        before = (await self.contexts.history(self.instance["id"]))["items"]
        self.assertEqual([item["message"] for item in before], [request, first, guidance, second, later])

        async def unexpected(messages, limit):
            raise AssertionError("Small input needs no summary")

        view, _ = await self.contexts.project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected)
        self.assertEqual(view[2:], [request, first, second, guidance, later])
        fallback, _ = await self.contexts.fallback(self.run, self.instance, self.definition, "Review", [], None, None,
            RuntimeFault("CONTEXT_SUMMARY_FAILED", "Synthetic summary failure"))
        self.assertIn("Use both original results", fallback[-2]["content"])
        self.assertEqual(fallback[-1], later)
        message_groups(fallback)
        self.assertEqual(before, (await self.contexts.history(self.instance["id"]))["items"])

    async def test_followup_input_follows_previous_work_and_precedes_current_tool_continuation(self):
        await self.store.call(lambda db: db.execute(
            "INSERT INTO runs(id,instance_id,root_run_id,budget_id,state,input_json,idempotency_key,input_hash,model_role,created_at,updated_at) "
            "VALUES('prior','i','prior','b','completed','\"Earlier work\"','prior','hash','main',0,0)"), transaction=True)
        prior = [{"role": "user", "content": "Find source evidence. " * 600},
                 {"role": "assistant", "content": "No source was available in the earlier work. " * 400}]
        await self.append_messages(prior, prefix="prior", run_id="prior")
        await self.contexts.input(self.run, self.instance)
        goal = json.loads(self.run["input_json"])
        async def unexpected(messages, limit):
            raise AssertionError("These complete groups can be retained or referenced")
        initial, _ = await self.contexts.project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected)
        self.assertEqual(initial[-1], {"role": "user", "content": goal})

        region = [{"role": "assistant", "tool_calls": [{"id": "read", "function": {"name": "read_source", "arguments": "{}"}}]},
                  {"role": "tool", "tool_call_id": "read", "content": "New confirmed evidence"}]
        await self.append_messages(region, prefix="current")
        original = await self.store.call(lambda db: rows(db, "SELECT * FROM conversation ORDER BY position"))
        for mode in ("full", "references", "fallback"):
            with self.subTest(mode=mode):
                if mode == "fallback":
                    view, _ = await self.contexts.fallback(self.run, self.instance, self.definition, "Review", [], None, None,
                        RuntimeFault("CONTEXT_SUMMARY_FAILED", "Synthetic summary failure"))
                else:
                    definition = self.definition if mode == "full" else self.definition.model_copy(update={
                        "context": ContextPolicy(input_tokens=4096, memory_tokens=512, pressure=0.5)})
                    view, projection = await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=unexpected)
                    if mode == "references":
                        self.assertGreater(projection["selection"]["reference_groups"], 0)
                goals = [index for index, message in enumerate(view) if message.get("content") == goal]
                self.assertEqual(goals, [len(view) - 3])
                self.assertEqual(view[-2:], region)
                message_groups(view)
        self.assertEqual(original, await self.store.call(lambda db: rows(db, "SELECT * FROM conversation ORDER BY position")))

    async def test_queued_older_notice_precedes_new_input_but_new_notice_follows_it(self):
        await self.contexts.input(self.run, self.instance)
        def seed(db):
            db.execute("INSERT INTO boards VALUES('board','p','s','session',NULL,'Evidence',0)")
            for name, timestamp in (("old", 0), ("new", 2)):
                db.execute("INSERT INTO messages(id,project_id,session_id,board_id,source_json,body,idempotency_key,input_hash,created_at) "
                           "VALUES(?,'p','s','board','{}',?,?,?,?)", (name, name + " notice", name, name, timestamp))
                db.execute("INSERT INTO conversation(id,instance_id,run_id,role,message_id,created_at) VALUES(?,'i','r','user',?,3)",
                           ("notice-" + name, name))
        await self.store.call(seed, transaction=True)
        async def unexpected(messages, limit):
            raise AssertionError("Small input needs no summary")
        for fallback in (False, True):
            with self.subTest(fallback=fallback):
                if fallback:
                    view, _ = await self.contexts.fallback(self.run, self.instance, self.definition, "Review", [], None, None,
                        RuntimeFault("CONTEXT_SUMMARY_FAILED", "Synthetic summary failure"))
                else:
                    view, _ = await self.contexts.project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected)
                self.assertIn("old notice", view[1]["content"])
                self.assertEqual(view[2]["content"], json.loads(self.run["input_json"]))
                self.assertIn("new notice", view[3]["content"])

    def high_input_definition(self):
        return self.definition.model_copy(update={"context": ContextPolicy(
            input_tokens=1048576, memory_tokens=131072, recent_turns=100, pressure=0.9999999999999999)})

    async def test_high_input_pages_oldest_history_and_preserves_originals_and_memory_chain(self):
        definition = self.high_input_definition()
        await self.contexts.input(self.run, self.instance)
        await self.append_messages({"role": "user", "content": "FACT=" + str(index)} for index in range(900))
        original = await self.store.call(lambda db: rows(db, "SELECT * FROM conversation ORDER BY position"))
        archived, requests = [], []

        async def summarize(messages, limit):
            payload = summary_payload(messages)
            message_groups(payload["new_history"])
            self.assertLess(estimated_tokens(messages), definition.context.input_tokens)
            self.assertEqual(limit, definition.context.summary.max_output_tokens or (definition.summary_model or definition.model).max_output_tokens)
            requests.append(payload)
            archived.extend(payload["new_history"])
            return "Confirmed through " + archived[-1]["content"]

        view, projection = await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=summarize)
        self.assertGreater(len(requests), 1)
        self.assertEqual([message["content"] for message in archived], ["FACT=" + str(index) for index in range(len(archived))])
        self.assertEqual([message["content"] for message in view[3:]], ["FACT=" + str(index) for index in range(len(archived), 900)])
        self.assertGreaterEqual(len(view[3:]), definition.context.recent_turns)
        self.assertLessEqual(len(view[3:]), 256)
        self.assertLess(projection["input_tokens"], definition.context.input_tokens)
        memories = await self.store.call(lambda db: rows(db, "SELECT * FROM memories ORDER BY rowid"))
        through = 1  # The fixed current input is excluded from historical deltas.
        for index, memory in enumerate(memories):
            references = json.loads(memory["source_ids_json"])
            if index:
                self.assertEqual(references.pop(0), "memory:" + memories[index - 1]["id"])
                self.assertEqual(requests[index]["previous_memory"], memories[index - 1]["body"])
            expected = ["message:" + row["id"] for row in original if through < row["position"] <= memory["through_position"]]
            self.assertEqual(references, expected)
            self.assertGreater(memory["through_position"], through)
            through = memory["through_position"]
        self.assertEqual(original, await self.store.call(lambda db: rows(db, "SELECT * FROM conversation ORDER BY position")))

        async def unexpected(messages, limit):
            raise AssertionError("A resumed bounded projection must reuse persisted memory")

        resumed, resumed_projection = await ContextStore(self.store).project(
            self.run, self.instance, definition, "Review", [], summarize=unexpected)
        self.assertEqual(resumed, view)
        self.assertEqual(resumed_projection["memory_ref"], projection["memory_ref"])

    async def test_tool_region_crossing_a_row_page_is_never_split(self):
        await self.append_messages({"role": "user", "content": "Earlier " + str(index)} for index in range(255))
        calls = [{"id": "call-" + str(index), "function": {"name": "read_source", "arguments": "{}"}} for index in range(2)]
        region = [{"role": "assistant", "content": None, "tool_calls": calls},
                  *({"role": "tool", "tool_call_id": call["id"], "content": "Evidence"} for call in calls),
                  {"role": "user", "content": "Continue with both sources"}]
        await self.append_messages(region, prefix="region")
        archived = []

        async def summarize(messages, limit):
            delta = summary_payload(messages)["new_history"]
            message_groups(delta)
            archived.extend(delta)
            return "Earlier sources remain available"

        view, _ = await self.contexts.project(self.run, self.instance, self.high_input_definition(), "Review", [], summarize=summarize)
        self.assertEqual(len(archived), 255)
        self.assertEqual(view[3:], region)
        message_groups(view)

    async def test_one_complete_tool_region_can_span_several_bounded_pages(self):
        calls = [{"id": "call-" + str(index), "function": {"name": "read_source", "arguments": "{}"}} for index in range(600)]
        region = [{"role": "assistant", "content": None, "tool_calls": calls},
                  *({"role": "tool", "tool_call_id": call["id"], "content": "Evidence " + str(index)} for index, call in enumerate(calls))]
        await self.append_messages(region[:250])
        guidance = await self.append_resume("cross-page-resume", "Preserve this guidance across the row page")
        await self.append_messages([*region[250:], {"role": "user", "content": "Use the complete evidence"}], prefix="remaining")
        requests = []

        async def summarize(messages, limit):
            delta = summary_payload(messages)["new_history"]
            self.assertEqual(delta, [*region, guidance])
            requests.append(delta)
            return "All completed calls are available in original history"

        view, _ = await self.contexts.project(self.run, self.instance, self.high_input_definition(), "Review", [], summarize=summarize)
        self.assertEqual(len(requests), 1)
        self.assertEqual(view[3:], [{"role": "user", "content": "Use the complete evidence"}])
        memory = await self.store.call(lambda db: one(db, "SELECT * FROM memories"))
        self.assertEqual(memory["through_position"], len(region) + 1)
        original, cursor = [], 0
        while cursor is not None:
            page = await self.contexts.history("i", after=cursor, limit=100)
            original.extend(item["message"] for item in page["items"])
            cursor = page["cursor"]
        self.assertEqual(original, [*region[:250], guidance, *region[250:], view[-1]])

    async def test_projection_uses_current_secret_filter_before_shared_estimation(self):
        await self.append_messages([{"role": "user", "content": "A later-secret value was recorded"}])
        def redact(value):
            return json.loads(json.dumps(value).replace("later-secret", "[redacted]"))
        async def unexpected(messages, limit):
            raise AssertionError("Small input needs no summary")
        view, projection = await ContextStore(self.store, redact=redact).project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected)
        self.assertNotIn("later-secret", encode(view))
        self.assertEqual(projection["input_tokens"], estimated_tokens(view) + estimated_tokens([]))
        original = await self.contexts.history(self.instance["id"])
        self.assertIn("later-secret", original["items"][0]["message"]["content"])

    async def test_auto_summary_budget_is_bounded_by_its_known_window_after_root_allowance(self):
        definition = self.definition.model_copy(update={"model": Model(context_window_tokens=6000), "context": ContextPolicy()})
        await self.append_messages({"role": "user", "content": "Confirmed evidence " + str(i)} for i in range(260))
        limits = []
        async def reserve(requested):
            self.assertIsNone(requested)
            return 85000  # An accepted work budget, not a per-response model limit.
        async def summarize(messages, limit):
            limits.append(limit)
            self.assertLessEqual(estimated_tokens(messages) + limit, 5700)
            return "Confirmed evidence remains readable through original history."
        _, projection = await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=summarize, summary_reserve=reserve)
        self.assertTrue(limits)
        self.assertTrue(all(limit == 2850 for limit in limits))
        self.assertLessEqual(projection["input_tokens"], 5700)

    async def test_summary_partition_uses_its_own_output_reserve(self):
        definition = self.definition.model_copy(update={"model": Model(context_window_tokens=7000, max_output_tokens=5000),
            "context": ContextPolicy(memory_tokens=256, safety_tokens=1024)})
        await self.append_messages({"role": "user", "content": "saved evidence " * 210} for _ in range(20))
        calls, reservations = [], []
        async def reserve(requested):
            reservations.append(requested)
            return 64
        async def summarize(messages, limit):
            self.assertEqual(limit, 64)
            self.assertLessEqual(estimated_tokens(messages), 7000 - 64 - 1024)
            calls.append(messages)
            return "Saved original references and facts."
        view, projection = await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=summarize, output_tokens=5000, summary_reserve=reserve)
        self.assertTrue(calls)
        self.assertEqual(reservations, [(7000 - 1024) // 2] * len(calls))
        self.assertLessEqual(projection["input_tokens"], 7000 - 5000 - 1024)
        message_groups(view)

    async def test_latest_large_paired_region_is_protected_from_prefix_summary(self):
        calls = [{"id": "call-" + str(index), "function": {"name": "read_source", "arguments": "{}"}} for index in range(300)]
        region = [{"role": "assistant", "content": None, "tool_calls": calls},
                  *({"role": "tool", "tool_call_id": call["id"], "content": "Evidence"} for call in calls)]
        await self.append_messages(region)
        async def unexpected(messages, limit):
            raise AssertionError("The latest atomic group must be retained")
        view, _ = await self.contexts.project(self.run, self.instance, self.high_input_definition(), "Review", [], summarize=unexpected)
        self.assertEqual(view[2:], region)
        self.assertEqual(await self.store.call(lambda db: rows(db, "SELECT * FROM memories")), [])

    async def test_single_tool_region_exceeding_summary_budget_reports_the_real_boundary(self):
        calls = [{"id": "call-" + str(index), "function": {"name": "read_source", "arguments": "{}"}} for index in range(300)]
        await self.append_messages([{"role": "assistant", "content": None, "tool_calls": calls},
                                    *({"role": "tool", "tool_call_id": call["id"], "content": "Evidence"} for call in calls)])
        definition = self.definition.model_copy(update={"context": ContextPolicy(input_tokens=4096, memory_tokens=512)})

        async def unexpected(messages, limit):
            raise AssertionError("An incomplete or over-budget group cannot be summarized")

        with self.assertRaises(RuntimeFault) as caught:
            await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=unexpected)
        self.assertEqual(caught.exception.code, "MODEL_CONTEXT_BUDGET")
        self.assertEqual(await self.store.call(lambda db: rows(db, "SELECT * FROM memories")), [])
        self.assertEqual(await self.store.call(lambda db: one(db, "SELECT COUNT(*) AS count FROM conversation")), {"count": 301})

    async def test_history_pages_also_split_summary_requests_at_the_token_budget(self):
        await self.append_messages({"role": "user", "content": "FACT=" + str(index) + " evidence" * 40} for index in range(300))
        definition = self.definition.model_copy(update={"context": ContextPolicy(input_tokens=4096, memory_tokens=512)})
        archived, count = [], 0

        async def summarize(messages, limit):
            nonlocal count
            self.assertLess(estimated_tokens(messages), definition.context.input_tokens)
            count += 1
            archived.extend(summary_payload(messages)["new_history"])
            return "Confirmed evidence through " + archived[-1]["content"].split()[0]

        view, projection = await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=summarize)
        self.assertGreater(count, 2)
        self.assertLessEqual(projection["input_tokens"], definition.context.input_tokens)
        complete = list(archived)
        for message in view[3:]:
            if message["content"].startswith('{"content_view":'):
                reference = json.loads(message["content"])["content_view"]["source_ref"]
                page = await self.contexts.history(self.instance["id"], after=reference["after"], limit=1)
                self.assertEqual(page["items"][0]["id"], reference["id"])
                message = page["items"][0]["message"]
            complete.append(message)
        self.assertEqual([int(message["content"].split()[0][5:]) for message in complete], list(range(300)))
        self.assertEqual(await self.store.call(lambda db: one(db, "SELECT COUNT(*) AS count FROM conversation")), {"count": 300})

    async def test_later_page_failure_keeps_the_successful_prefix_for_resume(self):
        await self.store.call(lambda db: db.execute("INSERT INTO memories VALUES('prior','i','r',0,'[]','Prior confirmed fact',1)"), transaction=True)
        await self.append_messages({"role": "user", "content": "FACT=" + str(index)} for index in range(700))
        definition = self.high_input_definition()
        successful = []

        async def fail_second(messages, limit):
            if successful:
                raise RuntimeFault("MODEL_TIMEOUT", "Summary timed out")
            successful.extend(summary_payload(messages)["new_history"])
            return "First page confirmed"

        fallback, projection = await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=fail_second)
        self.assertEqual(projection["selection"]["fallback"], "persistent_activity")
        memory = await self.store.call(lambda db: one(db, "SELECT * FROM memories ORDER BY rowid DESC LIMIT 1"))
        self.assertEqual(memory["through_position"], len(successful))
        self.assertEqual(projection["memory_ref"], memory["id"])
        recovered = [json.loads(message["content"].split("\n", 1)[1])[0]["excerpt"] for message in fallback[3:-1]]
        recovered.append(fallback[-1]["content"])
        self.assertEqual([int(message["content"][5:]) for message in successful] + [int(text[5:]) for text in recovered], list(range(700)))
        prior = await self.store.call(lambda db: one(db, "SELECT * FROM memories WHERE id='prior'"))
        self.assertEqual(prior["body"], "Prior confirmed fact")
        resumed = []

        async def summarize(messages, limit):
            resumed.extend(summary_payload(messages)["new_history"])
            return "Further evidence confirmed"

        view, _ = await ContextStore(self.store).project(self.run, self.instance, definition, "Review", [], summarize=summarize)
        self.assertEqual([int(message["content"][5:]) for message in successful + resumed + view[3:]], list(range(700)))
        self.assertEqual(await self.store.call(lambda db: one(db, "SELECT COUNT(*) AS count FROM conversation")), {"count": 700})

    async def test_summary_input_is_stable_if_memory_commit_fails_after_the_receipt(self):
        await self.append_messages({"role": "user", "content": "FACT=" + str(index)} for index in range(257))
        definition = self.high_input_definition()
        receipts, requested = {}, []

        async def summarize(messages, limit):
            key = encode(messages)
            requested.append(key)
            if key not in receipts:
                receipts[key] = "Confirmed prefix"
            return receipts[key]

        class InterruptedStore:
            async def call(inner, function, **options):
                if options.get("transaction"):
                    raise OSError("Interrupted before memory commit")
                return await self.store.call(function, **options)

        with self.assertRaises(OSError):
            await ContextStore(InterruptedStore()).project(self.run, self.instance, definition, "Review", [], summarize=summarize)
        self.assertEqual(await self.store.call(lambda db: rows(db, "SELECT * FROM memories")), [])
        await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=summarize)
        self.assertEqual(len(receipts), 1)
        self.assertEqual(len(requested), 2)
        self.assertEqual(requested[0], requested[1])

    async def test_small_projection_uses_one_indexed_bounded_history_read(self):
        await self.append_messages({"role": "user", "content": "FACT=" + str(index)} for index in range(12))
        queries, calls = [], []

        class ObservedStore:
            async def call(inner, function, **options):
                calls.append(function)
                def measured(db):
                    def trace(cursor, statement, bindings):
                        if "FROM conversation c" in statement:
                            queries.append((statement, bindings))
                        return True
                    db.set_exec_trace(trace)
                    try:
                        return function(db)
                    finally:
                        db.set_exec_trace(None)
                return await self.store.call(measured, **options)

        async def unexpected(messages, limit):
            raise AssertionError("A small projection needs no summary")

        view, _ = await ContextStore(ObservedStore()).project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected)
        self.assertEqual(len(view), 14)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(queries), 2)
        query, parameters = queries[0]
        self.assertIn("ORDER BY c.position LIMIT 257", query)
        plan = await self.store.call(lambda db: rows(db, "EXPLAIN QUERY PLAN " + query, parameters))
        self.assertTrue(any("conversation_instance" in step["detail"] for step in plan))
        self.assertFalse(any("TEMP B-TREE" in step["detail"] for step in plan))

    async def test_eighty_rounds_keep_facts_pairs_and_bounded_active_input(self):
        summary_cost, model_cost, summaries = 0, 0, 0

        async def summarize(messages, limit):
            nonlocal summary_cost, summaries
            summaries += 1
            facts = re.findall(r"KNOWN_FACT=(\d+)", encode(messages))
            self.assertTrue(facts)
            text = "Confirmed KNOWN_FACT=" + facts[0] + ". Keep source references, completed reads, unresolved work, and the delivery goal."
            summary_cost += estimated_tokens(messages) + estimated_tokens(text)
            return text

        for index in range(80):
            call = {"id": "call-" + str(index), "type": "function", "function": {"name": "read_source", "arguments": "{}"}}
            await self.contexts.append(self.run, self.instance, {"role": "assistant", "content": None, "tool_calls": [call]}, "model-" + str(index))
            text = ("KNOWN_FACT=37\n" if index == 0 else "") + "SOURCE=" + str(index) + "\n" + "bounded evidence " * 650
            await self.contexts.tool_result(self.run, self.instance, self.definition.context, call, {"text": text})
            view, plan = await self.contexts.project(self.run, self.instance, self.definition, "Review evidence; preserve original sources.", [], summarize=summarize)
            model_cost += plan["input_tokens"]
            self.assertLessEqual(plan["input_tokens"], self.definition.context.input_tokens)
            message_groups(view)
        self.assertEqual(summaries, 0, "Readable minimum views fit without a summary call")
        self.assertGreater(plan["selection"]["reference_groups"], 0)
        # A fixed ceiling makes a regression visible without embedding private
        # benchmark output or using model-network calls in a unit test.
        self.assertLess(model_cost + summary_cost, 2_700_000)
        original = await self.store.call(lambda db: one(db, "SELECT * FROM context_sources ORDER BY rowid LIMIT 1"))
        self.assertIn("KNOWN_FACT=37", original["body"])
        self.assertTrue(original["body"].endswith('"}'))

    async def test_tool_source_can_reference_the_original_action_without_a_body_copy(self):
        value = {"text": "evidence " * 1500}
        def save(db):
            db.execute("INSERT INTO actions(id,run_id,operation_key,name,input_hash,input_json,side_effects,state,result_json,error_json,created_at,updated_at) VALUES('call','r','original','read_source','hash','{}','none','completed',?,NULL,1,1)", (encode(value),))
        await self.store.call(save, transaction=True)
        call = {"id": "call", "function": {"name": "read_source"}}
        await self.contexts.tool_result(self.run, self.instance, self.definition.context, call, value, action_key="original")
        source = await self.store.call(lambda db: one(db, "SELECT * FROM context_sources"))
        self.assertIsNone(source["body"])
        self.assertEqual(source["action_id"], "call")
        original = await self.contexts.read(self.run, self.instance, source["id"], limit=16384)
        self.assertEqual(original["text"], encode(value))

    async def test_mcp_tool_projection_counts_mirrored_json_once_and_preserves_receipts(self):
        policy = ContextPolicy(tool_inline_tokens=512)
        for index, size in enumerate((120, 700)):
            identity = f"result-{index}"
            data = {"rows": [{"label": "sample " * size}], "returned_rows": 1, "truncated": size == 700}
            value = {"isError": False, "structured_content": data,
                     "content": [{"type": "text", "text": json.dumps(data, indent=2)}]}
            original = encode(value)
            await self.store.call(lambda db: db.execute(
                "INSERT INTO actions(id,run_id,operation_key,name,input_hash,input_json,side_effects,state,result_json,created_at,updated_at) "
                "VALUES(?,'r',?,'mcp_example','hash','{}','external','completed',?,1,1)", (identity, identity, original)), transaction=True)
            call = {"id": identity, "function": {"name": "mcp_example", "arguments": "{}"}}
            await self.contexts.append(self.run, self.instance, {"role": "assistant", "tool_calls": [call]}, "assistant-" + identity)
            message = await self.contexts.tool_result(self.run, self.instance, policy, call, value, action_key=identity)
            view = json.loads(message["content"])
            self.assertGreater(estimated_tokens(original), policy.tool_inline_tokens)
            self.assertLessEqual(estimated_tokens(message["content"]), policy.tool_inline_tokens)
            self.assertNotIn("content", view)
            if index == 0:
                self.assertEqual(view["structured_content"], data)
                self.assertNotIn("content_view", view)
            else:
                self.assertEqual(view["structured_content"], {"returned_rows": 1, "truncated": True})
                self.assertFalse(view["content_view"]["source_complete"])
                reference = view["content_view"]["source_ref"]["reference"]
                source = await self.contexts.read(self.run, self.instance, reference, limit=len(original))
                self.assertEqual(source["text"], original)
                self.assertEqual(source["sha256"], hashlib.sha256(original.encode()).hexdigest())
            saved = await self.store.call(lambda db: one(db, "SELECT result_json FROM actions WHERE id=?", (identity,)))
            self.assertEqual(saved["result_json"], original)

    async def test_older_structured_tool_body_can_be_referenced_without_a_summary(self):
        call = {"id": "old-call", "function": {"name": "mcp_example", "arguments": "{}"}}
        result = {"isError": False, "structured_content": {"rows": [{"name": "retained evidence " * 500}], "returned_rows": 1}}
        original = {"role": "tool", "tool_call_id": "old-call", "content": encode(result)}
        await self.append_messages([{"role": "assistant", "tool_calls": [call]}, original, {"role": "assistant", "content": "Observed one row."}])
        definition = self.definition.model_copy(update={"context": ContextPolicy(input_tokens=1024)})

        async def unexpected_summary(*args):
            self.fail("The existing history reference fits without summarizing")

        messages, projection = await self.contexts.project(self.run, self.instance, definition, "Review the evidence.", [], summarize=unexpected_summary)
        message_groups(messages)
        self.assertGreater(projection["selection"]["reference_groups"], 0)
        tool = json.loads(next(message["content"] for message in messages if message["role"] == "tool"))
        self.assertEqual(tool["structured_content"], {"returned_rows": 1})
        self.assertEqual(tool["content_view"]["source_ref"]["read_operation"], "read_history")
        history = await self.contexts.history(self.instance["id"])
        self.assertEqual(history["items"][1]["message"], original)

    async def test_summary_failure_leaves_previous_memory_and_sources_intact(self):
        await self.store.call(lambda db: db.execute("INSERT INTO memories VALUES('memory','i','r',0,'[]','Confirmed fact remains',1)"), transaction=True)
        for index in range(260):
            await self.contexts.append(self.run, self.instance, {"role": "user", "content": "context " * 900}, "large-" + str(index))

        async def fail(messages, limit):
            raise RuntimeFault("MODEL_TIMEOUT", "Summary timed out")

        with self.assertRaises(RuntimeFault) as caught:
            await self.contexts.project(self.run, self.instance, self.definition, "Review", [], summarize=fail)
        self.assertEqual(caught.exception.code, "CONTEXT_RECOVERY_REQUIRED")
        memory = await self.store.call(lambda db: one(db, "SELECT * FROM memories WHERE id='memory'"))
        self.assertEqual(memory["body"], "Confirmed fact remains")
        self.assertEqual(len(await self.store.call(lambda db: rows(db, "SELECT * FROM conversation"))), 260)

    async def persist_model_projection(self, projection, *, identity="projection-action", observations=()):
        message = {"role": "assistant", "content": "Continue reading"}
        for update in projection.get("observation_views", ()):
            if update["action_id"] is None:
                update["action_id"] = identity
        projection["runtime_facts"] = {"model_observations": list(observations)}
        def save(db):
            db.execute("INSERT INTO actions(id,run_id,operation_key,name,input_hash,input_json,side_effects,state,result_json,created_at,updated_at) VALUES(?,'r',?,'model.complete','hash',?,'none','completed',?,1,1)",
                (identity, identity, encode({"projection": projection}), encode({"message": message})))
            db.execute("INSERT INTO conversation(id,instance_id,run_id,role,action_id,created_at) VALUES(?,'i','r','assistant',?,1)", (identity + ":history", identity))
        await self.store.call(save, transaction=True)
        return message

    async def test_reclaimed_views_stay_frozen_after_restart_and_budget_relaxation(self):
        definition = self.definition.model_copy(update={"context": ContextPolicy(input_tokens=6000, pressure=0.5)})
        await self.append_messages({"role": "user", "content": "Original evidence " * 100} for _ in range(16))
        async def unexpected(*args):
            raise AssertionError("Reference views should fit without a summary")
        before, plan = await self.contexts.project(self.run, self.instance, definition, "Review", [], summarize=unexpected)
        self.assertIn("reference", plan["history_views"].values())
        response = await self.persist_model_projection(plan)
        relaxed = definition.model_copy(update={"context": ContextPolicy(input_tokens=24000)})
        after, _ = await ContextStore(self.store).project(self.run, self.instance, relaxed, "Review", [], summarize=unexpected)
        self.assertEqual(after, [*before, response])
        self.assertIn("Original evidence", (await self.contexts.history("i"))["items"][0]["message"]["content"])

    async def test_changing_runtime_facts_append_at_their_original_group_boundary(self):
        async def unexpected(*args):
            raise AssertionError("No summary should be needed")
        old = [{"role": "user", "content": "Current factual state: active"}]
        new = [{"role": "user", "content": "Current factual state: completed"}]
        first, plan = await self.contexts.project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected, observations=old)
        response = await self.persist_model_projection(plan, observations=old)
        second, plan = await ContextStore(self.store).project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected, observations=new)
        self.assertEqual(second, [*first, response, *new])
        response2 = await self.persist_model_projection(plan, identity="projection-action-2", observations=new)
        third, _ = await ContextStore(self.store).project(self.run, self.instance, self.definition, "Review", [], summarize=unexpected, observations=new)
        self.assertEqual(third, [*second, response2])
        history = (await self.contexts.history("i"))["items"]
        self.assertTrue(all(entry["message"]["role"] == "assistant" for entry in history))

    async def auto_memory_history(self, *, unresolved=False):
        body = "m" * 24000
        await self.store.call(lambda db: db.execute("INSERT INTO memories VALUES('prior','i','r',0,'[]',?,1)",(body,)),transaction=True)
        messages = []
        for index in range(7):
            call = {"id":"memory-call-"+str(index),"type":"function","function":{"name":"apply_patch","arguments":encode({"path":"program.py","content":"x"*18000})}}
            result = {"text":"Original evidence "*600}
            if unresolved and index == 0:
                result.update(isError=True,error={"code":"OUTCOME_UNCERTAIN"})
            messages.extend([{"role":"assistant","tool_calls":[call]},
                             {"role":"tool","tool_call_id":call["id"],"content":encode(result)}])
        await self.append_messages(messages)
        return body,messages,self.definition.model_copy(update={"context":ContextPolicy(input_tokens=48000)})

    async def assert_summary_ceiling_does_not_reserve_a_full_body(self,budget):
        body="m"*(int(budget*.48)*3)
        await self.store.call(lambda db:db.execute("INSERT INTO memories VALUES('prior','i','r',0,'[]',?,1)",(body,)),transaction=True)
        history=[]
        for index in range(6):
            call={"id":"small-"+str(index),"function":{"name":"read_source","arguments":encode({"query":"x"*(int(budget*.075)*3)})}}
            history.extend([{"role":"assistant","tool_calls":[call]}, {"role":"tool","tool_call_id":call["id"],"content":encode({"text":"e"*(int(budget*.2)*3)})}])
        await self.append_messages(history)
        definition=self.definition.model_copy(update={"context":ContextPolicy(input_tokens=budget)})
        summaries=[]
        async def summarize(messages,limit):
            self.assertLessEqual(estimated_tokens(messages),budget)
            self.assertIn("Keep at most 4096 tokens.",messages[-1]["content"])
            summaries.append(messages)
            return "Short confirmed working memory."
        view,plan=await self.contexts.project(self.run,self.instance,definition,"Continue.",[],summarize=summarize)
        self.assertTrue(summaries)
        self.assertLessEqual(plan["input_tokens"],budget)
        self.assertGreater(plan["selection"]["summarized_groups"],0)
        self.assertEqual(definition.context.memory_tokens,4096)
        self.assertEqual((await self.store.call(lambda db:one(db,"SELECT body FROM memories WHERE id='prior'")))["body"],body)
        self.assertEqual([row["message"] for row in (await self.contexts.history("i"))["items"]],history)
        message_groups(view)

    async def test_default_4096_body_ceiling_fits_a_2600_input_budget(self):
        await self.assert_summary_ceiling_does_not_reserve_a_full_body(2600)

    async def test_default_4096_body_ceiling_fits_a_4096_input_budget(self):
        await self.assert_summary_ceiling_does_not_reserve_a_full_body(4096)

    async def test_generated_summary_must_obey_the_body_cap_and_preserve_prior_evidence(self):
        await self.store.call(lambda db:db.execute("INSERT INTO memories VALUES('prior','i','r',0,'[]','Prior confirmed evidence',1)"),transaction=True)
        original=[{"role":"user","content":"Confirmed fact "+str(index)} for index in range(260)]
        await self.append_messages(original)
        for cap in (4096,16):
            with self.subTest(cap=cap):
                definition=self.definition.model_copy(update={"context":ContextPolicy(input_tokens=32768,memory_tokens=cap)})
                async def oversized(*args):return "x"*(cap*3+1)
                with self.assertRaises(RuntimeFault) as failed:
                    await self.contexts._project(self.run,self.instance,definition,"Review.",[],summarize=oversized)
                self.assertEqual(failed.exception.code,"CONTEXT_SUMMARY_FAILED")
                self.assertEqual(await self.store.call(lambda db:rows(db,"SELECT id,body FROM memories")),[{"id":"prior","body":"Prior confirmed evidence"}])
        self.assertEqual(await self.store.call(lambda db:one(db,"SELECT COUNT(*) AS total FROM conversation")),{"total":260})
        self.assertEqual([row["message"] for row in (await self.contexts.history("i",limit=100))["items"]],original[:100])

    async def test_auto_memory_replacement_requires_a_real_summary_prefix_at_original_limit(self):
        body,original,definition = await self.auto_memory_history()
        summaries = []
        async def summarize(messages, limit):
            self.assertLessEqual(estimated_tokens(messages),48000)
            summaries.append(messages)
            return "Confirmed earlier work; original file actions and evidence remain readable."
        view,plan = await self.contexts.project(self.run,self.instance,definition,"Continue the existing work.",[],summarize=summarize)
        self.assertTrue(summaries)
        self.assertLessEqual(plan["input_tokens"],48000)
        self.assertGreater(plan["selection"]["summarized_groups"],0)
        self.assertNotEqual(plan["memory_ref"],"prior")
        self.assertEqual((await self.store.call(lambda db:one(db,"SELECT body FROM memories WHERE id='prior'")))["body"],body)
        self.assertEqual([row["message"] for row in (await self.contexts.history("i"))["items"]],original)
        message_groups(view)

    async def test_non_summary_assembly_overshoot_reselects_cached_smaller_views(self):
        from oea.context.selection import select_views
        original = []
        for index in range(5):
            call = {"id":"cost-"+str(index),"function":{"name":"read_source","arguments":"{}"}}
            original.extend([{"role":"assistant","tool_calls":[call]},
                             {"role":"tool","tool_call_id":call["id"],"content":encode({"text":"CANDIDATE_DATA"+"x"*30000})}])
        await self.append_messages(original)
        definition = self.definition.model_copy(update={"context":ContextPolicy(input_tokens=48000)})
        real_estimate = estimated_tokens
        def underestimated_candidate(value):
            measured = real_estimate(value)
            if isinstance(value,list) and any(message.get("role") == "tool" and "CANDIDATE_DATA" in message.get("content","") for message in value):
                return measured - 8000
            return measured
        async def no_summary(*args):
            self.fail("Smaller readable references fit the same input limit")
        with patch("oea.context.store.estimated_tokens",side_effect=underestimated_candidate),patch("oea.context.store.select_views",wraps=select_views) as selected:
            view,plan = await self.contexts.project(self.run,self.instance,definition,"Review.",[],summarize=no_summary,output_tokens=0)
        self.assertLessEqual(plan["input_tokens"],48000)
        self.assertGreater(plan["selection"]["reference_groups"],0)
        self.assertEqual(plan["selection"]["summarized_groups"],0)
        self.assertLessEqual(selected.call_count,3)
        self.assertEqual(plan["selection"]["target_tokens"],selected.call_args.args[1] + real_estimate([view[0],next(message for message in view if message.get("content") == json.loads(self.run["input_json"]))]) + real_estimate([]))
        self.assertEqual([row["message"] for row in (await self.contexts.history("i"))["items"]],original)
        message_groups(view)

    async def test_empty_observation_marker_uses_its_actual_fixed_cost(self):
        from oea.context.selection import select_views
        async def no_summary(*args):
            self.fail("References fit without a checkpoint")
        old = [{"role":"user","content":"Old factual state"}]
        _,prior = await self.contexts.project(self.run,self.instance,self.definition,"Review.",[],summarize=no_summary,observations=old)
        await self.persist_model_projection(prior,observations=old)
        await self.append_messages({"role":"user","content":"Evidence "*400} for _ in range(5))
        definition = self.definition.model_copy(update={"context":ContextPolicy(input_tokens=4096,pressure=.8)})
        with patch("oea.context.store.select_views",wraps=select_views) as selected:
            view,plan = await self.contexts.project(self.run,self.instance,definition,"Review.",[],summarize=no_summary,observations=(),output_tokens=0)
        marker = next(message for message in view if message.get("content","").startswith("Runtime observation update:"))
        fixed = [view[0],{"role":"user","content":json.loads(self.run["input_json"])},*old,marker]
        self.assertEqual(selected.call_args_list[0].args[1],int(4096*.8)-estimated_tokens(fixed)-estimated_tokens([]))
        self.assertLessEqual(plan["input_tokens"],4096)

    async def test_minimum_protected_history_over_limit_keeps_original_memory(self):
        body,_,definition = await self.auto_memory_history(unresolved=True)
        async def no_summary(*args):
            self.fail("An unresolved prefix cannot be archived")
        with self.assertRaises(RuntimeFault) as caught:
            await self.contexts.project(self.run,self.instance,definition,"Continue.",[],summarize=no_summary)
        self.assertEqual(caught.exception.code,"MODEL_CONTEXT_BUDGET")
        self.assertEqual((await self.store.call(lambda db:one(db,"SELECT body FROM memories WHERE id='prior'")))["body"],body)

    async def test_required_auto_memory_summary_failure_retains_its_real_cause(self):
        body,_,definition = await self.auto_memory_history()
        async def failed(*args):
            raise RuntimeFault("MODEL_TIMEOUT","Summary has no response")
        view,plan = await self.contexts.project(self.run,self.instance,definition,"Continue.",[],summarize=failed)
        self.assertEqual(plan["selection"]["fallback"],"persistent_activity")
        self.assertEqual(plan["selection"]["cause"]["code"],"CONTEXT_SUMMARY_FAILED")
        self.assertEqual(plan["selection"]["cause"]["details"]["cause"]["code"],"MODEL_TIMEOUT")
        self.assertEqual((await self.store.call(lambda db:one(db,"SELECT body FROM memories WHERE id='prior'")))["body"],body)
        self.assertLessEqual(estimated_tokens(view),48000)

    def test_signed_provider_continuation_is_never_claimed_as_a_smaller_reference(self):
        from oea.context.views import reference_message
        message = {"role": "assistant", "content": "Evidence " * 1000, "provider_content": [
            {"type": "thinking", "thinking": "Retained", "signature": "signed"},
            {"type": "text", "text": "Evidence " * 1000}]}
        self.assertEqual(reference_message(message, {"id": "signed", "position": 1}), message)

    async def test_current_tool_revocation_blocks_reading_its_old_source(self):
        reference = await self.contexts.source(self.run, self.instance, "private evidence", "tool:read_source")

        async def revoked(run_id, name):
            raise RuntimeFault("PERMISSION_DENIED", "Tool access was revoked")

        with self.assertRaises(RuntimeFault):
            await self.contexts.read(self.run, self.instance, reference, authorize=revoked)
        other = {**self.instance, "id": "j"}
        with self.assertRaises(RuntimeFault):
            await self.contexts.read(self.run, other, reference)

    async def test_latest_memory_uses_insert_order_without_scanning_old_memories(self):
        async def summarize(messages, limit):
            raise AssertionError("A fixed active projection needs no summary")
        async def measured_projection():
            counts = []
            store = self.store
            class ObservedStore:
                async def call(self, function, **options):
                    def measured(db):
                        steps = 0
                        def progress():
                            nonlocal steps
                            steps += 1
                            return False
                        db.set_progress_handler(progress, 1)
                        try:
                            return function(db)
                        finally:
                            db.set_progress_handler(None)
                            counts.append(steps)
                    return await store.call(measured, **options)
            contexts = ContextStore(ObservedStore())
            messages, projection = await contexts.project(self.run, self.instance, self.definition, "Review", [], summarize=summarize)
            return messages, projection, sum(counts)
        def seed_memories(db, start, end):
            for index in range(start, end):
                db.execute("INSERT INTO memories VALUES(?,'i','r',0,'[]',?,?)", ("memory-" + str(index), "Confirmed fact " + str(index), 10000 - index))
                db.execute("INSERT INTO memories VALUES(?,'j','other',0,'[]','Other instance private fact',?)", ("other-memory-" + str(index), index))
        await self.store.call(lambda db: seed_memories(db, 0, 16), transaction=True)
        _, first, first_steps = await measured_projection()
        self.assertEqual(first["memory_ref"], "memory-15")
        await self.store.call(lambda db: seed_memories(db, 16, 1000), transaction=True)
        messages, last, last_steps = await measured_projection()
        self.assertEqual(last["memory_ref"], "memory-999")
        self.assertIn("Confirmed fact 999", encode(messages))
        self.assertNotIn("Other instance private fact", encode(messages))
        self.assertLessEqual(last_steps, first_steps + 20)

    async def test_pressure_threshold_does_not_reject_a_valid_initial_fixed_input(self):
        from oea.contracts.configuration import ContextPolicy
        definition = self.definition.model_copy(update={"context": ContextPolicy(input_tokens=4096, pressure=0.5, memory_tokens=512)})
        await self.contexts.input(self.run, self.instance)
        async def summarize(messages, output_tokens):
            raise AssertionError("There is no older history to summarize")
        messages, projection = await self.contexts.project(self.run, self.instance, definition, "Bounded guidance. " * 400, [], summarize=summarize)
        self.assertGreater(projection["input_tokens"], 2048)
        self.assertLessEqual(projection["input_tokens"], 4096)
        self.assertEqual(len(messages), 2)
        self.assertIsNone(projection["memory_ref"])
