# interfaces module interface

CLI, existing-Host clients, control MCP and typed operation registration.

Source: [src/oea/interfaces/](../../src/oea/interfaces/)

## Python interface

- `interfaces/cli.py`: `parser()`
- `interfaces/cli.py`: `async request(args)`
- `interfaces/cli.py`: `main(argv=None)`
- `interfaces/launch.py`: `serve(data_dir=None, *, host="127.0.0.1", port=None, allow_commands=False)`
- `interfaces/client.py`: `PlatformClient`
  - `from_data_dir(cls, data_dir=None, **options)`
  - `async call(self, operation, params=None, *, compact=False, consumer_id=None, agent_name=None)`
  - `async events(self, run_id, *, after=0)`
  - `async browser_url(self)` issues a one-use local browser login link without exposing the persistent control credential in its URL.
  - `async upload_artifact(self, source, *, project_id, idempotency_key, session_id=None, name=None)`
  - `async aclose(self)`
- `interfaces/mcp.py`: `create_server(data_dir=None, *, client_factory=None)`
- `interfaces/mcp.py`: `run_server(data_dir=None)`
- `interfaces/integration.py` stages bundled native plugin resources; it does not install a standalone Skill.
- `interfaces/clients.py`: `install_integration(client, *, data_dir=None, replace=False)` installs a complete client plugin, preserving settings with conflict detection, backups, idempotency and write-failure rollback.
- `interfaces/registry.py`: `OperationRegistry`
  - `register(self, name, handler, *, read_only=False)`
  - `async call(self, name, params=None, *, correlation_id=None, causation_id=None, consumer_id=None, agent_name=None, user_initiated=False)`
  - `describe(self, name)`
  - `guide(self, area, action=None)`

## Dependencies and boundaries

`oea serve`, `oea mcp` and `oea request` default to `~/.oea/data`; `oea paths` reports the actual layout. Startup verifies the saved local endpoint and reuses an existing Host, preserving its saved port after an offline restart. Timeout or authentication failure never starts another Host. MCP and management clients read connection material without creating a database when the directory is missing.

`oea open` uses the existing Host and local control credential to open an authenticated workbench. `--print-url` returns a short-lived, single-use login link. Visiting the home page does not create a management session.

After installing OEA, run `oea install-integration --client codex` or `--client antigravity`, or use the workbench client installation dialog. Both call the same installer and write native plugin resources and scoped settings. Different existing files require explicit backed-up replacement. The Web adapter fixes the data directory to the current Host; it accepts no arbitrary command or destination. No additional client CLI, split export or batch-script setup is required.

Dependencies: artifacts, contracts, migration, models, storage, web, workspace.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

`host.status.allow_commands` reports the Host command grant; Agent bindings do not change it. Windows launchers enable this grant by default, while `oea serve` requires explicit `--allow-commands`. Reusing a Host preserves its grant. Command denial remains `PERMISSION_DENIED`, with `continuation=request_user_authorization` and `details.required_host_option` for checking existing authorization and arranging an idle restart.

## External collaboration

External Agent products participate as peer chat members while keeping management authorization separate. Explicitly join with `members.join`, discover targets with `members.list`, read the current conversation's durable directed inbox with `members.inbox`, acknowledge with `members.mark_read`, and leave with `members.leave`. Send external member IDs in `external_mentions`. A directed request can wake an exact signed-in provider conversation. Use `notify_only=true` for delivery alone. A later `WAKE_UNCONFIRMED` issue leaves the original delivery intact. Write user-facing replies directly in chat without a user mention. Existing internal recipient fields retain their meaning. SDK, HTTP and the two control MCP tools share these operations and receipts. See [external chat members](../collaboration.md#external-chat-members) for scope, reconnect, pagination and read semantics.

External identities use persistent registration numbers in the .oea environment: reuse an existing free account first, and register only when existing numbers are occupied. Subagents follow the same rule. Chat history lists one member per account, retains departed members as disabled “left” entries, and never uses conversation hashes as labels. Users read chat directly without being mention recipients. See the [registered identity contract](../collaboration.md#registered-external-identities).
