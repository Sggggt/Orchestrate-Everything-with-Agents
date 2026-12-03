# orchestration module interface

Compile and execute default Agent graphs, business workflows, parallel work, subgraphs and interrupts through LangGraph.

Source: [src/oea/orchestration/](../../src/oea/orchestration/)

Agent execution architectures use `ArchitectureGraph` and `ArchitectureBuilder`; `architectures.*` manages drafts, immutable versions and explicit bindings. Business workflows continue to use `WorkflowGraph`. Their states, node semantics and execution ownership are modeled separately; see [Agent architectures](../agent-architectures.md).

Declarative Agent graphs compile directly to native LangGraph state graphs, including branches, bounded loops, pure-computation parallel joins, `Send`, subgraphs and interrupts. Model/tool action identity includes graph scope and node activation, so re-entry after a saved receipt does not repeat effects. `ArchitectureClient`, control MCP and Web call the same service. Binding activation and Run acceptance share a transaction boundary.

## Execution and recovery contracts

- Declarative graphs compile to LangGraph. Default Agent graphs and registered Python graphs share capability nodes and durable checkpointing. Graph state contains identities, small state and result references; runtime capabilities are injected through context.
- `map` dispatches through native `Send`, joining results in input order with item-specific errors; empty input returns an empty result. `all_settled` collects all results. With `all_succeeded` and `fail_fast`, the first member failure terminates the graph and requests cancellation of owned work. `collect_independent` waits for independent members to settle.
- Cancellation requests and observed stops are recorded separately. In-flight external actions remain `needs_review`, and late results settle the original action. Continuation after settlement requires explicit acknowledgement. Cancellation propagates only through the WorkflowRun's actual child ownership.
- SQLite checkpoints and action receipts persist separately. Resume preserves the original graph, Run, budget and action keys; saved successful results do not run again. Human replies bind to the original interrupt, and replaying a stable resume key reads its original receipt.
- Archived sessions reject new root work. Original-key replay returns the original Run, and accepted work continues.

## Python interface

`runs.resume` and `workflows.resume` share `ResumeExecutionLimits`, changing only `max_steps` (1..100000). Omission retains the most recently accepted limit; a reused key with a different limit conflicts. Successful output, original budget and action keys remain. Exhaustion returns `EXECUTION_STEP_LIMIT`, measured in LangGraph super-steps.

The default graph handles confirmed context-window rejection through `recover_context`: the original attempt must be terminal, contain no text or tool calls, remain uncancelled and retain authorization and budget. One retry is allowed only after a smaller projection is persisted. The retry count lives in graph state; the logical action is reused and the original attempt archived. Unknown sends, timeouts, disconnections, no reduction and insufficient budget do not automatically resend. Custom graphs must explicitly include this capability.

- `orchestration/graphs/default.py`: `AgentState`
- `orchestration/graphs/default.py`: `AgentExecutionContext`
  - `async prepare(self, state: AgentState)`
  - `async call_model(self, state: AgentState)`
  - `async execute_tools(self, state: AgentState)`
  - `async observe(self, state: AgentState)`
  - `async deliver(self, state: AgentState)`
  - `async apply_reply(self, state: AgentState, value)`
- `orchestration/graphs/default.py`: `AgentGraphContext`
- `orchestration/graphs/default.py`: `async prepare(state: AgentState, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/default.py`: `async model(state: AgentState, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/default.py`: `async tools(state: AgentState, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/default.py`: `async observe(state: AgentState, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/default.py`: `async deliver(state: AgentState, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/default.py`: `async wait(state: AgentState, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/default.py`: `compile_agent_graph(checkpointer)`
- `orchestration/graphs/process.py`: `async prepare(state, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/process.py`: `async execute(state, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/process.py`: `async wait(state, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/process.py`: `async deliver(state, runtime: Runtime[AgentGraphContext])`
- `orchestration/graphs/process.py`: `compile_process_graph(checkpointer)`
- `orchestration/graphs/templates.py`: `references(value)`
- `orchestration/graphs/templates.py`: `lookup(scope, path)`
- `orchestration/graphs/templates.py`: `resolve(value, scope, depth=0)`
- `orchestration/graphs/templates.py`: `compare(left, operator, right)`
- `orchestration/graphs/workflow.py`: `merge(previous, update)`
- `orchestration/graphs/workflow.py`: `WorkflowState`
- `orchestration/graphs/workflow.py`: `MapItem`
- `orchestration/graphs/workflow.py`: `WorkflowGraphContext`
- `orchestration/graphs/workflow.py`: `ordinary(node)`
- `orchestration/graphs/workflow.py`: `dispatch(node)`
- `orchestration/graphs/workflow.py`: `member(node)`
- `orchestration/graphs/workflow.py`: `child_wait(node)`
- `orchestration/graphs/workflow.py`: `input_wait(node)`
- `orchestration/graphs/workflow.py`: `names(node)`
- `orchestration/graphs/workflow.py`: `route_map(node, state)`
- `orchestration/graphs/workflow.py`: `done(node)`
- `orchestration/graphs/workflow.py`: `compile_workflow(definition, checkpointer)`
- `orchestration/graphs/workflow_context.py`: `WorkflowContext`
  - `iteration(self, node, state)`
  - `async step(self, node, state, arguments, *, unblocked=False)`
  - `async save(self, node, step, state, reference=None, error=None)`
  - `update(self, node, state, step, *, failed=None, **other)`
  - `recorded_failure(self, node, state, step, *, dispatched=False)`
  - `async outputs(self, run_ids, *, include_results=True)`
  - `async materialize(self, step_id, version=None)`
  - `async scope(self, refs, value, *, item=None, index=None, versions=None)`
  - `async arguments(self, node, state)`
  - `blocked(self, node, state)`
  - `input_refs(self, node, state)`
  - `async skip(self, node, state)`
  - `async execute(self, node, state)`
  - `async dispatch_agent(self, node, state)`
  - `async prepare_map(self, node, state)`
  - `async map_member(self, node, item)`
  - `async map_member_error(self, item, error)`
  - `async dispatch_subgraph(self, node, state)`
  - `async wait_descriptor(self, node, state)`
  - `async dispatch_error(self, node, state, error)`
  - `async prepare_input(self, node, state)`
  - `async cached_dispatch(self, node, state)`
  - `async accept_input(self, node, state, step, value)`
  - `async settle(self, node, state)`
- `orchestration/registry.py`: `AgentGraphs`
  - `register(self, name, factory, *, version, required_tools=(), required_skills=(), source=None)`
  - `available(self, execution)`
  - `resolve(self, execution)`
  - `async list(self)`
- `orchestration/service.py`: `Workflows`
  - `register_function(self, function, *, name=None)`
  - `notify(self, run_id, *, settled=False)`
  - `signal(self, run_id)`
  - `project_id(run)`
  - `async node_types(self)`
  - `async schema(self)`
  - `async create(self, project_id: str, name: str, graph: WorkflowDraft, *, workflow_id: str | None=None, description: str='')`
  - `async get(self, workflow_id: str, project_id: str)`
  - `async list(self, project_id: str, *, cursor: int=0, limit: int=25, include_archived: bool=False, deleted_only: bool=False)`
  - `async update(self, workflow_id: str, project_id: str, expected_revision: int, *, graph: WorkflowDraft | None=None, name: str | None=None, description: str | None=None)`
  - `async validate(self, project_id: str, graph: dict)`
  - `async activity(self, project_id: str, *, cursor: int=0, limit: int=100)`
  - `async set_archived(self, workflow_id: str, project_id: str, archived: bool, expected_revision: int)`
  - `async remove(self, workflow_id: str, project_id: str, expected_revision: int, *, confirmed: bool=False)`
  - `async restore(self, workflow_id: str, project_id: str, expected_revision: int)`
  - `async run(self, workflow_id: str, inputs: dict, idempotency_key: str, *, project_id: str, session_id: str | None=None, expected_revision: int | None=None, budget_id: str | None=None, parent_workflow_run_id: str | None=None)`
  - `async get_run(self, workflow_run_id: str, *, project_id: str)`
  - `async list_runs(self, workflow_id: str, *, project_id: str, cursor: int=0, limit: int=25)`
  - `async inspect(self, workflow_run_id: str, *, project_id: str)`
  - `async node_result(self, workflow_run_id: str, node_id: str, *, project_id: str, step_id: str | None=None, version: str | None=None, metadata_only: bool=False)`
  - `async members(self, workflow_run_id: str, node_id: str, *, project_id: str, step_id: str | None=None, version: str | None=None, cursor: int=0, limit: int=25)`
  - `async result(self, workflow_run_id: str, *, project_id: str, timeout: float=0)`
  - `async compute(self, context, node, step, arguments)`
  - `inflight(self, run_id)`
  - `config(run_id, definition)`
  - `launch(self, run_id, *, restart=False)`
  - `async finish(self, run_id, state, *, error=None, wait=None, result_ref=None)`
  - `async resume(self, workflow_run_id: str, idempotency_key: str, *, project_id: str, input: str | dict | None=None, interrupt_id: str | None=None, node_id: str | None=None, execution_limits: ResumeExecutionLimits | None=None)`
  - `async cancel(self, workflow_run_id: str, *, project_id: str)`
  - `async open(self)`
  - `async aclose(self)`
- `orchestration/types.py`: `Position`
- `orchestration/types.py`: `Viewport`
- `orchestration/types.py`: `StartConfig`
  - `valid_input_schema(cls, value)`
- `orchestration/types.py`: `AgentNodeConfig`
- `orchestration/types.py`: `MapConfig`
- `orchestration/types.py`: `ConditionConfig`
- `orchestration/types.py`: `TemplateConfig`
- `orchestration/types.py`: `FunctionConfig`
- `orchestration/types.py`: `SubgraphConfig`
- `orchestration/types.py`: `WaitConfig`
- `orchestration/types.py`: `EndConfig`
- `orchestration/types.py`: `Node`
- `orchestration/types.py`: `StartNode`
- `orchestration/types.py`: `AgentNode`
- `orchestration/types.py`: `MapNode`
- `orchestration/types.py`: `ConditionNode`
- `orchestration/types.py`: `TemplateNode`
- `orchestration/types.py`: `FunctionNode`
- `orchestration/types.py`: `SubgraphNode`
- `orchestration/types.py`: `WaitNode`
- `orchestration/types.py`: `EndNode`
- `orchestration/types.py`: `Edge`
- `orchestration/types.py`: `WorkflowDraft`
- `orchestration/types.py`: `WorkflowGraph`
  - `references(self)`
- `orchestration/types.py`: `WorkflowBuilder`
  - `node(self, identity, kind, *, title='', x=0, y=0, join='all', **config)`
  - `connect(self, source, target, *, branch='default')`
  - `build(self, *, failure_policy='fail_fast', budget=None, max_steps=512)`

## Dependencies and boundaries

Dependencies: catalog, contracts, runtime, stdio, storage, tools.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

The default recovery path is `model -> recover_context -> model`, entered only after confirmed rejection; the normal path adds no node or model call. The retry marker stays in original graph state and evidence in original events. Workflow and Agent `execution_limits.max_steps` both limit super-steps per LangGraph invocation.

Agent nodes derive display metadata from `title` and node ID. Map's optional `item_label` resolves in the existing template scope to at most 120 characters, defaulting to item position. These labels require no model call and do not change Run identity, version or acceptance.

## Workflow format 2

Business WorkflowGraph.format_version is 2; Agent ArchitectureGraph.format_version remains 1. Workflows own isolated execution sessions and ordinary Agent node instances. AgentNodeConfig has agent_id, input, task, handoff and policy; manager role selection is retired. MapConfig additionally supports item_key, item_label and outcome. WorkflowRun.run accepts project ownership, inputs and a stable intent key rather than an ordinary session.

instances.directory(project_id, agent_id, cursor, limit) provides the user's paginated ordinary/manager/workflow directory. workflows.instances(workflow_run_id, project_id, node_id, cursor, limit) provides node and auxiliary records. Both are shared SDK/HTTP/MCP operations and exclude OAP. Manager execution uses its narrower roster, never the supervisor directory. Complete results and published artifacts are transferred by accepted predecessor versions. Native interrupts, parent/child ownership and the original root budget govern auxiliary completion and recovery.
