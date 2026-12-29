# MCP and client Skills

OEA 5.1.2 uses control protocol 9.0, state schema 20 and OAP 1.0. Install the matching OEA package with the `mcp` extra. On the workbench MCP page choose **Install client plugin** and select your client, or use the corresponding CLI command below.

The plugin lets an external Agent operate OEA. **MCP** exposes operation discovery, calls and receipts. The bundled **Skill** guides the Agent to the relevant workflow and verification steps. The Host enforces access. A Skill cannot grant permissions.

The experimental [Android workbench](../mobile/README.md) uses [direct-link protocol 4](mobile.md) over iroh. Use matching versions on both devices and pair through the computer’s workbench. Android does not require a control MCP plugin. Android discovers enabled [Agent Provider plugins](plugins/agent-providers.md) on the computer. Use a matching client integration for desktop logins and replies. A directed group request can wake the signed-in conversation when the client supplies a native thread ID and the provider can write to that thread. Select **Notify only** to deliver without waking.

For ordinary conversations the `runs.submit` and `messages.send` operations accept optional `spec.image_ids`. Use [completed session uploads](contracts/README.md#conversation-images). Do not put image bytes into a prompt or an MCP argument. Upload images through the paired device or the workbench. Cross-device sessions use the separate operations under `peers`.

Claude Code is a bundled conversation provider. Use **Other agents** to create its dedicated session. The two client installers below cover Codex and Antigravity. For CLI clients configured separately, use `oea mcp` over stdio with the matching Host and set `OEA_CLIENT_PRODUCT` to the registered product name. In Claude Code restricted mode the provider disables external MCP servers. A private response stays private unless an authorized client explicitly posts it.

The two control tools keep their existing schemas. Permission handling for a provider turn belongs to its adapter. With Host command access enabled, Codex full access accepts a plain, explicitly identified MCP tool approval once. Login URLs, forms requiring input, other confirmation requests and shell approval policy keep their separate behavior. A local owner may explicitly select an isolated startup mode such as Antigravity Turbo when creating a conversation. Cross-device projections do not accept a launch mode or permission change. The control MCP does not expose this choice. The MCP adapter reads the enabled provider metadata paths at connection time and extracts the current thread ID from client tool metadata. Reload the client after an integration or provider change, then join the selected group again. Never infer a thread ID from a username, a recent conversation or a consumer ID.

```sh
oea install-integration --client codex
oea install-integration --client antigravity
```

Install through the dialog or run the command for your client, then reload that client. MCP and the full Skill are installed together; no separate client CLI, script, manual source registration or configuration-file copying is required. Installation itself works with the Host stopped and makes no model call. Start the OEA Host before asking the installed plugin to read host.status.

The installer pins the current OEA executable and chosen Host directory. Use --data-dir for a custom state directory; it does not move state or create another Host. An unchanged repeat is a no-op. Existing differing plugin files or legacy OEA MCP/Skill installations cause a conflict; --replace explicitly backs up and replaces those OEA files. Other client services, configuration and explicit plugin enable/disable choices are preserved.

Codex uses its configured local marketplace and installed cache; Antigravity uses its standard plugin directory. See the [Codex](../integrations/codex/README.md) and [Antigravity](../integrations/antigravity/README.md) installation details. The old export commands, plugin batch scripts and independent Web configuration writer remain removed. The authenticated Web adapter calls the shared installer with the current Host directory; it accepts only a supported client and explicit replacement flag. The core stdio transport remains `oea mcp` for the installed plugin and custom developer clients.

It exposes `platform_guide(consumer_id, area, action)` and `platform_call(consumer_id, operation, params)`. Discover the current action, then execute the exact shared operation. SDK, HTTP and MCP use the same registry, authorization and receipts. Read the [interface module](interfaces/README.md) for the maintained transport contract.

API Box model configuration is shared across all entry points. Discover `models.save` to configure `model.protocol` as `openai` (default) or `anthropic`; credentials still use `models.set_credential`. Changing the wire protocol adds no MCP tools or separate execution path. See [model protocols](models/README.md#wire-protocols).

The `architectures` area covers template/node discovery, project drafts, validation, immutable publication, comparison, explicit binding, trial runs and node evidence. Discover only the selected action. Large draft writes return references to their original revision; reading them never repeats the write. Native Python factories are registered through trusted source code, not uploaded executable strings. The bundled Skill routes this work to its separate [Agent architecture workflow](../integrations/codex/oea/skills/orchestrate-everything-with-agents/workflows/agent-architecture.md); see the [architecture guide](agent-architectures.md).

Keep a stable consumer identity within one conversation. Independent conversations use separate identities. Lists return bounded pages. Large results return `result_ref`; `results.read` reads the selected JSON Pointer with its original project and consumer ownership. Reading a result never repeats the mutation that created it.

For platform task history, discover `runs.list` and pass `project_id`; `session_id` is optional and `view="attention"` selects outstanding user attention. When the user requests acknowledgement, `runs.mark_handled` accepts up to 100 selected tasks with their observed `updated_at`. It returns acknowledged items and revision conflicts, retaining the original execution and accounting states. It does not confirm side effects or cancel work. Default architecture binding remains available while historical tasks need attention and applies only to subsequently accepted Runs.

For tool failures, `runs.inspect` shows the recorded blocker and repeated occurrences. When the evidence includes an `action_id`, read the original tool result with `runs.action`. For a call rejected before dispatch, use the field diagnostics in `rejections`. Use the reported stage and cause to decide whether to correct the next call or inspect an unresolved outcome.

For a platform instance's conversation, use `instances.history` to read a bounded page and `instances.message` to read text from one entry. Discover only the operation you need. Both use the existing control MCP tools and check the owning instance and project.

Continue with the returned `next_offset` on the same reference and Pointer. Pages expose a fixed content version and selected-text hash; dynamic responses retain their original snapshot even while execution progresses. `limit` defaults to 16,384 and accepts 1..65,536 Unicode code points, and a Pointer is at most 512 characters. To observe newer state, issue a new read-only query. An unavailable old version must not be recovered by repeating a write.

`projects.delete` is the confirmed permanent project revocation operation: exact name confirmation and a stable key revoke work and remove all owned records, unresolved usage and graph checkpoints. Former ledger or execution status does not veto deletion. Reuse the original key after an interrupted cleanup. Source files, backups and other projects remain; external effects already issued are not rolled back.

Use `sessions.set_archived` or `agents.set_archived` with `archived=true` to archive and `false` to restore. List the matching Trash page with `archived=true`. Only archived entries can be permanently retired with `sessions.delete` or `agents.remove`. Supply the current `project_id`, object ID and, for Agents, `expected_revision`. Resolve pending work before deletion. `instances.remove` deletes a single idle instance directly. Each permanent operation deletes its managed workspaces, including archived files. Project deletion also deletes owned workflow and application workspaces.

Use `mcp.remove` or `skills.remove` for those registrations. Existing configuration references and original source files remain. Discover each action through `platform_guide` and use `platform_call` to execute it.

Desktop Setup includes the complete native plugin resources for both clients. Local runtime paths and connection selections are written only into the installed copies, never the reusable package.

`MCPServer.expose_to_controller` controls new external Agent calls for every client; Agent grants and caller-owned receipt reads retain their existing behavior. Earlier stored settings use a retired client-specific key. Its [settings transition](migration/README.md#controller-settings) is part of the current [offline upgrade to schema 20](migration/README.md#peer-collaboration-in-500). Stop the Host and inspect older state before applying the upgrade.

Business MCP services are separate from platform control. Save a service with named secret references, discover its tools, then bind selected upstream names in `tools.mcp`. Discovery does not execute business work. Current project, service, Agent and Run grants are checked at invocation and replay. Consumer-scoped sessions are the default; explicit shared sessions share upstream conversational state.

For a controller's explicit tool trial use `mcp.call` and retain its original key. Read `mcp.call_result`; request cancellation with `mcp.cancel_call`. An unknown external outcome requires evidence through `mcp.confirm_call`; confirmation does not resend the invocation. See the [SDK](sdk.md) and [MCP module](mcp/README.md).

## Workspace configuration files

Workspace files use the shared `configuration` area: `render` produces a `[workspace]` TOML document and `parse` validates it into Workspace or ProjectWorkspace values. Both are read-only conversion operations; use `agents.save` or `projects.update` with the current revision to apply the result. `projects.update` accepts an explicit `folder` binding without moving files. Discover the exact current schema before calling these additions; no separate MCP-specific configuration semantics apply.

## External collaboration

External Agent products participate as peer chat members while keeping management authorization separate. Explicitly join with `members.join`, discover targets with `members.list`, read the current conversation's durable directed inbox with `members.inbox`, acknowledge with `members.mark_read`, and leave with `members.leave`. Send external member IDs in `external_mentions`. Write user-facing replies directly in chat without a user mention. Existing internal recipient fields retain their meaning. SDK, HTTP and the two control MCP tools share these operations and receipts. See [external chat members](collaboration.md#external-chat-members) for scope, reconnect, pagination and read semantics.

A registered identity persists in the OEA home directory. Keep the current login or reuse an idle account. Register a new identity only when no free account exists. Subagents follow the same rule. The active directory includes online and offline participants. Departed members keep their history and disappear from `members.list`. Address remote participants by their group member ID, even if they have no local registration number. See the [registered identity contract](collaboration.md#registered-external-identities).

When a signed-in group member has unread mentions, `platform_call` includes `unread_mentions` alongside its normal result, including a large-result reference. It gives the total `count` and up to three `recent` entries with `project_id`, `session_id`, `board_id`, `position` and `sender`. No message text is included. The field disappears when there are no unread mentions. Use `members.inbox` for the messages. Reading does not acknowledge them. Reply with `reply_to` to acknowledge just that delivery or use `members.mark_read` through a delivered position.

An offline delivery returns `queued_offline`. A new mention after the recipient leaves produces `NOT_DELIVERED`. A managed conversation can wait for its current turn to finish (`WAKE_PENDING`). When the original window controls the conversation, the inbox retains the request (`WAKE_EXTERNAL`). An uncertain send remains `WAKE_UNCONFIRMED`. Check the original receipt before taking further action. A changed login never redirects the request.

[Cross-device conversations](api.md#cross-device-conversations) use the same two MCP tools with a restricted route. The running computer supplies the provider identity and forwards only authorized group operations, shared attachment reads and result pages.
