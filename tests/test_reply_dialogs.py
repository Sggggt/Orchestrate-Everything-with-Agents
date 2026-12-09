"""Questions use real inbox delivery, reply provenance and persistent boundaries."""

import asyncio
import json
import unittest
from collections import Counter

from oea import Completion, Tools
from oea.contracts.configuration import AgentCreation
from oea.storage.persistence import rows
import test_input_requests as inputs_support
import test_workflow_scope as workflow_support


def facts(messages, prefix):
    return json.loads(next(line[len(prefix):] for item in reversed(messages) if item["role"] == "user"
        for line in str(item["content"]).splitlines() if line.startswith(prefix)))


class ReplyDialogTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = inputs_support.InputRequestTests.asyncSetUp
    asyncTearDown = inputs_support.InputRequestTests.asyncTearDown
    start = inputs_support.InputRequestTests.start

    async def test_a_reply_question_can_wake_its_waiting_recipient(self):
        partner = await self.host.instances.create(self.session["id"], "partner")
        class Model:
            def __init__(self):
                self.calls = Counter()
                self.release = asyncio.Event()

            async def complete(inner, model, messages, **options):
                inner.calls[model.model] += 1
                count = inner.calls[model.model]
                if model.model == "requester":
                    if count == 1:
                        return Completion(tool_calls=(inputs_support.call("wait_for_input", {"mode": "agent", "prompt": "Review the result", "recipient_instance_id": partner["id"]}),), finish_reason="tool_calls")
                    if count == 2:
                        reply = next(str(item["content"]) for item in messages if item["role"] == "user" and str(item["content"]).startswith("Agent reply (evidence"))
                        source, _ = json.JSONDecoder().raw_decode(reply.split(" from ", 1)[1])
                        return Completion(tool_calls=(inputs_support.call("send_message", {"board_id": source["reply_board_id"], "mentions": [source["instance_id"]], "content": "Use the original source", "notify_only": True, "idempotency_key": "clarification"}),), finish_reason="tool_calls")
                    return Completion(text="Clarification returned")
                if count == 1:
                    requester = facts(messages, "Coordination identity: ")["requester"]
                    return Completion(tool_calls=(inputs_support.call("wait_for_input", {"mode": "agent", "prompt": "Which source should I use?", "recipient_instance_id": requester["instance_id"]}),), finish_reason="tool_calls")
                return Completion(text="Clarification received")
        self.model = self.host.model_api = Model()
        run = await self.start(human=True)
        await self.host.runs.result(run.id, timeout=10)
        children = await self.host.store.call(lambda db: rows(db, "SELECT id FROM runs WHERE instance_id=?", (partner["id"],)))
        self.assertEqual(len(children), 1)
        await self.host.runs.result(children[0]["id"], timeout=10)
        requests = await self.host.store.call(lambda db: rows(db, "SELECT state,applied_at FROM input_requests"))
        self.assertEqual(len(requests), 2)
        self.assertTrue(all(row["state"] == "answered" and row["applied_at"] for row in requests))


class AuxiliaryReplyTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = workflow_support.WorkflowScopeTests.asyncSetUp
    asyncTearDown = workflow_support.WorkflowScopeTests.asyncTearDown
    run_graph = workflow_support.WorkflowScopeTests.run_graph
    graph = workflow_support.WorkflowScopeTests.graph

    async def test_idle_auxiliary_accepts_reply_work_with_the_original_factory_grant(self):
        host = self.host
        definition = host.definitions["worker"]
        await host.agents.save(definition.model_copy(update={"plugins": ("agent-factory",), "tools": Tools(loading="eager"),
            "creation": AgentCreation(enabled=True, model_refs=(definition.model_ref,))}), expected_revision=1)
        class Model:
            def __init__(self): self.calls = Counter()
            async def complete(inner, model, messages, **options):
                position = facts(messages, "Host-verified workflow position: ")
                identity = position["instance_id"]
                inner.calls[identity] += 1
                count = inner.calls[identity]
                if position.get("parent_instance_id"):
                    if count == 1:
                        requester = position["requester"]
                        return Completion(tool_calls=(inputs_support.call("send_message", {"board_id": requester["reply_board_id"], "mentions": [requester["instance_id"]], "content": "Recommendation ready", "notify_only": True, "idempotency_key": "answer"}),), finish_reason="tool_calls")
                    return Completion(text="Auxiliary response complete")
                if count == 1:
                    return Completion(tool_calls=(inputs_support.call("create_instance", {"name": "assistant"}),), finish_reason="tool_calls")
                if count == 2:
                    target = next(json.loads(item["content"])["id"] for item in messages if item["role"] == "tool")
                    return Completion(tool_calls=(inputs_support.call("wait_for_input", {"mode": "agent", "prompt": "Give a recommendation", "recipient_instance_id": target}),), finish_reason="tool_calls")
                return Completion(text="Main response complete")
        host.model_api = Model()
        run = await self.run_graph(self.graph())
        self.assertEqual(await host.workflows.result(run["id"], project_id="p", timeout=15), {"answer": "Main response complete"})
        work = await host.store.call(lambda db: rows(db, "SELECT r.budget_id,r.state FROM runs r JOIN instances i ON i.id=r.instance_id WHERE i.parent_instance_id IS NOT NULL"))
        self.assertEqual(len(work), 1)
        self.assertEqual(work[0]["budget_id"], run["budget_id"])
        self.assertEqual(work[0]["state"], "completed")
