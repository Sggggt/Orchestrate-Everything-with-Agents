# MCP and client Skills

The control MCP connects to an already running OEA 4 host using protocol 4.0. Install the matching [platform wheel](getting-started.md#quick-install) with the `mcp` extra, then use the installed command:

```sh
oea mcp
```

The workbench offers **插件 → MCP → 连接 AI 客户端** to merge a connection for Codex or Antigravity and optionally install its bundled Skill. It pins this Host's absolute command and data directory, preserves unrelated settings and backs up a changed configuration. Existing Skill directories are preserved. Reload the client, then read `host.status` to verify the connection.

A manually configured default connection needs no directory argument. It reads the saved endpoint and authentication from `~/.oea/data`, or an explicitly isolated `OEA_HOME`. The server only connects to the existing host; start `oea serve` first. A Codex connection uses command `oea` and arguments `["mcp"]`. Calls create OEA-owned records in that host, not a new database for each Codex chat.

After installation or PATH changes, restart your MCP client so it sees the updated environment. With a manually managed Python environment, a graphical client may not inherit the activated terminal's PATH. Use `(Get-Command oea).Source` in Windows PowerShell, `where oea` in Windows Command Prompt, or `command -v oea` on Linux to find the installed executable. Set that absolute executable path as the client command when needed; keep arguments `["mcp"]`. The [setup guide](getting-started.md#mcp-client) covers command lookup. Windows convenience scripts are optional.

It exposes `platform_guide(consumer_id, area, action)` and `platform_call(consumer_id, operation, params)`. Discover the current action, then execute the exact shared operation. SDK, HTTP and MCP use the same registry, authorization and receipts. Read the [interface module](interfaces/README.md) for the maintained transport contract.

API Box model configuration is shared across all entry points. Discover `models.save` to configure `model.protocol` as `openai` (default) or `anthropic`; credentials still use `models.set_credential`. Changing the wire protocol adds no MCP tools or separate execution path. See [model protocols](models/README.md#wire-protocols).

The `architectures` area covers template/node discovery, project drafts, validation, immutable publication, comparison, explicit binding, trial runs and node evidence. Discover only the selected action. Large draft writes return references to their original revision; reading them never repeats the write. Native Python factories are registered through trusted source code, not uploaded executable strings. The bundled Skill routes this work to its separate [Agent architecture workflow](../integrations/codex/orchestrate-everything-with-agents/workflows/agent-architecture.md); see the [architecture guide](agent-architectures.md).

Keep a stable consumer identity within one conversation. Independent conversations use separate identities. Lists return bounded pages. Large results return `result_ref`; `results.read` reads the selected JSON Pointer with its original project and consumer ownership. Reading a result never repeats the mutation that created it.

For platform task history, discover `runs.list` and pass `project_id`; `session_id` is optional and `view="attention"` selects outstanding user attention. When the user requests acknowledgement, `runs.mark_handled` accepts up to 100 selected tasks with their observed `updated_at`. It returns acknowledged items and revision conflicts, retaining the original execution and accounting states. It does not confirm side effects or cancel work. Default architecture binding remains available while historical tasks need attention and applies only to subsequently accepted Runs.

For tool failures, `runs.inspect` shows the recorded blocker and repeated occurrences. When the evidence includes an `action_id`, read the original tool result with `runs.action`. For a call rejected before dispatch, use the field diagnostics in `rejections`. Use the reported stage and cause to decide whether to correct the next call or inspect an unresolved outcome.

For a platform instance's conversation, use `instances.history` to read a bounded page and `instances.message` to read text from one entry. Discover only the operation you need. Both use the existing control MCP tools and check the owning instance and project.

Continue with the returned `next_offset` on the same reference and Pointer. Pages expose a fixed content version and selected-text hash; dynamic responses retain their original snapshot even while execution progresses. `limit` defaults to 16,384 and accepts 1..65,536 Unicode code points, and a Pointer is at most 512 characters. To observe newer state, issue a new read-only query. An unavailable old version must not be recovered by repeating a write.

`projects.delete` is the confirmed permanent project revocation operation: exact name confirmation and a stable key revoke work and remove all owned records, unresolved usage and graph checkpoints. Former ledger or execution status does not veto deletion. Reuse the original key after an interrupted cleanup. Source files, backups and other projects remain; external effects already issued are not rolled back.

Delete active registrations with `agents.remove`, `mcp.remove`, or `skills.remove` through `platform_call`. Discover the selected action with `platform_guide`, then pass its object ID and current `expected_revision` (plus `project_id` for project-scoped Agents or Skills; upstream MCP servers are global). Frontend delete buttons use these same operations, including when source files are missing. Removal hides the registration and withdraws future use while retaining history, receipts and source files. An Agent with unfinished or unresolved work must be settled before deletion. Existing configuration references are retained for explicit repair. The control MCP continues to expose exactly two tools.

From 4.1.0, the wheel includes the supplied [Codex skill](../integrations/codex/orchestrate-everything-with-agents/SKILL.md) and [Antigravity configuration package](../integrations/antigravity/README.md). `oea export-skill --output EXTERNAL_SKILL_DIRECTORY` keeps its existing Codex default; select `--client antigravity` for that client's Skill. To export the full Antigravity package, including `plugin.json`, `mcp_config.json`, assets and Skills, use `oea export-integration --client antigravity --output EXTERNAL_PACKAGE_DIRECTORY`. Exports refuse existing destinations. Local paths, connection names and object IDs belong in your installed local configuration.

`MCPServer.expose_to_controller` controls new external controller calls for every client; Agent grants and caller-owned receipt reads retain their existing behavior. Earlier stored settings use a retired client-specific key. Stop the host and run the [offline settings migration](migration/README.md#controller-settings) before opening that state with 4.1.0.

Business MCP services are separate from platform control. Save a service with named secret references, discover its tools, then bind selected upstream names in `tools.mcp`. Discovery does not execute business work. Current project, service, Agent and Run grants are checked at invocation and replay. Consumer-scoped sessions are the default; explicit shared sessions share upstream conversational state.

For a controller's explicit tool trial use `mcp.call` and retain its original key. Read `mcp.call_result`; request cancellation with `mcp.cancel_call`. An unknown external outcome requires evidence through `mcp.confirm_call`; confirmation does not resend the invocation. See the [SDK](sdk.md) and [MCP module](mcp/README.md).
