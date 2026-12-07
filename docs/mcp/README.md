# mcp module interface

Global configuration, client import, discovery, sessions, authorization and calls for upstream business MCP services.

Source: [src/oea/mcp/](../../src/oea/mcp/)

## Python interface

- `mcp/clients.py`: supported-client detection, candidate reading, selected import and local directory inspection (`detect_clients`, `client_candidates`, `import_client`, `inspect_local`).
- `mcp/upstream.py`: `MCPServer`, a global configuration without `project_id`.
  - `target(self)`
- `mcp/upstream.py`: `alias(server_id, name, revision)`
- `mcp/upstream.py`: `Connection`
  - `async serve(self)`
  - `async aclose(self)`
- `mcp/upstream.py`: `UpstreamTool`
  - `describe(self)`
  - `async invoke(self, request)`
- `mcp/upstream.py`: `UpstreamMCP`
  - `async open(self)`
  - `secret(self, reference)`
  - `async save(self, definition: MCPServer, *, expected_revision: int | None=None)`
  - `async retire_idle(self)`
  - `after_settle(self)`
  - `async remove(self, server_id: str, expected_revision: int)`
  - `client_identity(name)`
  - `read_codex(config_path)`
  - `codex_definition(self, name, source)`
  - `async codex_candidates(self, config_path: Path, *, cursor: int=0, limit: int=25)`
  - `async import_codex(self, config_path: Path, server_names: tuple[str, ...])`
  - `async register_directory(self, directory: Path)`
  - `async inspect(self, server_id: str, *, project_id: str | None=None)`
  - `connection_state(self, server_id, revision)`
  - `async calls(self, server_id: str, project_id: str | None=None, *, cursor: int=0, limit: int=25)`
  - `async disconnect(self, server_id: str)`
  - `consumer(consumer_id)`
  - `intent_scope(db, call_id, project_id, consumer_id)`
  - `async authorize_intent(self, intent_id, name)`
  - `async call(self, server_id: str, tool_name: str, arguments: dict, idempotency_key: str, *, project_id: str, consumer_id: str | None=None, wait: bool=True)`
  - `async call_result(self, call_id: str, *, project_id: str, consumer_id: str | None=None, version: str | None=None)`
  - `async cancel_call(self, call_id: str, *, project_id: str, consumer_id: str | None=None)`
  - `async confirm_call(self, call_id: str, idempotency_key: str, evidence: str, outcome: Literal['completed', 'not_applied'], *, project_id: str, consumer_id: str | None=None, result: dict | None=None)`
  - `async get(self, server_id: str)`
  - `async list(self, *, cursor: int=0, limit: int=25, include_removed: bool=False, project_id: str | None=None)`
  - `async schema(self)`
  - `async set_credential(self, server_id: str, target: Literal['header', 'environment'], name: str, value: str, expected_revision: int)`
  - `async tools(self, server_id: str, *, revision: int | None=None)`
  - `controller_scope(project_id, consumer_id)`
  - `async connection(self, server_id, revision, *, consumer=None)`
  - `register(self, server_id, revision, catalog)`
  - `async discover(self, server_id: str, *, consumer_id: str | None=None)`
  - `async bind(self, context)`
  - `names(self, context)`
  - `current_grant(self, context, tool)`
  - `async authorize(self, context, name)`
  - `async aclose(self)`

## Dependencies and boundaries

Dependencies: contracts, interfaces, storage, tools.

Cross-module calls use explicit Python objects and injected services; callable HTTP/MCP operations come from the shared registry. Upstream registrations are global rather than project-owned, while receipts and authorization retain each call's project and Run boundaries.

## Management operations

`mcp.codex_candidates(config_path, cursor=0, limit=25)` reads an explicitly selected local TOML file and pages server metadata without returning credentials or connecting. `mcp.import_codex(config_path, server_names)` saves only selected global registrations; nonempty environment/header secrets enter the vault. Existing IDs return skipped without overwriting settings. Control MCP, dynamic authentication, remote executors and denylist-only tool configurations require manual setup. Results distinguish imported, skipped and errors.

`mcp.remove(server_id, expected_revision)` saves removed=true and enabled=false while preserving source directories, secrets, old discovery snapshots and action receipts. `mcp.list` hides removed entries unless include_removed=true; explicit old versions through get/tools and call history remain readable. Removal does not fabricate cancellation of in-flight actions.

Frontend server cards and details allow removal without connecting or reading the source directory. External MCP uses the same remove operation. The mcp.saved event carries removed, allowing the frontend to close the removed editor and refresh discovery. Repeated removal accepts the original or resulting revision. Referencing Agent configurations remain for explicit user adjustment.

Reply requests retain control protocol 8.0: inputs.list/get/reply supervises original requests. wait_for_input explicitly selects human or agent mode; sender provenance and direct-human eligibility are enforced by the host, including program and custom-graph suspensions. See [reply semantics](../collaboration.md#reply-requests-and-tool-choice).
