"""Optional output limits keep provider requests and accounting facts distinct."""

import json
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

import httpx

from model_support import register_model
from oea import AgentDefinition, Budget, Execution, Model, RunSpec
from oea.contracts.configuration import ModelPricing
from oea.contracts.errors import RuntimeFault
from oea.models.api import ModelAPI
from oea.models.request import prepare_request
from oea.runtime.host import Host
from oea.storage.persistence import one
from test_model_api import Stream, Transport, frame


class OutputLimitsAuditTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-output-audit-")
        self.requests = []
        self.interrupt = False
        self.usage = {"prompt_tokens": 30, "completion_tokens": 2}
        def handle(request):
            self.requests.append(json.loads(request.content))
            if self.interrupt:
                return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream([
                    frame({"choices": [{"delta": {"content": "Partial"}}]})]))
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream([
                frame({"choices": [{"delta": {"content": "Done"}, "finish_reason": "stop"}], "usage": self.usage})]))
        self.transport = Transport(handle)
        self.host = await Host(Path(self.temporary.name) / "state", model_api=ModelAPI(self.transport, secret=lambda _: None)).__aenter__()
        await self.host.projects.create("Example", project_id="p")

    async def asyncTearDown(self):
        await self.host.aclose()
        await self.transport.client.aclose()
        self.temporary.cleanup()

    async def configure(self, *, budget=None, window=None, pricing=None):
        model = Model(base_url="https://model.invalid", model="fixture", max_output_tokens=None,
                      context_window_tokens=window, pricing=pricing)
        await self.host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p",
            model_ref=await register_model(self.host, model), execution=Execution(budget=budget or Budget(max_output_tokens=None))))
        session = await self.host.sessions.create("p")
        self.instance = await self.host.instances.create(session["id"], "worker")

    async def run_once(self):
        spec = RunSpec(instance_id=self.instance["id"], input="Complete the work", idempotency_key="original")
        run = await self.host.runs.submit(spec)
        async for event in self.host.events(run.id):
            pass
        return run, spec

    def test_openai_none_omits_cap_and_anthropic_requires_one(self):
        model = Model(base_url="https://model.invalid", model="fixture", max_output_tokens=None)
        body = json.loads(prepare_request(model, [{"role": "user", "content": "Work"}]).content)
        self.assertNotIn("max_completion_tokens", body)
        self.assertNotIn("max_tokens", body)
        native = Model(protocol="anthropic", max_output_tokens=128).model_copy(update={"max_output_tokens": None})
        with self.assertRaises(RuntimeFault) as rejected:
            prepare_request(native, [{"role": "user", "content": "Work"}])
        self.assertEqual(rejected.exception.code, "MODEL_OUTPUT_LIMIT_REQUIRED")
        capped = json.loads(prepare_request(native, [{"role": "user", "content": "Work"}], output_tokens=72).content)
        self.assertEqual(capped["max_tokens"], 72)

    async def test_unknown_output_stays_unknown_and_idempotency_does_not_recount(self):
        self.usage = {"prompt_tokens": 30}
        await self.configure()
        run, spec = await self.run_once()
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn("max_completion_tokens", self.requests[0])
        budget = await self.host.budgets.get(run.budget_id)
        self.assertIsNone(budget["usage"]["output_tokens"])
        self.assertIsNone(budget["needs_review"]["output_tokens"])
        self.assertIsNone(budget["provider_reported"]["output_tokens"])
        self.assertEqual(budget["usage"]["model_calls"], 1)
        self.assertEqual(budget["provider_reported"]["input_tokens"], 30)
        reused = await self.host.runs.submit(spec)
        self.assertEqual(reused.id, run.id)
        self.assertEqual(len(self.requests), 1)
        action = await self.host.store.call(lambda db: one(db, "SELECT input_json FROM actions WHERE run_id=? AND name='model.complete'", (run.id,)))
        projection = json.loads(action["input_json"])["projection"]
        self.assertIsNone(projection["output_reserved_tokens"])
        for entry in budget["breakdown"]:
            if entry.get("unknown_output_calls"):
                self.assertIsNone(entry["output_tokens"], "Breakdown must not expose the unknown reservation placeholder as zero")
        self.assertNotIn("Infinity", json.dumps(budget, allow_nan=False))

    async def test_interrupted_unknown_output_keeps_one_unsettled_attempt(self):
        self.interrupt = True
        await self.configure(budget=Budget(max_output_tokens=None, max_model_calls=1))
        run, _ = await self.run_once()
        budget = await self.host.budgets.get(run.budget_id)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(budget["usage"]["model_calls"], 1)
        self.assertIsNone(budget["usage"]["output_tokens"])
        self.assertIsNone(budget["needs_review"]["output_tokens"])
        self.assertEqual(budget["needs_review"]["unknown_output_calls"], 1)
        self.assertEqual(budget["attempts"]["total"], 1)

    async def test_user_output_budget_becomes_real_request_cap_and_window_reserve(self):
        await self.configure(budget=Budget(max_output_tokens=100), window=20000)
        run, _ = await self.run_once()
        self.assertEqual((await self.host.runs.result(run.id, timeout=10)).text, "Done")
        cap = self.requests[0]["max_completion_tokens"]
        self.assertGreater(cap, 0)
        self.assertLessEqual(cap, 100)
        action = await self.host.store.call(lambda db: one(db, "SELECT input_json FROM actions WHERE run_id=? AND name='model.complete'", (run.id,)))
        projection = json.loads(action["input_json"])["projection"]
        self.assertEqual(projection["output_reserved_tokens"], cap)
        self.assertLessEqual(projection["budget_tokens"], 19000 - cap)
        budget = await self.host.budgets.get(run.budget_id)
        self.assertEqual(budget["usage"]["output_tokens"], 2)
        self.assertEqual(budget["usage"]["model_calls"], 1)

    async def test_provider_output_replaces_unknown_reservation_after_settlement(self):
        await self.configure()
        run, _ = await self.run_once()
        budget = await self.host.budgets.get(run.budget_id)
        self.assertNotIn("max_completion_tokens", self.requests[0])
        self.assertEqual(budget["usage"]["output_tokens"], 2)
        self.assertEqual(budget["usage"]["unknown_output_calls"], 0)
        self.assertEqual(budget["provider_reported"]["output_tokens"], 2)

    async def test_finite_user_cap_can_fund_a_hard_cost_ceiling(self):
        pricing = ModelPricing(currency="USD", revision="audit", input_per_million=Decimal("1"),
                               output_per_million=Decimal("2"), cache_read_per_million=Decimal("1"))
        await self.configure(budget=Budget(max_output_tokens=100, max_cost=Decimal("0.1")), pricing=pricing)
        run, _ = await self.run_once()
        self.assertEqual((await self.host.runs.result(run.id, timeout=10)).text, "Done")
        self.assertGreater(self.requests[0]["max_completion_tokens"], 0)
        self.assertLessEqual(self.requests[0]["max_completion_tokens"], 100)
        budget = await self.host.budgets.get(run.budget_id)
        self.assertLessEqual(budget["cost"]["currencies"]["USD"]["accounted_micros"], 100000)

    async def test_hard_cost_ceiling_rejects_unknown_output_before_dispatch(self):
        pricing = ModelPricing(currency="USD", revision="audit", input_per_million=Decimal("1"), output_per_million=Decimal("2"),
                               cache_read_per_million=Decimal("1"))
        await self.configure(budget=Budget(max_output_tokens=None, max_cost=Decimal("1")), pricing=pricing)
        run, _ = await self.run_once()
        with self.assertRaises(RuntimeFault) as rejected:
            await self.host.runs.result(run.id, timeout=10)
        self.assertEqual(rejected.exception.code, "MODEL_OUTPUT_LIMIT_REQUIRED")
        self.assertEqual(self.requests, [])
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM usage WHERE run_id=?", (run.id,))["n"]), 0)
