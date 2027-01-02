# API and transports

External application backends use the separately authenticated [OAP 1.0
interface](applications/README.md) at `/api/oap/v1`. The platform control
operations below use protocol 9.0 and do not expose application business
records. OAP provides fixed business actions, without arbitrary control-operation
forwarding.

All operations are registered by the shared application service. Discover a current operation with `platform_guide` or the registry; use its typed parameters and error contract. The [interface module](interfaces/README.md) documents the CLI, client, control MCP and registry. The [module index](modules.md) links each domain's interface.

`instances.directory` accepts an optional `session_id` alongside `project_id` and `agent_id`. The shared service validates the session's project and filters each page on the server. The overview always supplies its selected session; omitting the field retains explicit project-wide supervision. Application instances remain excluded.

```python
from oea import PlatformClient

async def status(data_dir):
    async with PlatformClient.from_data_dir(data_dir) as client:
        return await client.call("host.status", {})
```

The local HTTP gateway serves `/api/protocol`, `/api/rpc`, authenticated events and source-owned artifact downloads. Protocol version is `9.0`; an RPC request includes `protocol_version`, `operation`, `params`, and `request_id`. The response carries a result or structured error. Programmatic clients use the data directory's private token. `POST /api/browser-login` requires management authentication and issues a single-use 60-second ticket. `POST /api/browser-login/redeem` exchanges that ticket for a local HttpOnly cookie. `PlatformClient.browser_url()` and `oea open` handle this flow without putting the control credential in a URL. The public homepage supplies no credential or cookie. Only loopback and same-origin requests are accepted.

The [Android workbench](../mobile/README.md) uses [direct-link protocol 4](mobile.md) on a single bidirectional iroh QUIC stream. The [browser management routes](web/README.md#management-interface-adapters) handle pairing and revocation on loopback. The mobile link accepts only its explicit operations and never exposes `/api/rpc` or OAP.

```sh
oea --version
oea schema agent
oea request host.status
oea mcp
oea migrate --source OLD_STATE_DIRECTORY
```

A request ID correlates transport messages. A domain idempotency key identifies one intended action; retain it when recovering a lost response. Lists are paginated. Large control results use `result_ref` and bounded `results.read`; a reference read never replays a mutation. Current project, consumer and source-version checks remain in force.

See [SDK](sdk.md), [MCP](mcp.md), [workflows](workflows.md), and [migration](migration/README.md) for domain examples.

Authenticated workbench requests under `/api/ui` provide local system pickers, import previews, client configuration, model-list retrieval and application connection summaries. These browser adapters reuse the domain services; they do not expose arbitrary platform control through OAP. Application credentials cannot use these management routes. Browser uploads and saved exports use file handles when supported; references to original host paths use the Host's native picker. See the [web module](web/README.md) for the adapter boundaries.

`results.read` defaults to 16,384 characters and accepts `limit` 1..65,536, `offset` 0..2^63-1 and a JSON Pointer of at most 512 characters. Pages identify an immutable `content_version`, the selected JSON text's `content_sha256`, `characters` and `page_limit`. Offsets count Unicode code points. Dynamic responses use saved snapshots; configuration references retain revision checks. An offset beyond the selected text is invalid. Old dynamic references without a content version fail explicitly.

Validation errors expose at most five safe field paths and constraint types without echoing submitted values. Run and workflow resume operations share optional `execution_limits.max_steps` (1..100000), retain the original budget and include the requested adjustment in their idempotency intent.

`runs.response` reads a specific model response without dispatching work. Its first page selects the latest main-model attempt unless `action_id` and `attempt_id` are supplied. Continue using those identities, `version` and `next_offset`; pages default to 16,384 Unicode code points with a maximum of 65,536. Live versions are bounded process-local snapshots. A missing live version fails explicitly; after a host restart, `unsaved_gap` distinguishes unavailable transient text from a retained receipt. A new read may select the original attempt's saved response.

`artifacts.candidates` reads file observations from successful patch receipts or, when explicitly selected, the run's output directory. `artifacts.candidate` reads an immutable observation and can verify its current source. Neither operation publishes files, accepts delivery, or starts a model run. See the [artifact boundary](artifacts/README.md) for pagination and live-source limits.

`RunSpec.display` accepts optional `title`, `stage` and `item_label` strings of at most 120 characters. They are display metadata, not instructions or acceptance facts, and do not change the work's idempotency identity; a reused key retains its original display metadata. Workflow Agent nodes set them from node titles and IDs; map nodes can resolve an explicit `item_label` template. Run IDs and original receipts remain available in details.

Reply requests use control protocol 9.0: inputs.list/get/reply supervises original requests. inputs.list/get includes the current reader's unread state; inputs.mark_read acknowledges a displayed request without answering or resuming it. wait_for_input explicitly selects human or agent mode; sender provenance and direct-human eligibility are enforced by the host, including program and custom-graph suspensions. See [reply semantics](collaboration.md#reply-requests-and-tool-choice).

## External collaboration

The authenticated protocol-9 handshake at GET /api/protocol includes `agent_providers` with the enabled provider IDs, names and `thread_metadata` paths. The SDK accepts `provider_thread_id` in PlatformClient.call as optional transport metadata and sends it on the RPC envelope. The control MCP obtains this value from the native client's tool context. It is never a model argument to `platform_call` or an operation parameter. A thread identity grants no management privileges. The worker protocol is [Agent Provider v2](plugins/agent-providers.md).

The authenticated desktop workbench calls provider.home with project_id and session_id to read enabled products and the current group's thread summaries. Each thread exposes its product, exact native id, managed origin and current login separately. Closing a desktop tab only disposes its UI subscription. Controls, configuration, approvals, sign-out and history use the existing conversation operations and login checks.

### Shared project conversations

Manage OEA Agents on the project computer. Read `peers.sharing` there, then call
`peers.set_sharing` with `project_id`, `visibility`, `share_scope`, `peer_ids`,
`approval_required` and the current `expected_revision`. The optional
`agent_access` array replaces the per-Agent selection. For example,
`[{"agent_id":"reviewer","allow_chat":false,"allow_mentions":true}]`
allows group mentions of an existing reviewer without opening its private chats.
An empty array clears all grants. See [project access](peer/README.md#project-and-tool-access).

Collaborators call `peers.request` with `peer_id`, `operation` and `params`.
Supply a stable 32-character lowercase hexadecimal `idempotency_key` for each write.
Select an Agent with `agents.list`, then use `instance.create` with `project_id`,
`session_id`, `agent_id` and an optional `name`. Send a message with `runs.submit`
using the same project and session, the new `instance_id`, `text` and optional
`image_ids`. Remote requests do not accept model overrides, Agent definitions or
arbitrary Run options. Group members use `members.list` and `messages.send`.
Only the project host can manage definitions, even when change approval is off.

### Cross-device conversations

Provider sharing starts private. The running computer controls sharing independently for each provider through `peers.set_provider_sharing`. The same-computer shared project route supports the bundled Codex, Antigravity and Claude Code adapters and the optional [DeepSeek Harness and Hermes 2.3.0 adapters](../integrations/README.md#conversation-providers). Use `peers.list` and its `supported_providers` field to check the current installation. Other adapters remain local. See [peer collaboration](peer/README.md) for device pairing and project access.

- On the program computer, [`peers.provider_compatibility`](peer/compatibility.md#control-operation) checks saved bindings against a proposed client build or plugin replacement without opening a conversation.
- For a local project, check `peers.catalog.providers` for `workspace_protocol=1` and `available=true`. Check `targets` and `disabled` against the required features. Opening a conversation checks the build and execution routes. The native client handles authentication. When it reports a stable identity, the adapter or Host checks that identity on resume. The binding pins the advertised `adapter_revision`. Changing the registration invalidates that binding even when the product name stays the same. See [compatible main conversations](releases/5.2.4.md#compatible-main-conversations). Call `peers.project_provider` with `peer_id`, `provider_id`, `project_id`, `session_id` and a stable 32-character lowercase hexadecimal `idempotency_key`. The project can remain private. Use `peers.provider_action` with `join` or `leave` to change membership. Resubmit a `send` operation with the original key and unchanged parameters to check a lost delivery. The receipt confirms submission only. A missing confirmation yields `UNCERTAIN`. Reusing a key with changed input yields `IDEMPOTENCY_CONFLICT`.
- Read `peers.provider_workspace(project_id)` locally. The optional `workspace` object selects `write`, `network`, `commands` and lists of `plugins`, `mcp_servers`, `skills` and `required` IDs. Grants default to off. With commands enabled, the project can supply compiler and SDK paths through its development environment. Grant access to any required SDK folders in the project settings. The sandbox keeps a private home and temporary directory. Selected components must be available at creation. Revoking an optional component removes its capabilities and cancels pending confirmations for withdrawn services. Missing required components prevent the next submission. An explicitly required Skill contributes its pinned instructions at session startup and restoration. Optional Skill bodies and reference files load on demand. A restored worker fetches the current authorized tool catalog from the project computer. Large catalogs use bounded frames. Unavailable services are excluded without renaming surviving tools.
- `peers.set_provider_sharing` accepts `allow_settings` (default false). Use `peers.provider_action` with `controls` for native options and their revision. Use `configure` with `params={"expected_revision": 1, "changes": {"model": null}}` and an intent key to restore an available native default. Use the returned effective values and refresh on revision conflict. The two computers check the effective write and review policy before starting a private turn or group mention. A policy mismatch returns `REVISION_CONFLICT` for private submissions and leaves the original message unsent. Fetch the effective settings before retrying the same unmodified intent. A repeated, accepted submission only reads its delivery receipt.
- To start a conversation in a shared project on the provider's computer, use `peers.request` with `operation="provider.new"` and the project, session and provider IDs in `params`. It opens privately by default. Use `provider.join` or `provider.leave` with its `dir_token` and an intent key. Project approval applies. Read the original receipt with the original key after the decision. A pending decision does not authorize a new attempt.
- `peers.projected_providers` lists links in one project and group. Use `peers.provider_action` with the returned `link_id`, `action` and `params`. Supported actions are `controls`, `configure`, `join`, `leave`, `history`, `children`, `child_history`, `send`, `stop`, `answer`, `logout`, `resume` and `delete`. Supply a separate stable key for each mutation. Logout retains files. Explicit deletion removes the link and queues remote cleanup if the other computer is offline.
- A provider’s published files appear in `artifacts.list` for the project session that authorized the work. The optional `provider_name` identifies their source for display and search. The source label does not grant access. Use `artifacts.get` for metadata, `artifacts.read` for text, or `PlatformClient.download_artifact` for verified downloads. A retained file with ownership information alone has unknown source completeness.
- The owner uses `peers.hosted_providers`, `peers.provider_decide` and `peers.provider_wake_policy` to review local approvals and limit who can wake a conversation. An owner phone with unrestricted project access may see and resolve local security prompts. A restricted phone or collaborator cannot. A repeated decision returns its original result. A competing decision with a different choice conflicts. Only non-secret business questions from the native user-input channel can be answered by collaborators. A provider's control MCP connection can read and post to its authorized group, read attachments shared there and page its own results. The route expires with the worker.

External Agent products participate as peer chat members while keeping management authorization separate. Explicitly join with `members.join`, discover targets with `members.list`, read the current conversation's durable directed inbox with `members.inbox`, acknowledge with `members.mark_read`, and leave with `members.leave`. Send external member IDs in `external_mentions`. A directed request can wake an exact signed-in provider conversation. Use `notify_only=true` for delivery alone. A later `WAKE_UNCONFIRMED` issue leaves the original delivery intact. Write user-facing replies directly in chat without a user mention. Existing internal recipient fields retain their meaning. SDK, HTTP and the two control MCP tools share these operations and receipts. See [external chat members](collaboration.md#external-chat-members) for scope, reconnect, pagination and read semantics.

External identities use persistent registration numbers in the .oea environment: reuse an existing free account first, and register only when existing numbers are occupied. Subagents follow the same rule. Chat history lists one member per account, retains departed members as disabled “left” entries, and never uses conversation hashes as labels. Users read chat directly without being mention recipients. See the [registered identity contract](collaboration.md#registered-external-identities).

Programmatic external identity operations supply bounded `X-OEA-Consumer-ID` and `X-OEA-Connection-ID` metadata. The SDK and MCP manage the connection ID; a stable consumer ID identifies the conversation. These routing fields do not replace Host authentication. Closing a connection releases only its login ownership, while group membership and pending deliveries persist.

### Usage center

Use [usage.summary, usage.settings and usage.configure](budgets/README.md#usage-center) through the shared operation registry.

### Review and continue a projected thread

- `projects.git_review(project_id)` lists visible Git changes. Supply both `section` and `path` from an entry for a single unified patch. Sections are `staged`, `unstaged` and `untracked`. Respect the returned state and truncation flag. The operation never writes to the repository.
- On the project host, `peers.provider_workspace(project_id, link_id)` includes the selection, unavailable or changed components and an opaque `workspace_revision`. Submit `peers.provider_action` with `action=update_workspace`, the link ID, a fresh idempotency key and `params` containing `expected_revision` and `workspace`. Provide the complete selection in `plugins`, `mcp_servers`, `skills` and `required`. Re-read a conflict before saving. New tools apply next turn.
- On another authorized computer, call `peers.request` with `provider.conversations` for the shared project and session. Existing projections are in `handoffs`. Use the [handoff operations](peer/README.md#conversation-control) to continue. The project owner can call `peers.reclaim_provider(link_id)` locally.
