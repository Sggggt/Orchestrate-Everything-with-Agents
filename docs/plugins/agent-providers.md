# Agent Provider v2

| Goal | Start here |
| --- | --- |
| Try desktop chat, Android or group mentions | [Install the templates](#install-the-templates) · [Package layout](#package-layout) · [Native identity](#native-identity-and-presentation) |
| Adapt an existing product | [Python interface](#python-interface) · [Mentions](#mentions-during-an-active-turn) · [History and events](#history-and-events) |
| Add settings, pictures, forms, stop or read-only child views | [All six capabilities](#optional-capabilities) · [Launch modes](#isolated-launch-modes) |
| Troubleshoot an upgrade | [Changes and recovery](#changes-and-recovery) · [Project workspaces](#project-workspaces) |
| Give OEA Agents tools or instructions | [Build an MCP and Skill plugin](packages.md) |

[中文开发指南与通用模板](agent-providers.zh-CN.md) · [Installable example](../../examples/provider-example-chat/)

For complete client and provider sources, see the [DeepSeek Harness, Hermes Agent and Claude Code integrations](../../integrations/README.md).

An Agent Provider connects a product’s native conversations to OEA group chat and Android. Install the package through **Plugins** on the computer or call `plugins.install` with its directory or ZIP and an idempotency key. OEA reads the manifest for discovery. The first conversation operation starts a separate Python worker for the provider and project directory. Install trusted packages only. The worker runs under the desktop user’s OS account, outside the execution Agent sandbox.

The Host checks project access, the current conversation route and plugin revision. Group delivery also requires active membership and a matching login for wake-up. It records the message before requesting work and rechecks the login after the plugin prepares a writer. The plugin speaks its product’s native protocol and owns its process, turns, approvals and event translation. Only the Agent decides whether to use OEA tools to reply to the group.

## Install the templates

Both examples work locally without credentials or a model. Their conversations exist in the Python worker only. Once it closes, the directory entry can remain, but the example cannot resume that thread. A production adapter needs its client's durable identity and history.

1. Start OEA 5.2.4 and choose an ordinary project with a local folder and an unarchived group. Android is optional. To use it, [connect and grant project access](../../mobile/README.md).
2. On the desktop select **Build → Plugins → Installed → Add plugin**. Choose the folder containing `plugin.json` for [Example Chat](../../examples/provider-example-chat/) or [Text Review](../../examples/provider-text-review/). Check the preview, install and confirm the plugin is enabled.
3. Open **External agents** in the group and create an Example Chat conversation. Send text privately and look for `[demo] private`. Join the group with a free registration. Choose its recipient from the group `@` menu and request work. Look for `[demo] group mention` in the same private thread. **Notify only** should deliver without another echo. Leaving the group releases that route. The example never posts private output to the group.
4. Open Text Review. Select **Detailed**, send two lines, select **Lines** and submit. Expect `lines: 2`. Open the read-only child from its activity. Send just an image and select **Characters** to see the byte count. Stop the next review while waiting for its question. The previous question should expire. Set the window to `256` and send 300 identical characters. The counter measures only the last 256.

The [Text Review implementation](../../examples/provider-text-review/provider.py) simulates a native product with a deterministic counter. It treats one Unicode code point as one example token. Replace its measurements, child records and stop handling with real client observations. The [minimal example](../../examples/provider-example-chat/provider.py) shows just the core methods.

To package Example Chat, run these commands inside a copy of its folder.

```shell
python -B -m zipfile -c ../provider-example-chat.zip plugin.json provider.py logo.png LOGO-LICENSE.txt
python -B -m zipfile -l ../provider-example-chat.zip
```

Alternatively, run this script from the copied folder using an OEA SDK environment and an existing test Host. Keep the script outside the package. Preserve the same caller and key for a retry of this installation.

```python
import asyncio
from pathlib import Path

from oea import PlatformClient


async def install():
    async with PlatformClient.from_data_dir(consumer_id="example-chat-installer") as client:
        result = await client.call("plugins.install", {
            "source": str(Path.cwd().resolve()),
            "idempotency_key": "install-provider-example-chat-2.0.0",
        })
        print(result["id"], result["enabled"], result["revision"])


asyncio.run(install())
```

## Package layout

Ship `logo.png`, `plugin.json` and `provider.py` at the package root. The plugin name is `provider-` followed by the stable product ID. Place optional Python helpers in `adapter/` and use relative imports. Portable export includes these Python files and the provider declaration. An unmodified, trusted optional provider without project components retains its original package files on export. A receiving Host independently checks its own catalog before permitting remote work.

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

### Manifest reference

The [package manifest](packages.md#manifest) carries `extensions.org.oea.agent_provider`. The [parser](../../src/oea/plugins/providers/catalog.py) rejects unknown provider fields. The combined package name must also satisfy the package naming rules.

| Field | Meaning |
| --- | --- |
| `protocol`, `id`, `name` | Use integer `2`, a stable product ID of 1–54 lowercase ASCII letters, digits, dots or hyphens starting with a letter or digit, and a 1–60 character display name. Letters, digits, underscores, internal spaces, periods, plus and hyphens are allowed in the display name. Avoid collisions with another name or ID regardless of case. |
| `native_id`, `logo`, `presentation` | Return the exact field declared in `native_id`. Use `logo.png`. The optional style defaults to `workspace`. See [identity and presentation](#native-identity-and-presentation). |
| `thread_metadata` | Up to eight ordered paths with 1–4 literal keys of 1–128 characters each. Omit for provider-created sessions only. |
| `executable`, `home_tool`, `windows_npm` | Optional binary resolution, OEA user tools directory and relative Windows npm location. Omit the `.exe` suffix. Avoid empty path parts, `.`, `..` and `**`. |
| `capabilities` | Only the [six optional capabilities](#optional-capabilities) are valid. An empty list still allows private and group turns. |
| `isolated`, `launch_modes` | Optional dedicated process flag and list of user-selectable [startup modes](#isolated-launch-modes). Defaults are false and empty. |
| `workspace` | Reserved for [verified project workspaces](#project-workspaces). Omit for an ordinary local plugin. |

For instance, these tool-call metadata and manifest fragments identify the same conversation.

```json
{"_meta": {"example": {"conversationId": "native-thread-42"}}}
```

```json
{"thread_metadata": [["example", "conversationId"], ["threadId"]]}
```

Paths start inside `_meta`. A key containing a dot or slash stays in one segment. The client identifies the product through `OEA_CLIENT_PRODUCT` or `clientInfo.name`. An external login needs the [control MCP](../mcp.md) and `members.join` for the correct project and group. Keep `consumer_id` stable for that conversation. The sender selects the group member ID from `members.list` and supplies `external_mentions`. A quoted message, broadcast, plain-text mention, `notify_only=true` or replay of a saved message does not start another turn.

### Mentions during an active turn

OEA checks the original login and calls `prepare(thread_id)` **before** passing a message to the native conversation. If the writer can steer its turn, it can accept the request immediately. Otherwise the adapter reports what it knows about that exact writer.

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
| `new(context_window=None, *, launch_mode=None)` | Create one native conversation in `self.directory` and return a summary with the declared native ID and `state`. Omit the keyword if there are no launch modes. |
| `resolve(thread_id)` | Verify this ID belongs to the exact project directory. Return its summary. A true `empty` flag allows replacement of an empty mobile thread for window selection. |
| `resume(thread_id, *, launch_mode=None)` | Reopen the original conversation. The default calls `resolve(thread_id)` for standard sessions and rejects isolated modes. Report unavailable history without creating a replacement. |
| `prepare(thread_id)` | Acquire the exact writer without receiving the message body. The default calls `resolve`. Reject busy or inaccessible conversations unless the current turn can be steered. |
| `send(thread_id, text)` | Submit a private turn to the prepared conversation. Return its state. |
| `wake(thread_id, message)` | Process a directed mention. The message includes `id`, `board_id`, `project_id`, `session_id`, `content`, `reply_to`, `sender`, `recipient_registration_no` and `consumer_id` for a locally registered participant. A projected participant may have no local registration number. Return the actual turn state. Never create a replacement thread or publish a private response automatically. |
| `history(thread_id, cursor=None)` | Return the declared native ID, `state`, `items` and optional `cursor`. Each item includes `id`, `role` and public `text`. Use a stable cursor for older items. |
| `close()` | Close owned client processes, pending approvals and transport resources on worker shutdown. |

The [Codex](../../integrations/codex/provider/provider.py) and [Antigravity](../../integrations/antigravity/provider/provider.py) adapters share the [CLI implementation](../../src/oea/plugins/providers/cli.py) of this interface. The [standalone plugin test](../../tests/test_provider_plugins.py) demonstrates a minimal implementation with no vendor dependencies.

Use `super().__init__(**context)` to retain `self.project`, `self.provider`, the bound `Path` in `self.directory`, the resolved argument sequence in `self.executable` and `self.emit`. Check `self.commands` on every action. If the client cannot enforce disabled commands, refuse to start. Several threads can share a worker. Index state, approvals and handles by the verified ID. Desktop conversations, selected modes and restored settings can use dedicated workers.

The Host handles [workbench and mobile operations](../mobile.md#provider-operations). `provider.list`, `logo`, desktop `home` and `threads` read the catalog or directory. `accounts`, `account_create`, `account_rename` and `account_delete` manage registrations. `join`, `leave` and `logout` handle participation and login. `open` reuses a current route or calls `resume` for managed threads and `resolve` for external ones. Use the returned `login_id` after a change. Closing a tab, losing a phone connection and signing out do not prove a turn stopped. These Host operations require no extra worker methods.

To reply publicly to a mention, the Agent uses authorized `messages.send` with the original `board_id`, `reply_to=message["id"]` and a separate reply key. Choose recipients explicitly for directed delivery. The conversation ID passed as `thread_id` is independent of the platform group ID `message["session_id"]`.

## Optional capabilities

| Declare | Implement | What the user gets |
| --- | --- | --- |
| `controls` | `controls(thread_id)`, `configure(thread_id, option, value)` | [Read and edit actual client choices](#settings-and-context-window) |
| `context_window` | `new(context_window=...)`, accurate `resolve` → `empty` | Select a window when creating a conversation. Pair with `controls` for changes |
| `approve` | `approve(thread_id, request_id, allow, session, answers)`, `history` → `pending` | [Answer forms and confirm actions](#questions-approvals-and-stop) |
| `stop` | `stop(thread_id)` | Interrupt the current managed turn |
| `images` | `send` and `wake` with `images=()` | [Image attachments](#image-input-and-device-dictation) |
| `children` | `children` and `child_history` | [Read-only child conversations](#child-conversations) |

### Settings and context window

Return the following shape from `controls(thread_id)`. Omit unsupported fields. Desktop menus read `choices`. Optional `commands` entries list allowed shortcut IDs and names.

```json
{
  "editable": true,
  "model": {"value": "small", "choices": [{"id": "small", "name": "Small"}]},
  "effort": {"value": "low", "choices": [{"id": "low", "name": "Low"}]},
  "permission": {"value": "read", "choices": [{"id": "read", "name": "Read only"}]},
  "approval": {"value": "ask", "choices": [{"id": "ask", "name": "Ask"}]},
  "window": {"value": "8192", "choices": [{"id": "8192", "name": "8192"}]},
  "context_window": 8192, "can_resume": true,
  "commands": [],
  "notice": ""
}
```

- `configure` accepts one of `model`, `effort`, `permission`, `approval` or `window` and a string value up to 256 characters. Require an idle editable thread, current grants and a valid choice. Return the full effective view. OEA compares `view[option]["value"]` with the requested value. When present, numeric `context_window` takes precedence for `window` and is converted to a string, with `null` represented by an empty string. Android can supply a positive integer string or a blank default for `window`. Validate it against the native limits. Set `can_resume=true` if the current thread can accept a window change even before its first visible message.
- `new` accepts an optional integer window of 1 through 2,147,483,647. It cannot accompany a launch mode. A mobile request to replace the window via `provider.new` and an old `thread_id` requires a mobile-owned thread confirmed `empty=true` by `resolve`. Use the returned route and ID. A normal `configure` must keep its original thread.
- Permissions limit actions. Approval policy determines when an action needs confirmation. Restore order is permission, model, effort, window and approval. If model restoration fails, OEA skips its dependent effort setting. Emit `provider.controls` for a native settings change.

### Questions, approvals and stop

Expose the current native request under `pending` in `history`. Use a unique request ID and an empty `questions` array for a simple allow or deny prompt.

```json
{
  "state": "waiting",
  "pending": {
    "id": "question-1",
    "prompt": "Choose a measurement.",
    "session": false,
    "business_input": true,
    "questions": [{
      "id": "unit", "label": "Unit", "required": true,
      "multiple": false, "other": false, "secret": false,
      "choices": [{"id": "lines", "name": "Lines"}, {"id": "characters", "name": "Characters"}]
    }]
  }
}
```

Each question has an `id`, a `label` and `choices`. Empty choices allow text. Use `required` for mandatory fields, `multiple` for multiple selection, `other` for a free-form alternative and `secret` for a masked field. `session` offers a native session grant. Set `business_input=true` only for business input. A remote business form needs questions, explicit `secret=false` on all of them and no session grant. The running computer retains security approvals.

Choosing lines produces `request_id="question-1"`, `allow=True`, `session=False` and `answers={"unit": ["lines"]}`. Denial uses `allow=False`. Validate question IDs, required answers, allowed choices, session support and current permissions. Answer the original native request once. Refresh `pending` and `state`, then emit the change. See [Prompt.reply](../../src/oea/plugins/providers/prompts.py).

`stop` targets this thread's current turn. Text Review can immediately return `{"state":"interrupted"}` while waiting. For an asynchronous interruption, keep reporting the observed activity until the native client confirms termination. Then expire the requests and signal idle. A disconnected writer leaves the outcome unknown.

### History and events

Return a chronological page from `history(thread_id, cursor=None)`. A cursor points to an older page. Keep `live` separate from committed `items`. After the last chunk, commit a stable assistant entry and clear `live`. Use `detail` for a safe status message. A `read_only` view still requires a writer check before every action.

```json
{
  "thread_id": "native-thread-42", "state": "running", "read_only": false,
  "items": [
    {"id": "u1", "role": "user", "text": "Count the lines."},
    {"id": "a1", "role": "activity", "kind": "tool", "title": "Count",
     "state": "completed", "text": "2 lines", "sequence": 1}
  ],
  "cursor": null, "live": "Two", "attempt_id": "reply-1", "sequence": 1,
  "context_usage": {"input_tokens": 40, "context_window_tokens": 8192, "estimated": false}
}
```

[history_window](../../src/oea/plugins/providers/api.py) accepts newest-first `(cursor, item)` pairs and returns a chronological page and older position. Ordinary windows are bounded to 100 entries and 128 Ki characters. [messages](../../src/oea/plugins/providers/cli.py) splits long answers into 32,768-character chunks. Supply a stable message ID for replay. The private request timeout is 45 seconds. For longer work, return the actual state after native acceptance and continue via events.

```python
async def publish_chunk(self, thread_id, attempt_id, sequence, text):
    # Persist the matching live snapshot before emitting this fragment.
    await self.emit({"kind": "provider.delta", "thread_id": thread_id,
                     "attempt_id": attempt_id, "sequence": sequence, "text": text})


async def publish_idle(self, thread_id):
    # Call only after the client confirms the writer is free.
    await self.emit({"kind": "provider", "thread_id": thread_id, "turn_idle": True})
```

| Event kind | Contract |
| --- | --- |
| `provider` | Refresh a thread after a history, question, child or state change. Include `thread_id`. Only set `turn_idle=true` after writer release. A simple refresh alone does not release a `WAKE_PENDING` queue. |
| `provider.delta` | New assistant text only. Use a unique `attempt_id` per answer segment and `sequence` starting at 1. Keep the matching snapshot available for reconnects or gaps. |
| `provider.activity` | Supply an `activity` object as in the history entry. Upsert by ID. Send full text initially. Increment `sequence` on each change, then send a new snapshot or empty `activity.text` with top-level `delta`. Use [bounded public previews](../../src/oea/plugins/providers/activity.py). |
| `provider.controls` | Supply `thread_id` when effective settings or available choices change. |
| `provider.usage` | Supply only [measurements or limits](#optional-usage-events). |
| `provider.transcript` | For dedicated workers without native replay, emit newly visible user and assistant `items` once with the native `thread_id`. A transcript cannot restore native execution state. |

### Child conversations

Implement `children(thread_id, parent_id=None, cursor=None)` and `child_history(thread_id, child_id, cursor=None)`. Both responses must use the literal `thread_id` for the root even if `native_id` is `session_id`. Keep the root fixed when drilling down, return the immediate parent under `parent_id` and verify the full native ancestry, ownership and directory on every read. The history `id` must equal `child_id`. Attach `child_ids` to a parent activity for direct navigation.

```json
{"thread_id":"root","items":[{"id":"child","parent_id":"root","title":"Count","state":"completed"}],"cursor":null}
```

```json
{"thread_id":"root","id":"child","parent_id":"root","read_only":true,"state":"completed","items":[{"id":"r1","role":"assistant","text":"2 lines"}],"cursor":null}
```

Declare the optional `children` capability only when the adapter can verify native parentage. Use `provider.children` with the already selected group and thread, optional `parent_id` for a descendant and optional `cursor`. The result contains `items` with `id`, `parent_id`, `title`, `state` and a page cursor. Call `provider.child_history` with the same selection and `child_id` for a read-only page. Neither operation binds an account or attaches a new writer.

The bundled Codex adapter uses [app-server thread metadata and paged turns](https://developers.openai.com/codex/app-server/). It checks the selected thread, the full native parent chain and the working directory before reading child turns. A fork or another conversation in the same directory does not qualify. Parent activities expose `child_ids`. Child events invalidate the parent view. A projected view contains navigation and explicit final answers only. Commands, drafts, private input and approval requests remain on the running computer.

For ordinary local sessions, Antigravity, DeepSeek Harness and Hermes use [ACP subagent announcements](https://agentclientprotocol.com/protocol/v1/subagents). The client declares support during initialization and waits for a `subagent_update` on an authorized parent before showing an entry. Each descendant must stay inside the parent's permitted directory, including any additional directories. An agent that does not report child sessions produces an empty list. A remote reader sees child status, nested navigation and messages explicitly directed back to the immediate parent. Running children can therefore have an empty conversation view.

### Permissions on a remote computer

In projected sessions the Host fixes the worker directory and permission ceiling. The CLI adapter does not accept a remote launch mode or configuration change. [ACP slash commands](https://agentclientprotocol.com/protocol/v1/slash-commands) advertised by a client for changing session settings, permissions or logins are also restricted at the prompt boundary. Plain messages, file paths and Markdown remain text. The running computer handles permission requests. Only [session-level input forms](https://agentclientprotocol.com/protocol/v1/elicitation) can request a business answer from a collaborator.

Only bundled adapters and verified optional [Harness and Hermes packages](../../integrations/README.md) qualify for cross-device use. Check `supported_providers` in `peers.list` and the separate sharing grant. Installing a community provider or copying a reserved name cannot enable remote use.

### Optional usage events

Emit `kind="provider.usage"` with a `thread_id`, a stable `record` identifying the measurement, `model`, `billing` (`api`, `subscription` or `unknown`) and a `usage` object. Include reported `input_tokens`, `output_tokens` and `cached_input_tokens`. For session cost alone, send an empty `usage` with top-level `amount` and `currency`. Quota windows can arrive separately in `limits`, keyed by window name with `usedPercent`, `windowDurationMins` and optional `resetsAt` in Unix seconds. Omit unknown metrics, account names, credentials, paths and conversation content. See [usage accounting](../budgets/README.md#usage-center).

```json
{
  "kind": "provider.usage", "thread_id": "native-thread-42",
  "record": "native-thread-42/turn-1", "model": "small", "billing": "api",
  "usage": {"input_tokens": 100, "cached_input_tokens": 20, "output_tokens": 15},
  "limits": {"primary": {"usedPercent": 30, "windowDurationMins": 60}}
}
```

Keep `record` unique within the product and reuse it for corrections to one reading. Avoid counting successive cumulative readings as separate charges. Include cached input in the input total and report `cache_write_tokens` when available. Supply a three-letter uppercase currency. The history field `context_usage` measures window occupancy independently of a usage record.

### Image input and device dictation

Declare `images` in `capabilities` when both `send(thread_id, text, images=())` and `wake(thread_id, message, images=())` accept images. A private image-only message may have empty text. Each object has an `artifact_id`, `mime_type` and raw Base64 `data`. The Host checks the session uploads, content, hashes and login before forwarding up to four images, at most 5 MiB and 20 megapixels each. Translate them into native input blocks. Return only the original `image_ids` on user history items for preview. Keep binary payloads out of history and events. Calls without images retain the original signature.

Desktop and Android use the same provider catalog. Android performs dictation on the device before submission. Providers receive only the edited text and selected images.

## Isolated launch modes

For clients requiring an exclusive process on every new conversation, set `isolated: true` in `agent_provider`. This option conveys no command grant. The [Claude Code adapter](../../integrations/claude-code/provider/provider.py) uses a dedicated [stream-json](https://code.claude.com/docs/en/cli-reference) session with a specific UUID and validates the native events. It does not import unrelated terminal sessions.

Declare optional `launch_modes` under `agent_provider`. Each entry supplies a unique `id`, a `name` and a `description`. Accept the optional keyword `launch_mode` on `new` and `resume`. Users select a mode at creation. When they reopen the conversation, the Host checks the current declaration and command grant before passing the saved mode to a dedicated worker. Verify the original native ID and project directory. Reject an unsupported mode. Standard conversations receive no mode argument.

The Host saves confirmed model, effort, window, permission and approval-policy selections for the exact conversation. On reopening, it applies them through `configure` under current permissions. Return the effective value and available choices. Unavailable settings appear in the existing controls notice. Sign-ins and individual approvals expire with their original session.

The plugin owns the native startup arguments and the approval policy. Permission choices may include `description` and `elevated`. Keep implementation modules in the package’s `adapter/` directory and use relative imports. Only bundled declarations may specify client installation profiles.

The manifest accepts up to 12 launch modes. IDs must be unique and match `^[a-z0-9][a-z0-9_-]{0,47}$`. Supply a 1–48 character name and a 1–256 character description. The Host only lists modes when commands are enabled.

```json
{"launch_modes": [{"id": "review", "name": "Review", "description": "Start a dedicated review process."}]}
```

## Changes and recovery

Enable, update or remove providers through the normal plugin operations. Disabling or replacing a provider invalidates its routes and closes its workers. Rejoin the chat to establish a fresh binding. The OEA plugin installed inside a third-party client supplies the control MCP and Skills. Installing that client integration alone does not register a new provider on the Host.

A delivered group request can carry `WAKE_UNCONFIRMED` if the adapter lost its writer or the login changed. Check the original receipt and native session before issuing new work. Replaying a saved message does not repeat the provider call.

Use `plugins.update` with `plugin_id`, `source`, `expected_revision` and `idempotency_key` to load new code. Reuse one key for retries and choose a new key for each new update. See [source distribution and export](packages.md#distribution). Ordinary provider export includes declaration, version, logo, optional logo license, entry point and Python modules in `adapter/`. Distribute other modules, resources and dependency instructions with your original package.

### Check an upgrade

Experimental remote work sessions retain their original native build and adapter revision. Before changing either, open **Connected devices → Tool sharing** on the program computer, select the program and choose **Check upgrade compatibility**. Alternatively, use this read-only operation with an existing `PlatformClient` there. Use the product ID and exact version string reported by the target native build.

```python
async def check_upgrade(client, provider_id, target_build):
    current = await client.call("peers.provider_compatibility", {})
    proposed = await client.call("peers.provider_compatibility", {
        "provider_id": provider_id, "target_build": target_build,
    })
    replacement = await client.call("peers.provider_compatibility", {
        "provider_id": provider_id, "replace_adapter": True,
    })
    return current, proposed, replacement
```

`affected` totals incompatible conversations. Each group in `items` has a `count` and `reason`. A null reason indicates no mismatch in this comparison. `client_changed` means the proposed version differs from the original build. `adapter_changed` covers a missing, changed or proposed replacement adapter. `unsupported_build` means the current declaration no longer accepts that build. Select a specific provider to read `supported_builds`. With no saved conversations, `affected=0` says nothing about the new build's ability to run. Resume still verifies build, identity, grants and native thread.

The reviewed 5.2.3 to 5.2.4 transition retains workspace compatibility for bundled adapters whose manifest changed only in the product version. Replacing an optional plugin or installing another client build does not migrate saved conversations. If affected, keep the original working environment available, reconcile in-flight actions and follow the [compatibility and recovery guide](../peer/compatibility.md). Do not edit revisions or replay earlier work into another thread.

### Verification and errors

Verify two simultaneous threads, one targeted group mention, `notify_only`, an original-key retry, revocation during `prepare`, a disconnect during streaming, a repeated approval, a child belonging to another parent and a failed resume. Only the addressed thread should receive the body once. Recover with `history` and the original receipt. See [provider tests](../../tests/test_provider_plugins.py) and [writer control tests](../../tests/test_provider_writer_control.py).

| Error | Action |
| --- | --- |
| `INVALID_PLUGIN`, `INVALID_PLUGIN_PATH`, `PLUGIN_CONFLICT` | Check package root, identity, aliases, PNG, entry point and relative imports. |
| `PLUGIN_DISABLED`, `PROVIDER_MISSING`, `PROVIDER_UNAVAILABLE` | Check enablement, project directory and the native binary visible to the desktop user. |
| `PROVIDER_ERROR`, `PROVIDER_DISCONNECTED` | Check module imports, call signatures, dictionary results, IDs and stdout. After a disconnect inspect the native thread. |
| `PROVIDER_UNSUPPORTED`, `PROVIDER_CHANGED` | Check declared capabilities, launch mode, adapter, actual client build and workspace handshake. |
| `NOT_FOUND`, `LOGIN_CHANGED`, `PROVIDER_READ_ONLY`, `PERMISSION_DENIED` | Read the current directory. Verify the native ID, pending question, login, working directory and current grants. |
| `PROVIDER_BUSY`, `PROVIDER_EXTERNAL_CONTROL` | Only for confirmed [pre-submission writer states](#mentions-during-an-active-turn). Wait for idle or use the owning window respectively. |
| `PROVIDER_TIMEOUT`, `UNCERTAIN`, `WAKE_UNCONFIRMED` | Read the original receipt and native thread. Avoid automatic retries, replacement keys or false cancellation claims. |

## Project workspaces

The optional Provider v2 workspace handshake runs before opening a native thread. The Host checks the packaged adapter and supported native build. The worker implements `bind_workspace(environment)` and returns the observed build, separate write and review modes, and a stable identity when the client provides one. Use `workspace_controls(thread_id)` to read current settings after applying `workspace_configure(thread_id, changes)`.

The project Host derives the destination, checks each grant, records outcomes and serves large results in parts. Use `self.workspace_call` for the following actions.

| Action | When and how to call |
| --- | --- |
| `describe`, `catalog` | Read the environment and catalog revision without arguments. For the catalog use `name` and `offset` or request the approved declarations with `declarations=True`. |
| `inspect`, `skill` | Use `operation`, `path` and optional `offset` for metadata or content. Read a pinned Skill with `skill_id` and optional `path`, `offset` and `limit`. These four actions are available during discovery. |
| `invoke`, `result` | During a bound turn pass `tool`, `arguments` and `action_id`. The Host handles approval and chunk retrieval. Later chunks use the same `action_id` and `offset`. |
| `image`, `pull` | Use `artifact_id` and `offset` for a turn-assigned upload or artifact. `project_image` verifies and assembles the bytes. |
| `group_reply` | Send `arguments` through `reply_to_group` only for the current directed request. Keep this tool out of unrelated turns. |

File and terminal callbacks alone cannot establish exclusive routing. Verify startup discovery, network tools, native children and recovery separately. See [compatibility](../peer/compatibility.md), [Codex Exec Server](https://github.com/openai/codex/tree/main/codex-rs/exec-server), [AgentReach environment selection](https://github.com/bojieli/agentreach/blob/main/docs/harnesses/codex.md), [ACP terminal support](https://agentclientprotocol.com/protocol/terminals) and [Claude Code CLI options](https://code.claude.com/docs/en/cli-reference).

### Reusable adapter template

Use the ordinary [Provider v2 example](../../examples/provider-example-chat/provider.py) for thread management. An installed package can additionally declare a `workspace` profile inside its `agent_provider` object. The following fields illustrate a hypothetical tested build. A manifest alone never grants access.

```json
{
  "protocol": 1,
  "transport": "hybrid",
  "builds": {"Linux": "<verified-client-build>"},
  "targets": ["Linux"],
  "disabled": ["children", "background"]
}
```

The keys in `builds` describe the program computer. Each value is one exact version or an array of separately verified versions. Each listed build must support all the project platforms in `targets`. Use `native` for a native execution backend, `mcp` for project tools only, or `hybrid` for a combination. The packaged catalog separately identifies trusted providers. Registering a third-party plugin cannot change that catalog.

At creation the worker receives the allowed value as `workspace_build`. Check the executable before opening the native session and return a single observed version in `build`. On resume the worker receives only that original version. Changing the executable does not migrate a conversation. Disable automatic upgrades for the isolated client process where needed, as in [Antigravity](../../integrations/antigravity/provider/workspace.py).

In the worker, implement `verify_workspace(environment)` with observations from the client. Return its actual `build`, booleans `write` and `confirm`, and a `routes` mapping. Include `account` only when the native client exposes a stable, non-secret identity. Never derive it from credentials. On resume the Host checks the original identity when present. Always verify the build, native thread, binding and grants. Account for `files`, `commands`, `network`, `tools`, `instructions`, `children` and `background`. Use `project` when the project computer controls those actions, `disabled` for a verified absence and `unsupported` for unknown or uncontrolled work. The Host refuses any unsupported route and any required capability that cannot run in the project. Declare intentionally disabled routes in `disabled`. A disabled route must also be absent at runtime. The project computer still authorizes each action.

The Host handles identity, grants, receipts and recovery. Use [ACPWorkspaceProvider](../../src/oea/plugins/providers/acp_workspace.py) for ACP file, terminal and settings callbacks. Use [project_instructions](../../src/oea/plugins/providers/workspace.py) to read the appropriate instruction file and required Skill bodies during discovery. If the client already reads the project file through its execution backend, use only `required_skills(environment, self.workspace_call)`. Keep optional bodies and references behind `load_skill`. The adapter owns native startup, tool aliases, permission settings and thread restoration. Leave authentication and model traffic to the native client. Do not copy or test credentials, proxy model requests or switch billing methods. Compare real requests before and after resume. A locally installed but unselected tool must stay unavailable.

The declaration limits system names to `Windows` or `Linux`. `disabled` may list `children`, `background`, `commands` and `network`. The following sample result assumes a verified client that routes files, commands, networking, tools and project instructions through the project computer, with native children and background work actually disabled.

```json
{
  "build": "<verified-client-build>", "write": false, "confirm": true,
  "routes": {
    "files": "project", "commands": "project", "network": "project",
    "tools": "project", "instructions": "project",
    "children": "disabled", "background": "disabled"
  }
}
```

### Workspace settings and reload

Return the active policy and options from `workspace_controls(thread_id)`. Each ID must be unique. The value must match one of the listed choices. The program computer further limits `editable`. Use `inherited` for a client default and `effect` to identify when the change takes effect, with `immediate`, `next_turn` or `restart`.

```json
{
  "write": false, "confirm": true,
  "options": [{
    "id": "model", "name": "Model", "value": "small", "editable": true,
    "inherited": false, "effect": "next_turn",
    "choices": [{"id": "small", "name": "Small"}, {"id": "large", "name": "Large"}]
  }]
}
```

`workspace_configure(thread_id, changes)` receives a mapping such as `{"model":"large"}` while idle. A null value requests inheritance. Apply changes, return an object and expect the Host to read effective choices via `workspace_controls`. Only return `reload=true` in the handshake when `workspace_reload(thread_id, environment)` supports updating a live tool catalog. Reply `{"reloaded":true}` after confirming the update. Return `{"reloaded":false}` if the Host needs to reconnect the original native thread. See [Host checks](../../src/oea/peer/provider_session.py).

### Project tool discovery

The program Host retrieves the currently authorized declarations from the project computer when it creates or restores a worker. The device link streams large catalogs in bounded frames. The saved binding keeps the original revisions and name mappings. It does not store the service schemas, launch commands or credentials. A retired service cannot lend a former short name to another tool after a restart.

The project service supplies each tool’s original name in `upstream_name` and the selected connection ID in `service`. Use the provider’s native naming conventions where possible. The portable `name` is a stable, qualified function name suitable for clients with a 64-character limit. Invoke it through `WorkspaceTools` to retain the underlying action identity. A completed MCP call can report a business failure. Preserve `isError`, `content` and any `structuredContent` from the service.

- Codex uses its [native MCP discovery](https://github.com/openai/codex/blob/60f833706f78dd3b923817d27484e6c6b1d79684/codex-rs/features/src/lib.rs#L355) for selected business services. One session-only authenticated loopback endpoint exposes only the bound tool lists and calls. The adapter checks the active parent or child and turn. The project computer handles tool authorization and any required confirmation. Codex chooses whether the selected model can discover tools on demand.
- Claude Code keeps core actions available. With at least ten selected business tools and no explicit choice, the adapter enables automatic [native tool search](https://code.claude.com/docs/en/agent-sdk/tool-search). The program owner can set `ENABLE_TOOL_SEARCH=true` or `false`. Native search depends on the client's model support and can add model requests.
- Harness presents the native service name and tool name through its Cordis registry. A running command retains its handle and cursors. A completed command with all output consumed returns the output and any failure status.

If the client cannot replay its own visible messages after a restart, emit `provider.transcript` with the native `thread_id` and stable user and assistant `items` once per addition. The Host restores older pages for that binding. Clients with native replay must omit these events. Never emit a system prompt, private tool result, memory or internal summary as a chat message.

For clients accepting stdio MCP, provide the declaration from `oea.plugins.providers.projection.mcp_server(self.provider, workspace=True)` to the current native session. This server advertises the project's tools. Route a directed mention through `reply_to_group` for that turn. Refresh the native tool catalog when switching back to private messages. For a client with built-in tool callbacks, reuse the following worker pattern.

```python
from oea.plugins.providers.workspace import WorkspaceTools

async def bind_workspace(self, environment):
    identity = await self.verify_workspace(environment)
    self.tools = WorkspaceTools(environment, self.workspace_call)
    return identity

async def native_tool_call(self, name, arguments, native_call_id):
    return await self.tools.call(name, arguments, native_call_id)
```

Use `WorkspaceTools(..., preferred={"WebSearch", "WebFetch"})` only for names the client can accept directly. A unique match uses the selected service's original schema and description. Keep the namespaced declaration on collisions. The project Host checks the server revision and grant on every call. For clients using a dedicated stdio bridge, `serve_workspace(product, adapter=...)` lets the adapter translate arguments in the isolated process. The adapter forwards only existing bound calls. Use [ProjectText](../../src/oea/plugins/providers/text_tools.py) for read ranges, checked replacements and commits.

Pass `self.tools.declarations()` to the product's native tool registry. Supply `native` with the names already routed through a native backend to avoid duplicates. Preserve each call ID and the native session boundary during cancellation and recovery. Only the original action result can confirm a write.

For a separate stdio bridge, return the same requested names in `preferred_tools` from the workspace handshake. This keeps aliases consistent with the native prompt. The underlying action IDs and grants remain under project control.

Harness maps the original `web_search(queries)` request to a unique project service taking `query` or a string array `queries`. The project fetch service accepts `url` and returns `url`, `statusCode`, `body` with a `kind` of `html` or `text` and its `content`, and a boolean `truncated`. Harness handles rendering. It never follows a redirect on the program computer.

Hermes registers the selected `web_search(query, limit?)` and `web_extract(urls, char_limit?)` handlers in its isolated SDK profile. Only the bundled extension may replace these native handlers. Antigravity uses the [project MCP connection](https://antigravity.google/docs/mcp/) for the selected `search_web` and `read_url_content` tools. The model receives the service’s actual schema.

### Native child environments

Correlate each task with its native parent and completion event. A remote reader can see returned answers. A disconnect leaves unfinished work unconfirmed.

Codex, Harness and Hermes can delegate within the project's grants. Claude Code and Antigravity set `children` and `background` to `disabled` for projected workspaces. Their native child sessions cannot reliably use the project's environment over a direct model connection.

Claude Code uses [safe mode](https://code.claude.com/docs/en/cli-reference) with a project-only SDK MCP catalog. Native compaction can include a local transcript reference. It does not grant access to the program computer's files. Antigravity uses a dedicated ACP agent with a separate customization directory and the native application data directory. This keeps global hooks and MCP servers out of the workspace. See [model connections and limitations](../../integrations/README.md#native-model-connections).

## Updating tools in an existing conversation

The project computer owns tool selection. When a selection changes, the next turn loads a fresh catalog after checking the current grants. A client that supports updating its tools in place can keep the worker. If the program binds its catalog to its process, the adapter resumes the original native thread. A failed resume must not create a replacement conversation or run work on the program computer. A removed tool cannot be invoked by an outstanding turn, even if it is added back before that turn finishes.
