# Agent Provider v2

[中文开发指南与通用模板](agent-providers.zh-CN.md) · [Installable example](../../examples/provider-example-chat/)

For complete client and provider sources, see the [DeepSeek Harness, Hermes Agent and Claude Code integrations](../../integrations/README.md).

An Agent Provider connects a product’s native conversations to OEA group chat and Android. Install the package through **Plugins** on the computer or call `plugins.install` with its directory or ZIP and an idempotency key. OEA reads the manifest for discovery. The first conversation operation starts a separate Python worker for the provider and project directory. Install trusted packages only. The worker runs under the desktop user’s OS account, outside the execution Agent sandbox.

The Host checks project access, the current conversation route and plugin revision. Group delivery also requires active membership and a matching login for wake-up. It records the message before requesting work and rechecks the login after the plugin prepares a writer. The plugin speaks its product’s native protocol and owns its process, turns, approvals and event translation. Only the Agent decides whether to use OEA tools to reply to the group.

## Package layout

Ship `logo.png`, `plugin.json` and `provider.py` at the package root. The plugin name is `provider-` followed by the stable product ID. Place optional Python helpers in `adapter/` and use relative imports. Portable export includes these Python files and the provider declaration.

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  "name": "provider-example",
  "version": "1.0.0",
  "description": "Example conversations",
  "extensions": {
    "org.oea": {
      "agent_provider": {
        "protocol": 2,
        "native_id": "thread_id",
        "logo": "logo.png",
        "presentation": "workspace",
        "id": "example",
        "name": "Example",
        "executable": "example",
        "thread_metadata": [["threadId"], ["example", "conversationId"]],
        "capabilities": ["controls", "stop", "approve"]
      }
    }
  }
}
```

`executable` is optional for adapters without a local CLI. Supply a binary name, without arguments or a path. OEA resolves native executables using absolute PATH entries. `home_tool` adds the product’s tools directory under the OEA user root. `windows_npm` can specify a relative npm package directory pattern for a native Windows executable. The adapter selects its own subcommands. On Windows the bundled Codex provider checks the installed desktop app first and can fall back to a standalone CLI. DeepSeek Harness checks the Windows desktop runtime or an absolute `dsh` executable on Linux. A readable history does not establish write access. If an installed client cannot decode the history, report the error and preserve the conversation.

For desktop logins the OEA control MCP client reads the advertised `thread_metadata` paths in order, using the first nonempty native ID in the client-supplied tool metadata. Paths consist of literal keys. The integration identifies itself with the provider ID or display name. Restart that MCP connection after installing or replacing a provider to refresh its catalog. Without a native ID, a delivery stays in the inbox. Never guess a conversation from a consumer name, title or recent activity.

The workbench retains a per-group directory of exact native IDs across sign-outs. When reopening a conversation created by the adapter, the Host calls `resume(thread_id)`, which defaults to `resolve(thread_id)`. Return the same ID and check the project directory. An external client binding still requires `resolve`. Only active bindings can receive group mentions.

### Mentions during an active turn

OEA 5.1.1 checks the original login and calls `prepare(thread_id)` **before** passing a message to the native conversation. If the writer can steer its turn, it can accept the request immediately. Otherwise the adapter reports what it knows about that exact writer.

| Evidence before sending | Adapter error | Group receipt and next step |
| --- | --- | --- |
| The managed writer is temporarily busy and will emit an idle event | `PROVIDER_BUSY` | `WAKE_PENDING` keeps mentions in order. History, approvals and stop remain available. |
| Another window controls the writer and this request has not been sent | `PROVIDER_EXTERNAL_CONTROL` | `WAKE_EXTERNAL` leaves the message in the member’s inbox and ends the wait. |
| The connection failed, the binding changed or the outcome cannot be proved | Preserve the original error | `WAKE_UNCONFIRMED` requires checking the receipt and native client. Never resubmit automatically. |

Codex checks the native writer and direct-input status. Antigravity, DeepSeek Harness and Hermes can report a writer conflict during ACP session attachment. Claude Code checks its isolated session initialization. An explicit conflicting writer is different from a login error, an unsupported operation or a timeout. Errors after submission cannot be classified as a pre-send conflict.

A signed-in group member can receive an optional `unread_mentions` summary on `platform_call`. The summary contains no message bodies. Neither `messages.list` nor `members.inbox` marks a delivery read. A public reply using `reply_to` acknowledges only the original delivery. `members.mark_read` acknowledges this member’s deliveries in the selected group through the supplied position. Either acknowledgement ends the corresponding unsent wait. In-flight work continues.

Account selection and sign-out are Host operations. An active thread opens with its existing login. New and resumed private threads need no group registration. The user can join the current group later. On sign-out during a running turn, keep reporting the current state in `resolve` and emit a `provider` change when the turn ends so the Host can close an isolated worker. No new adapter method is required.

## Native identity and presentation

New installs and upgrades require v2. Previously registered v1 providers can still run. Choose `thread_id`, `conversation_id` or `session_id` as the `native_id` field. Return the genuine native ID under that field for `new`, `resolve`, `resume`, `prepare` and `history`. Use 1–256 printable characters without surrounding whitespace. The Host rejects a mismatched ID and exposes the verified value as `id` to the workbench. Set `native_id_field` on `CLIProvider` subclasses. A registration number or a user-supplied tool argument cannot identify a native session.

Keep `logo.png` within 256 KiB and 1024 pixels per dimension. Include `LOGO-LICENSE.txt` for attribution. The workbench serves only the enabled revision's local image. Optional presentation values are workspace, editor, terminal, canvas and classic. Each selects a Host-owned layout. No plugin script or stylesheet runs in the browser.

Desktop and Android match avatars to the registered product. Keep the native ID and message content intact during wake-up and history reads. For a recognized OEA group request, the Host returns the original body in `text` and sender details in `group_mention` on the history item. These [display fields](../mobile.md#conversation-presentation) grant no permissions.

## Python interface

Export a class named `Provider` derived from [AgentProvider](../../src/oea/plugins/providers/api.py). OEA passes `project`, `provider`, `directory`, `executable` and an async `emit` callback by keyword. The worker sets `self.commands` from the Host grant before each request. Respect this grant when offering modes and starting work.

The Host starts the worker with its own interpreter using `python -I -B`. Isolated mode ignores Python environment variables such as `PYTHONPATH` and excludes the user site and current directory from the default import path. Bytecode cache writes are disabled. The worker loads the SDK and plugin entry point explicitly. Use relative imports for packaged helpers and make external dependencies available in the Host Python environment.

Reserve stdout for the JSONL protocol. The [transport](../../src/oea/plugins/providers/transport.py) redirects stderr to `DEVNULL`, so diagnostics written there are discarded. Raise `oea.RuntimeFault` with an error code and a safe message for the caller. Omit credentials, private conversations and tracebacks.

| Async method | Contract |
| --- | --- |
| `new(context_window=None)` | Create one native conversation in `self.directory` and return a summary with the declared native ID and `state`. |
| `resolve(thread_id)` | Verify this ID belongs to the exact project directory. Return its summary. A true `empty` flag allows replacement of an empty mobile thread for window selection. |
| `resume(thread_id, *, launch_mode=None)` | Reopen the original conversation. The default calls `resolve(thread_id)` for standard sessions and rejects isolated modes. Report unavailable history without creating a replacement. |
| `prepare(thread_id)` | Acquire the exact writer without receiving the message body. The default calls `resolve`. Reject busy or inaccessible conversations unless the current turn can be steered. |
| `send(thread_id, text)` | Submit a private turn to the prepared conversation. Return its state. |
| `wake(thread_id, message)` | Process a directed mention. The message includes `id`, `board_id`, `project_id`, `session_id`, `content`, `reply_to`, `sender`, `recipient_registration_no` and `consumer_id` for a locally registered participant. A projected participant may have no local registration number. Return the actual turn state. Never create a replacement thread or publish a private response automatically. |
| `history(thread_id, cursor=None)` | Return the declared native ID, `state`, `items` and optional `cursor`. Each item includes `id`, `role` and public `text`. Use a stable cursor for older items. |
| `close()` | Close owned client processes, pending approvals and transport resources on worker shutdown. |

The [Codex](../../integrations/codex/provider/provider.py) and [Antigravity](../../integrations/antigravity/provider/provider.py) adapters share the [CLI implementation](../../src/oea/plugins/providers/cli.py) of this interface. The [standalone plugin test](../../tests/test_provider_plugins.py) demonstrates a minimal implementation with no vendor dependencies.

### Child conversations

Declare the optional `children` capability only when the adapter can verify native parentage. Use `provider.children` with the already selected group and thread, optional `parent_id` for a descendant and optional `cursor`. The result contains `items` with `id`, `parent_id`, `title`, `state` and a page cursor. Call `provider.child_history` with the same selection and `child_id` for a read-only page. Neither operation binds an account or attaches a new writer.

The bundled Codex adapter uses [app-server thread metadata and paged turns](https://developers.openai.com/codex/app-server/). It checks the selected thread, the full native parent chain and the working directory before reading child turns. A fork or another conversation in the same directory does not qualify. Parent activities expose `child_ids`. Child events invalidate the parent view. A projected view contains navigation and explicit final answers only. Commands, drafts, private input and approval requests remain on the running computer.

Antigravity, DeepSeek Harness and Hermes use [ACP subagent announcements](https://agentclientprotocol.com/protocol/v1/subagents). The client declares support during initialization and waits for a `subagent_update` on an authorized parent before showing an entry. Each descendant must stay inside the parent's permitted directory, including any additional directories. An agent that does not report child sessions produces an empty list. A remote reader sees child status, nested navigation and messages explicitly directed back to the immediate parent. Running children can therefore have an empty conversation view.

### Other optional features

In projected sessions the Host fixes the worker directory and permission ceiling. The CLI adapter does not accept a remote launch mode or configuration change. [ACP slash commands](https://agentclientprotocol.com/protocol/v1/slash-commands) advertised by a client for changing session settings, permissions or logins are also restricted at the prompt boundary. Plain messages, file paths and Markdown remain text. The running computer handles permission requests. Only [session-level input forms](https://agentclientprotocol.com/protocol/v1/elicitation) can request a business answer from a collaborator.

Declare optional capabilities only when implemented. `controls` exposes `controls(thread_id)` and `configure(thread_id, option, value)`. `context_window` adds a numeric window setting. `stop` exposes `stop(thread_id)`. `approve` exposes `approve(thread_id, request_id, allow, session, answers)`. Use the [mobile operation and event shapes](../mobile.md#provider-operations). Send a snapshot invalidation with `await self.emit({"kind": "provider", "thread_id": thread_id})`. Streaming events use `provider.delta`, `provider.activity` and `provider.controls`. OEA supplies the project, group and product identity.

### Optional usage events

Emit `kind="provider.usage"` with a `thread_id`, a stable `record` identifying the measurement, `model`, `billing` (`api`, `subscription` or `unknown`) and a `usage` object. Include reported `input_tokens`, `output_tokens` and `cached_input_tokens`. For session cost alone, send an empty `usage` with top-level `amount` and `currency`. Quota windows can arrive separately in `limits`, keyed by window name with `usedPercent`, `windowDurationMins` and optional `resetsAt` in Unix seconds. Omit unknown metrics, account names, credentials, paths and conversation content. See [usage accounting](../budgets/README.md#usage-center).

### Image input and device dictation

Declare `images` in `capabilities` when both `send(thread_id, text, images=())` and `wake(thread_id, message, images=())` accept images. A private image-only message may have empty text. Each object has an `artifact_id`, `mime_type` and raw Base64 `data`. The Host checks the session uploads, content, hashes and login before forwarding up to four images, at most 5 MiB and 20 megapixels each. Translate them into native input blocks. Return only the original `image_ids` on user history items for preview. Keep binary payloads out of history and events. Calls without images retain the original signature.

Desktop and Android use the same provider catalog. Android performs dictation on the device before submission. Providers receive only the edited text and selected images.

## Isolated launch modes

For clients requiring an exclusive process on every new conversation, set `isolated: true` in `agent_provider`. This option conveys no command grant. The [Claude Code adapter](../../integrations/claude-code/provider/provider.py) uses a dedicated [stream-json](https://code.claude.com/docs/en/cli-reference) session with a specific UUID and validates the native events. It does not import unrelated terminal sessions.

Declare optional `launch_modes` under `agent_provider`. Each entry supplies a unique `id`, a `name` and a `description`. Accept the optional keyword `launch_mode` on `new` and `resume`. Users select a mode at creation. When they reopen the conversation, the Host checks the current declaration and command grant before passing the saved mode to a dedicated worker. Verify the original native ID and project directory. Reject an unsupported mode. Standard conversations receive no mode argument.

The Host saves confirmed model, effort, window, permission and approval-policy selections for the exact conversation. On reopening, it applies them through `configure` under current permissions. Return the effective value and available choices. Unavailable settings appear in the existing controls notice. Sign-ins and individual approvals expire with their original session.

The plugin owns the native startup arguments and the approval policy. Permission choices may include `description` and `elevated`. Keep implementation modules in the package’s `adapter/` directory and use relative imports. Only bundled declarations may specify client installation profiles.

## Changes and recovery

Enable, update or remove providers through the normal plugin operations. Disabling or replacing a provider invalidates its routes and closes its workers. Rejoin the chat to establish a fresh binding. The OEA plugin installed inside a third-party client supplies the control MCP and Skills. Installing that client integration alone does not register a new provider on the Host.

A delivered group request can carry `WAKE_UNCONFIRMED` if the adapter lost its writer or the login changed. Check the original receipt and native session before issuing new work. Replaying a saved message does not repeat the provider call.
