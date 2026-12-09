"""Independent context boundary regressions using synthetic runtime history."""

import unittest
import copy

import test_context as fixtures
from oea.contracts.configuration import ContextPolicy, Model
from oea.contracts.measurement import estimate_input
from oea.context.store import message_groups
from oea.models.protocols.anthropic import request_body


class ContextContractAuditTests(unittest.IsolatedAsyncioTestCase):
    def test_cache_markers_do_not_change_signed_provider_history(self):
        messages = [{"role": "system", "content": "Fixed rules"},
                    {"role": "user", "content": "Task"},
                    {"role": "assistant", "content": "Evidence", "provider_content": [
                        {"type": "thinking", "thinking": "Reason", "signature": "opaque"},
                        {"type": "text", "text": "Evidence"}]},
                    {"role": "user", "content": "Continue"}]
        original = copy.deepcopy(messages)
        model = Model(protocol="anthropic", base_url="https://model.invalid", model="source")
        first = request_body(model, messages, [], 1024)
        second = request_body(model, messages, [], 1024)
        self.assertEqual(messages, original)
        self.assertEqual(first, second)
        blocks = [*first["system"], *(block for turn in first["messages"] for block in turn["content"])]
        self.assertGreater(sum("cache_control" in block for block in blocks), 0)
        self.assertLessEqual(sum("cache_control" in block for block in blocks), 4)
        self.assertFalse(any("cache_control" in block for block in blocks if block["type"] == "thinking"))

    async def asyncSetUp(self):
        self.fixture = fixtures.ContextTests()
        await self.fixture.asyncSetUp()

    async def asyncTearDown(self):
        await self.fixture.asyncTearDown()

    async def test_unknown_window_with_explicit_pressure_keeps_paging_operational(self):
        case = self.fixture
        definition = case.definition.model_copy(update={"context": ContextPolicy(pressure=0.75)})
        await case.append_messages({"role": "user", "content": "fact " + str(index)} for index in range(258))
        async def summarize(messages, output):
            return "Previous evidence remains readable."
        async def prepare_tools(estimate, target):
            pass
        view, projection = await case.contexts.project(case.run, case.instance, definition, "Rules", [],
            summarize=summarize, prepare_tools=prepare_tools)
        self.assertTrue(view)
        self.assertIsNone(projection["budget_tokens"])

    async def test_input_facts_leave_space_for_a_feasible_reference_tail(self):
        case = self.fixture
        definition = case.definition.model_copy(update={"context": ContextPolicy(input_tokens=2600)})
        await case.append_messages({"role": "user", "content": str(index) + "x" * 1800} for index in range(6))
        facts = {"role": "user", "content": "scope " * 600}
        async def no_summary(*args):
            self.fail("Full input facts and all minimum reference views fit")
        view, projection = await case.contexts.project(case.run, case.instance, definition, "Rules", [],
            summarize=no_summary, input_observations=[facts])
        self.assertIn(facts, view)
        self.assertLessEqual(estimate_input(view, [])["input_tokens"], 2600)
        self.assertGreater(projection["selection"]["reference_groups"], 0)

    async def test_explicit_pressure_threshold_still_triggers_reduction(self):
        case = self.fixture
        definition = case.definition.model_copy(update={"context": ContextPolicy(input_tokens=4096, pressure=0.25)})
        await case.append_messages({"role": "user", "content": "Evidence " * 100} for _ in range(6))
        async def no_summary(*args):
            self.fail("Reference views fit below the configured threshold")
        view, projection = await case.contexts.project(case.run, case.instance, definition, "Rules", [], summarize=no_summary)
        self.assertIsNotNone(projection["selection"], "The explicit auto-compaction threshold must be honored")
        self.assertGreater(projection["selection"]["reference_groups"], 0)

    async def test_independent_summary_model_receives_portable_history(self):
        case = self.fixture
        definition = case.definition.model_copy(update={
            "model": Model(protocol="anthropic", base_url="https://model.invalid", model="source"),
            "summary_model": Model(base_url="https://summary.invalid", model="summary"),
            "context": ContextPolicy(input_tokens=32768)})
        await case.append_messages({"role": "assistant", "content": "Evidence " + str(index),
            "provider_content": [{"type": "thinking", "thinking": "reason", "signature": "signed"},
                                 {"type": "text", "text": "Evidence " + str(index)}]} for index in range(258))
        summarized = []
        async def summarize(messages, output):
            summarized.append(messages)
            self.assertFalse(any("provider_content" in message for message in messages),
                             "An OpenAI summary request cannot replay Anthropic-only blocks")
            return "Previous evidence remains readable."
        await case.contexts.project(case.run, case.instance, definition, "Rules", [], summarize=summarize)
        self.assertTrue(summarized)

    async def test_observation_after_page_boundary_preserves_tool_pairing(self):
        case = self.fixture
        calls = [{"id": "call-" + str(index), "type": "function",
                  "function": {"name": "read_context", "arguments": "{}"}} for index in range(3)]
        await case.append_messages([
            *({"role": "user", "content": "old " + str(index)} for index in range(255)),
            {"role": "assistant", "content": "", "tool_calls": calls},
            *({"role": "tool", "tool_call_id": call["id"], "content": "{}"} for call in calls)])
        observation = {"role": "user", "content": "Current roster snapshot"}
        async def summarize(messages, output):
            return "Previous evidence remains readable."
        view, _ = await case.contexts.project(case.run, case.instance, case.definition, "Rules", [],
            summarize=summarize, observations=[observation])
        self.assertIn(observation, view)
        message_groups(view)

    async def test_independent_summary_model_drops_tool_continuation_extensions(self):
        case = self.fixture
        definition = case.definition.model_copy(update={
            "model": Model(base_url="https://source.invalid", model="source"),
            "summary_model": Model(base_url="https://summary.invalid", model="summary")})
        messages = []
        for index in range(130):
            call = {"id": "call-" + str(index), "type": "function",
                    "function": {"name": "read_context", "arguments": "{}"},
                    "extra_content": {"provider": {"signature": "opaque"}}}
            messages.extend([{"role": "assistant", "content": "", "tool_calls": [call]},
                             {"role": "tool", "tool_call_id": call["id"], "content": "{}"}])
        await case.append_messages(messages)
        async def summarize(messages, output):
            self.assertFalse(any("extra_content" in call for message in messages for call in message.get("tool_calls", ())),
                             "Source-only tool signatures must not reach a different summary model")
            return "Previous tool evidence remains readable."
        await case.contexts.project(case.run, case.instance, definition, "Rules", [], summarize=summarize)
