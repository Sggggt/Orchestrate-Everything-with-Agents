"""Apply the existing transport recovery contract to the declarative ReAct graph."""

import test_context_recovery as recovery
from oea import AgentArchitecture, ArchitectureBinding
from oea.orchestration.architecture_templates import react


class DeclarativeRecoveryTests(recovery.RecoveryTests):
    async def configure(self, calls=128):
        await super().configure(calls)
        await self.host.architectures.create(AgentArchitecture(id="recovery", project_id="p", name="Recovery"), react().model_dump(mode="json"))
        await self.host.architectures.publish("recovery", "p", 1)
        saved = await self.host.agents.get("worker")
        await self.host.architectures.bind("worker", "p", ArchitectureBinding(architecture_id="recovery", version=1), saved["revision"])

    async def test_recovery_preserves_node_guidance_and_disabled_tools(self):
        saved = await self.host.architectures.get("recovery", "p")
        graph = saved["draft"]
        node = next(node for node in graph["nodes"] if node["id"] == "model")
        node["config"] = {"instruction": "Keep this node's guidance", "tools": False}
        node["policy"] = {"tools": {"allowed": []}}
        await self.host.architectures.save("recovery", "p", saved["revision"], graph)
        published = await self.host.architectures.publish("recovery", "p", saved["revision"] + 1)
        agent = await self.host.agents.get("worker")
        await self.host.architectures.bind("worker", "p", ArchitectureBinding(architecture_id="recovery", version=published["version"]), agent["revision"])
        await super().test_confirmed_rejection_reduces_input_and_keeps_action_and_budget()
        for request in self.requests:
            self.assertEqual(sum(message.get("content") == "Keep this node's guidance" for message in request["messages"]), 1)
            self.assertFalse(request.get("tools"))
