# sdk module interface

Synchronous and asynchronous interfaces for standalone Agents and instances, with lazy initialization and lifecycle ownership.

Source: [src/oea/sdk/](../../src/oea/sdk/)

## Python interface

- Public types include `ArchitectureGraph`, `ArchitectureBuilder`, `ArchitectureBinding`, `AgentArchitecture` and `ArchitectureOptions`.
- `ArchitectureClient(host_or_client)` provides typed `templates`, `node_types`, `create/get/list/save`, `validate`, `publish/versions/compare`, `bind/status`, `preview/export/adjust` and `run/inspect/node_result` operations, reusing the caller lifecycle and shared services.
- See [Agent architectures](../agent-architectures.md) for complete examples, node-state mappings and version recovery.

- `sdk/agent.py`: `plain(value)`
- `sdk/agent.py`: `Agent`
  - `from_saved(cls, agent_id, *, state_dir=None, host=None, client=None, project_id=None, session_id=None, allow_commands=False)`
  - `instance(self, name='default')`
  - `run(self, text, **options)`
  - `async arun(self, text, **options)`
  - `async aprobe(self, *, idempotency_key=None, role='main', timeout=300)`
  - `probe(self, **options)`
  - `stream(self, text, **options)`
  - `astream(self, text, **options)`
  - `async aclose(self)`
  - `close(self)`
- `sdk/agent.py`: `AgentInstance`
  - `async submit(self, text, *, idempotency_key=None, policy=None, budget_id=None, parent_run_id=None, artifact_ids=())`
  - `async arun(self, text, *, idempotency_key=None, timeout=None, policy=None, budget_id=None, parent_run_id=None, artifact_ids=())`
  - `run(self, text, **options)`
  - `async astream(self, text, *, idempotency_key=None, policy=None, budget_id=None, parent_run_id=None, artifact_ids=())`
  - `stream(self, text, **options)`
  - `async aresume(self, input=None, *, run_id=None, idempotency_key=None, timeout=None, refresh_model=True, refresh_capabilities=True)`
  - `resume(self, input=None, **options)`

## Dependencies and boundaries

Dependencies: contracts, runtime, storage, tools, workspace.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.


## Lifecycle and cancellation

Constructing `Agent`, calling `Agent.from_saved` and entering a context remain lazy. First use creates or connects to a Host; `from_saved` loads the saved definition without overwriting it with constructor defaults. New Runs use the current configuration accepted by the shared service. Existing instances and their work directories remain stable.

If initialization fails, the SDK closes only the Host it created and preserves the original exception. A supplied Host or `PlatformClient` remains caller-owned. Synchronous use closes through `close()` or context exit; asynchronous use closes through `await aclose()`, including after first-use failure. Use an Agent on its original event loop.

Cancelling a coroutine waiting for `submit` or `arun` neither submits replacement work nor proves the server Run stopped. An issued submission continues receiving its original receipt and saves `last_run_id` when it arrives; `aclose()` waits for these receipts before closing owned resources. Closing an SDK wrapper never closes a shared Host. Read `runs.get` or `runs.result` with the original Run ID to reconcile results; use the shared `runs.cancel` operation to request a stop.

Closing `stream` or `astream` early closes the underlying event observer immediately without cancelling the Run. Events observe progress; the durable result remains readable after disconnection. Cancellation, stream closure and result recovery never create a new key or resubmit work.


After reconnecting, use `instance.aresume(run_id=original_run_id, ...)` to resume that specific Run. The SDK retains the accepted ID so subsequent input waits can use the same instance's `aresume(...)`. Resume reuses the original Run, budget and directory without creating a new work intent.

## Task history and handling

`PlatformClient.call("runs.list", {"project_id": project_id, "view": "attention", "limit": 20})` pages outstanding platform tasks across the project. Omit `view` for all history; add `session_id` to narrow the scope. The response supplies the next `cursor`, original execution `state`, `handling_state` and `handled_at`.

Use `RunHandlingSelection(run_id=..., expected_updated_at=...)` with `host.runs.mark_handled`, or pass each selection's JSON representation to `PlatformClient.call("runs.mark_handled", ...)` and the same control MCP operation. The project and selected observations are required; batches are bounded at 100. The result separates acknowledged `items` from changed `conflicts`. This operation never resolves external actions, changes accounting or cancels a Run. The original execution state remains available after a task is handled.
