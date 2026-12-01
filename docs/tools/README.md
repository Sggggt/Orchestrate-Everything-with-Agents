# tools module interface

Tool types, function binding, authorized execution, stable action keys and receipts.

Source: [src/oea/tools/](../../src/oea/tools/)

## Python interface

- `tools/__init__.py`: `ToolKit`
  - `local(cls, *, files=True, commands=False, images=False)`
  - `with_tools(self, *functions)`
  - `with_mcp(self, server_id, *, tools=None)`
- `tools/contracts.py`: `ToolSpec`
- `tools/contracts.py`: `ToolProvider`
  - `describe(self)`
  - `async invoke(self, request: dict)`
- `tools/functions.py`: `FunctionTool`
  - `describe(self)`
  - `model_schema(self)`
  - `bind_arguments(self, arguments)`
  - `async invoke(self, request)`
- `tools/functions.py`: `tool(function=None, **options)`
- `tools/gateway.py`: `PreparedTool`
- `tools/gateway.py`: `ToolGateway`
  - `register(self, provider)`
  - `catalog(self, names)`
  - `prepare(self, name, arguments)`
  - `async invoke(self, run_id, name, arguments, operation_key, *, contract_hash=None, model_step=None)`
  - `async invoke_intent(self, intent_id, prepared, operation_key, *, wait=True)`
  - `guard(db, run_id, intent_id)`
  - `has_inflight(self, run_id)`
  - `commit_owned(self, db, action_id, run_id, result)`
  - `async confirm(self, action_id, project_id, idempotency_key, evidence, outcome, *, result=None, intent_id=None)`
  - `async inspect(self, action_id)`
  - `async cancel(self, run_id, *, wait=True)`
  - `async aclose(self)`

## Dependencies and boundaries

Dependencies: contracts, storage.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

After a cancellation wait expires, the runtime uses wait=False through the same gateway to inspect unfinished action receipts immediately; repeated inspection does not cancel the original call again. Unresolved actions remain needs_review and late original results may settle them. A cancellation request never proves actual stop.

## On-demand model discovery

Tools.loading defaults to deferred: business MCP/function tools first enter a searchable short catalog and full input schemas do not enter the first request. Basic local/runtime tools keep native declarations. A small fixed set needed on every turn may explicitly use eager loading.

The model searches authorized names/descriptions with tool_guide(query="...", cursor=0, limit=10), or selects a known exact name directly with tool_guide(name="exact_name"). Its full native parameters enter the next model request. Calls retain the original name and the same ToolGateway for execution, validation, usage and receipts.

The catalog retains MCP server and original tool names for searching opaque native aliases. Unload unneeded parameters with tool_guide(name="exact_name", load=false), without deleting actions/results. Loading and unloading resume through original Run receipts.

Selection state and events persist transactionally in run_tool_state with original tool_guide receipts. Resume checks current contracts/grants; new Runs select afresh. Each turn intersects catalog, schemas and execution with current grants. Run allowlists name actual tools. Discovery only reads granted capabilities and never replaces required successful-tool receipts or expands authority.

tools.schema_budget_tokens is a soft deferred-schema residency target, defaulting to min(8192, context.input_tokens/4). At next request preparation, pressure/recency can unload schemas, but a newly loaded tool gets at least one request opportunity. tool_guide(name="exact_name", pin=true) protects authorized residency; eager keeps the complete set. A required large schema may exceed the soft target while the whole request still meets hard input limits. Requests record actual contract hashes; contract changes after generation return TOOL_CONTRACT_CHANGED.

Parameter errors retain at most five safe field diagnostics without echoing input. Pre-execution rejection and its tool result persist transactionally as tool.rejected, linked to original response, call and contract. Replay never duplicates events or invents dispatch/usage.

Ordinary MCP errors return with their tool result. Recognized structured codes, stages, field paths and capabilities enter next-turn diagnostics; full responses remain on original action receipts. Repeated errors add guidance to the original model request. Dispatch, retry and stop retain existing semantics.

tools/discovery.py performs deterministic bounded search without model calls. RunContext.model_input records available/deferred/loaded/schemas counts, with actual transmitted schemas in estimates. This uses ordinary native tool-list updates and requires no provider-specific deferred parameter.
