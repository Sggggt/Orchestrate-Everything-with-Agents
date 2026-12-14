# runtime module interface

Host composition, Run acceptance, authorization, cancellation, resume and runtime capability injection.

Source: [src/oea/runtime/](../../src/oea/runtime/)

## Python interface

- `runtime/context.py`: `BuiltinTool`
  - `describe(self)`
  - `async check_action(self, context, action_id)`
  - `async authorize_replay(self, run_id, args)`
  - `async invoke(self, request)`
- `runtime/context.py`: `RunContext`
  - `async prepare(self, state, *, uses_model=True)`
  - `tool_names(self)`
  - `deferred_tools(self, names=None)`
  - `async load_tool(self, name, *, load=True, pin=False, action_id=None)`
  - `async restore_tools(self)`
  - `filter_tools(self, names)`
  - `coordination_tools(self)`
  - `check_tool_policy(self, name)`
  - `async instructions(self, *, budget_hint=None, tool_names=None)`
  - `available_skills(self)`
  - `skill_binding(self, skill_id)`
  - `async read_skill(self, skill_id, relative='SKILL.md')`
  - `async summarize(self, messages, output_tokens)`
  - `async call_model(self, state)`
  - `async model_input(self, output_tokens=None, *, input_cap=None, runtime_facts=None)`
    - Context selection reuses Host-injected read-only command facts. Current lifecycle metadata and historical receipts have separate projections while retaining original action, command and instance scope. Compaction/resume performs no command-observation tool call, model probe or re-execution.
  - `async response(self, identity)`
  - `async execute_tools(self, state)`
  - `async model_messages(self, messages)`
  - `async observe(self, state)`
  - `async apply_reply(self, state, value)`
  - `async deliver(self, state)`
  - `async complete_result(self, response_id, text, reason, *, data=None, origin='model', attempt_id=None)`
- `runtime/host.py`: `Host`
  - `assert_open(self)`
  - `async status(self)`
  - `async describe(self, operation: str)`
  - `async guide(self, area: str='', action: str | None=None)`
  - `redact(self, value)`
  - `secret(self, reference)`
  - `register_tool(self, provider)`
  - `register_graph(self, name, factory, *, version, required_tools=(), required_skills=(), source=None)`
  - `notify(self)`
  - `run_signal(self, run_id)`
  - `notify_run(self, run_id)`
  - `on_action_settle(self, run_id)`
  - `async authorize_intent(self, intent_id, name)`
  - `on_intent_settle(self, intent_id)`
  - `async emit_progress(self, run_id, frame)`
  - `async events(self, run_id)`
  - `async authorize_model(self, context, *, purpose='model')`
  - `async authorize(self, run_id, name, *, source_path=None)`
  - `async resolve_workspace(self, run_id)`
  - `launch(self, run_id)`
  - `async finish(self, run_id, state, *, error=None, wait=None, expected_state=None)`
  - `async aclose(self)`
- `runtime/runs.py`: `Runs`
  - `async submit(self, spec: RunSpec)`
  - `async get(self, run_id: str)`
  - `view(row)`
  - `async list(self, session_id: str | None=None, *, project_id: str, view='all', cursor: int=0, limit: int=25, instance_id: str | None=None)` pages project history or attention items, excluding application business records.
  - `async mark_handled(self, project_id: str, items: list[RunHandlingSelection])` batch-acknowledges user attention items against original observation times without changing execution state, stop facts or usage; returns acknowledged items and conflicts.
  - `async inspect(self, run_id: str)`
  - `async action(self, action_id: str, *, offset: int=0, limit: int=8192, attempt_id: str | None=None)`
  - `async attempts(self, action_id: str, project_id: str, *, cursor: int=0, limit: int=25)`
  - `async result(self, run_id: str, *, timeout: float=0)`
  - `async resume(self, run_id: str, idempotency_key: str, *, input: str | dict | None=None, refresh_model: bool=False, refresh_capabilities: bool=True, execution_limits: ResumeExecutionLimits | None=None)`
  - `async cancel(self, run_id: str)`
  - `async confirm_action(self, action_id: str, project_id: str, idempotency_key: str, evidence: str, outcome: Literal['completed', 'not_applied'], *, result: dict | None=None)`

## Dependencies and boundaries

Dependencies: artifacts, budgets, catalog, collaboration, context, contracts, interfaces, mcp, models, orchestration, security, skills, stdio, storage, tools, workspace.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

`runs.cancel` persists cancellation intent, then waits at most three seconds for execution-coroutine cleanup before returning current facts. Repeated requests do not interrupt cleanup again. Returning does not prove execution stopped; inspect in_flight, stopped_at, stop_confirmed and original action receipts.

`runs.list` and `runs.get` share the same owned-run-tree cancellation projection. Lists batch-check only cancellation-requested Runs on the current page, keeping list/detail/frontend stop_confirmed consistent. A root cannot be confirmed fully stopped while children are executing or unresolved.

## Shared entry points and archive

The catalog handles project and session renames, session and Agent archival, restoration and permanent deletion. Managed workspace moves have a rollback journal. Cleanup after deletion uses persisted directory ownership and resumes after interruption. Archive rejects new work intents while preserving accepted work and original idempotency receipts.

`Host.history` exposes read-only history.summary/list/get/conversation/usage for facts preserved by offline migration. History never enters new model context or replays actions. mcp.codex_candidates, mcp.import_codex and mcp.remove reuse the business service for import and soft removal.

## Project lifecycle

After exact-name confirmation, `projects.delete` withdraws new work/capability calls, cancels owned local tasks, discovery, control calls and uploads, then deregisters owned records in a domain transaction. Unresolved state/usage does not block deletion. The Host clears project configuration, tool validators, isolated MCP connections and Agent/workflow checkpoints, with cross-database cleanup resumable under the original key. External work is never falsely reported stopped; late results return OWNER_DELETED. Other projects and shared configuration remain usable. After commit, the Host deletes managed project workspaces and their archives. Project sources, external directories and offline backups remain.

## Original receipts and diagnostics

`runs.resume` optionally accepts execution_limits={"max_steps": ...} (1..100000), retaining the most recently accepted value when omitted. This limits super-steps per LangGraph invocation without resetting root budget. The resume key binds the limit change, original failure and checkpoint. EXECUTION_STEP_LIMIT reports actual limit, graph version and checkpoint; NO_PROGRESS and other stop reasons retain the latest blocking cause and evidence_ref separately.

Cancellation intent, in-flight work and observed stop remain distinct in in_flight, stop_confirmed and stopped_at. A late result settles only its original attempt and cannot rewrite a newer attempt or revive a deleted project.

`runs.action` continues reading the same attempt_id and returns offset_unit, content_view and attempt_facts. Current and archived runs.attempts use the same fact definitions. Results/errors retain stable action_id and independent attempt_id; summary-wrapper diagnostics point to the original cause/receipt. Reads never resend actions, and resume rechecks current authorization and state.

`runs.response` reads original action/attempt text, with subsequent pages carrying the first response's version. Active reads can use bounded in-process snapshots; terminal reads use saved facts. Unsaved content after restart is explicitly unsaved_gap. An old connection cannot overwrite a new attempt. runs.inspect.model_input reports the latest business-model projection's input estimate, tool-schema cost, loaded count, before/after reduction and provider-input deviation.

The default graph enters recover_context only for confirmed MODEL_CONTEXT_REJECTED. The original attempt must be terminal with no text/tool calls. After a smaller projection is persisted, it recovers once on the original model action. Custom graphs may explicitly use this capability.

The shared model executor owns ordinary-generation transport recovery. Connection establishment failure or retryable interruption after response receipt permits at most five reconnects on the original Run/action key. Each attempt retains its own text, errors and usage, checking cancellation, current grants, unresolved tools and budget. Unknown sends before response preserve the reconciliation boundary. See [model streaming boundaries](../models/README.md#streaming-output-boundaries).

Artifact pages use byte offsets. Command-log completeness is checked against the same Run's original action receipt and exact artifact ID. Downloading the whole saved file cannot establish complete original output when capture was truncated. Unknown historical origin remains unknown.

The manager uses the separately registered OEA management graph and fixed tool allowlist. runtime/instructions.py supplies immutable platform rules before editable duties. Tool discovery and actual authorization both exclude business tools, plugins and architecture overrides for manager roles.

Reply requests use explicit human/agent modes and the shared inputs.list/get/reply operations. Human participation and reply provenance are enforced by the host. See [reply requests and tool choice](../collaboration.md#reply-requests-and-tool-choice).

The host supplies accepted requester identity, task-parent identity and a reply inbox route without treating them as permission grants. A private question board may not be readable by its sender; return a directed answer to the requester's inbox when a quoted reply would not deliver. Agent replies retain source attribution and enter model context as evidence, rather than masquerading as a human instruction. Recovery may reuse an already accepted client reply without asking the same question again; a controller cannot supply a new human answer.
