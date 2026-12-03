# Workflows

A workflow is a versioned project-owned graph compiled and executed by LangGraph. The browser canvas edits declarative definitions; registered Python graphs expose their actual topology and are maintained in code.

```python
from oea import WorkflowBuilder

graph = (WorkflowBuilder()
    .node("start", "start")
    .node("format", "template", value={"text": "Hello, {{inputs.name}}."})
    .node("end", "end", outputs={"text": "{{nodes.format.text}}"})
    .connect("start", "format").connect("format", "end").build())
```

Use `workflows.create`, `workflows.validate`, `workflows.run`, and `workflows.result` through the shared registry or host service. Execution operations require the owning `project_id`. A draft may be incomplete; running requires a complete typed graph, valid inputs and current grants. The [executable example](../examples/workflow.py) connects to an existing host.

The nine node types are start, agent, map, condition, template, function, subgraph, wait and end. Conditions, loop back-edges and node joins share the persistent LangGraph runtime. Map uses native `Send` and keeps ordered member receipts. Register deterministic functions in the host; put side effects in authorized tools. Templates read `inputs`, `nodes`, `item`, and `index` without evaluating Python. Parallel joins use `all`; alternative-path merges can use `any`.

Native interrupts and dependency receipts suspend execution. Resume the original workflow, node and interrupt using its original key; do not submit replacement work to recover a response. Results and versioned node evidence remain readable after a failed branch. A root cost budget and cancellation ownership follow actual child work.

See [SDK](sdk.md) and [orchestration interfaces](orchestration/README.md) for current signatures and repair contracts.

## Engine-owned execution domains

Workflow format 2 runs in a dedicated execution domain. Do not pass an ordinary session_id or configure an Agent node as manager. The engine creates node instances using the Agent's effective model, duties, architecture, tools, MCP, Skills, Context and directory grants. Private work/temp directories and history belong to the workflow; explicitly shared paths retain their grants. The same workflow can run concurrently, and branches and assistants can run in parallel without platform capacity quotas. A single instance remains a single context writer.

Agent and map nodes accept task and handoff instructions. Host-owned rules and node/step/iteration identity are separate from editable duties; predecessor output stays versioned input evidence. A complete final result is the handoff. The engine saves its receipt and grants downstream artifact access; it does not require a separate handoff call or model summary. Large text remains available through inspect_work and original context references. Business review rejection can complete normally and route back for revision.

Same-node iterations keep their context. Map members use an optional item_key, such as {{item.id}}, to retain the correct member across reordering. Duplicate keys fail before dispatch. Without a key, members are new per activation; recovery retains the original member receipts. item_label is display-only. Authorized factory assistants remain private to their node/member family and share the original budget. Private messages notify; assign_work starts auxiliary work. The node does not advance while owned auxiliary execution is unfinished or unresolved.

WorkflowRun states are accepted, running, waiting, completed, failed, cancelled and needs_review. Nodes, activations and model/tool attempts remain separate observations; pending represents an unactivated node. Waiting carries its reason, and cancellation requests do not prove actual termination.

Platform users can explicitly read project-wide instances.directory and workflows.instances pages. The overview instance picker supplies session_id and shows only the selected session; workflow instances remain in their independent workflow sessions. Workflow entries open their original node details; ordinary chat input, model overrides and direct deletion do not manage engine instances. Group chat and manager tools cannot see workflow instances or count them toward manager eligibility. OAP application instances remain excluded.

Wait nodes select mode="human" or mode="agent". Human mode requires direct real-client participation in this WorkflowRun and presents the exact predecessor handoff above an inline reply panel. Agent mode addresses the originating external controller or recipient_consumer_id; it does not expose ordinary chats or managers and never prompts a human. Node Agent tools can request only their own auxiliary family or the external controller. inputs.list/get/reply retains the original request, checkpoint and budget; the host checks the reply sender. Task-completion waits remain child Run dependencies.

Declarative Agent wait nodes also select human/agent mode; Agent mode returns to the external controller, or the owning OAP application. An idle workflow auxiliary answers through work accepted within the existing Factory/delegation grant and original budget; ordinary node-private messages remain notification-only. A selected sender's reply-question can continue the original wait. Fixed rules retain tool choice and permissions while the deferred index avoids repeating coordination tutorials; full parameter contracts load through tool_guide.
