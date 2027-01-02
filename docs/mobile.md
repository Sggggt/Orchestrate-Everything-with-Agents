# Android direct-link protocol 4

[Install and pair](../mobile/README.md) · [中文指南](user-guide.zh-CN.md#android-手机直连) · [Web management routes](web/README.md#management-interface-adapters)

[Connected devices](peer-ui.md) pairs personal and teammate phones using mobile protocol 4. An owner phone can access private projects. Restricting it to selected projects hides other computers’ projects, non-project messages and computer-wide approvals. A teammate’s phone follows each project’s sharing settings.

Both devices must use protocol 4. Pair again after upgrading from 4.7.x. OEA Agent settings are read-only on phones. Archived sessions are read-only. Application data and private workflow execution stay outside this scope. OEA 5.2.4 uses control protocol 9.0, OAP 1.0 and state schema 21.

## Pairing and transport

An invitation from **Connected devices** uses the [Host’s shared endpoint](peer/README.md). Check the six digits and approve the phone on the inviting computer. Both peers use [iroh](https://github.com/n0-computer/iroh-ffi) with ALPN `oea/mobile/4`. The phone opens one reliable, ordered, bidirectional QUIC stream. All modes use end-to-end encryption, including when a relay forwards packets.

| `relay_mode` | `relay_urls` | Endpoint configuration |
| --- | --- | --- |
| `default` | `[]` | N0 preset with public Pkarr and DNS discovery and default relays |
| `custom` | One to three distinct HTTPS origins | Minimal preset with the supplied relays and no public endpoint discovery |
| `disabled` | `[]` | Minimal preset without relays or public endpoint discovery. At least one usable direct address is required. |

With relays enabled the Host waits up to 15 seconds for a home relay before issuing an invitation. `RELAY_UNAVAILABLE` means it could not obtain one. A home relay in a ticket does not identify the active traffic path. The [workbench status stream](web/README.md#management-interface-adapters) follows the path selected by QUIC as it changes.

Default relays use secure WebSockets on TCP port 443. Direct paths use UDP. Network tunnels and routing policies can affect either path. The 1.2.0 bindings expose neither mDNS nor explicit HTTP proxy settings. OEA does not configure a relay proxy from `HTTP_PROXY` or `HTTPS_PROXY`.

### Invitation

The QR code and clipboard contain the same string, `OEA4|<payload>|<pin>`, up to 2,048 characters. The PIN is six decimal digits including any leading zeros. The invitation expires after five minutes, permits at most five initial proof attempts and is consumed on successful pairing. Transfer it privately. Only the complete invitation contains the address information needed to connect.

The payload is unpadded Base64URL of a compact UTF-8 JSON object. Each field occurs exactly once.

```json
{"ticket":"<EndpointTicket>","relay_mode":"custom","relay_urls":["https://relay.example.com"]}
```

The native ticket contains the Host endpoint ID, direct address hints and, when enabled, one home relay. The phone checks that the relay is in the selected relay map. Direct-only tickets must omit the relay. Custom origins are limited to 256 characters each. An explicit port is optional. Credentials, non-root paths, query strings and fragments are invalid.

Both peers filter loopback, unspecified, link-local, multicast and `198.18.0.0/15` addresses from direct hints. The Host returns `NO_DIRECT_ADDRESS` if none remain in direct-only mode. If dialing all hints fails in that mode, the phone can try them individually before authentication. It never replays the initial pairing proof to try another address. See [Host transport](../src/oea/web/mobile_iroh.py) and [Android validation](../mobile/app/src/main/java/org/oea/mobile/Protocol.kt).

### Authentication

The phone connects to the Host ID from the ticket. The Host checks a returning phone against its pairing. Each handshake uses the ASCII context `OEA4/iroh/{kind}/{host_id}/{phone_id}/{rid}/{sid}`. The endpoint IDs are the two authenticated 32-byte public keys. The request ID `rid` and session ID `sid` are fresh 16-byte random values. All four IDs use lowercase hexadecimal.

1. The phone sends `hello` with `version` 4 and `rid`. The Host replies with `challenge`, echoing `rid` and adding `sid`. A `challenge` object carries a fresh 32-byte salt and, for first pairing, `B`.
2. The phone sends `proof` with both request and session IDs. For `kind=pair`, the peers use SRP-6a with the RFC 5054 3072-bit group and SHA-256. The proof contains `A` and `M1`. The PIN never enters discovery or handshake frames. For `kind=resume`, the proof contains only `M1`. Both peers use HMAC-SHA256 keyed by SHA-256 of the device token’s ASCII text.
3. The Host returns `verified` with the same IDs and `response.M2`. After verifying it, the phone sends `version` 4 and a `box` holding its random 32-byte token encoded as 64 lowercase hex digits. HKDF-SHA256 derives the AES-256-GCM key from the session secret, salt and context. The authenticated label is `device`. See the [Host](../src/oea/web/mobile_auth.py) and [phone](../mobile/app/src/main/java/org/oea/mobile/PairAuth.kt) implementations.
4. After confirmation the Host associates the phone endpoint ID and token digest with the approved device. On resume it checks the digest. A successful connection replaces the previous stream and receives `ready` with `version` and `host`. Rejection may return `denied` or close the connection.

If the user enables **记住此电脑**, Android encrypts the endpoint secret, token, ticket payload and recent project and session selection with an Android Keystore key. The PIN is never saved. The app clears saved protocol 2 and 3 pairings on upgrade.

### Workbench frames

Send one UTF-8 JSON object per line. Limit requests to 512 KiB, responses to 32 MiB and pending writes to 32 MiB including the write in progress. Text submissions accept up to 65,536 characters. The phone sends `{"ping":1}` after 15 seconds without an outgoing frame. The Host replies with `{"type":"pong"}`. Workbench reads and writes time out after 45 seconds.

A temporary disconnect leaves the pairing active. The phone watches the default network and retries interrupted connections with increasing delays up to eight seconds. After six consecutive failures it reports offline. A connected Android client uses a connected-device foreground service to keep the same endpoint, subscription and heartbeat across app switches. Returning to the foreground reuses a live connection. The service ends on disconnection, revocation, removal of the app task or retry exhaustion. Network loss or OS process termination can still require reconnection.

The connected phone can revoke the link with `disconnect` and empty arguments. The computer can revoke it independently. A `revoked` frame ends authorization. For devices paired through **Connected devices**, use **Remove device** to revoke access. In the separate local mobile-link API, Host exit ends temporary pairings. When the computer opts into retention, the Host stores the endpoint key and bind address, mobile endpoint ID, token digest, link ID and project scope in an encrypted local record. It reuses the original endpoint after restart without reopening initial pairing. An explicit revocation deletes the record. A restored pairing does not restore provider processes or their in-memory write receipts. The phone compares `provider_epoch` from `ready` and never repeats a pending provider submission across a process change.

## Calls and replies

Each request has `id` (32 lowercase hexadecimal characters), `op` and an `args` object. Match replies by ID because calls can finish out of order. A `result` frame includes `id` and `result`. An operation `error` includes `id`, `code` and `message`. An `event` includes `kind` and the fields for that event.

The operation tables list argument fields. A question mark denotes an optional field. For each keyed write the Android client sets `key` to the request ID. Retain the original key and arguments for an unconfirmed write within the same pairing. For a non-keyed operation, read current state before deciding what to do. A new pairing does not inherit old keys or provider connections.

Lists return `items` and a continuation `cursor`. Omit the cursor for the first page. Pass back the value unchanged, including its type, until it is null. History and chat pages contain the newest available page in chronological order. Their cursors load earlier items. OEA cursors are integers and provider cursors are strings. Message times are in milliseconds when supplied.

## Workbench operations

| Operation | Arguments | Result or behavior |
| --- | --- | --- |
| `projects`, `models` | `cursor?` | IDs and display names |
| `sessions` | `project_id`, `cursor?` | Session archive status |
| `agents` | `project_id`, `cursor?`, `archived?` | Active or archived Agent settings and revision |
| `session.archive` | `project_id`, `session_id`, `archived` | Archive or restore a platform session |
| `session.create` | `project_id`, `name`, `key` | New session ID and name |
| `instances`, `members`, `chat` | `project_id`, `session_id`, `cursor?` | Instances, addressable members or public group messages |
| `instance.create` | `project_id`, `session_id`, `agent_id`, `name?`, `key` | New instance identity |
| `image.upload` | `project_id`, `session_id`, `key`, `offset`, `data`, `final` | Next raw byte offset and, on completion, the artifact `id` |
| `image.read` | `project_id`, `session_id`, `image_id`, `thumbnail?` | Selected session upload or PNG thumbnail (256 px maximum edge) as Base64 `data` |
| `chat.send` | `project_id`, `session_id`, `text`, `image_ids?`, `key`, `mentions?`, `agent_mentions?`, `external_mentions?`, `reply_to?`, `notify_only?` | Message ID, delivery and conversation status counts, and any delivery issues |
| `watch` | `project_id`, `session_id`, `instance_id?`, `group?`, or empty arguments | Subscribe to the selected instance or public group, or unsubscribe |
| `history` | `project_id`, `session_id`, `instance_id`, `cursor?` | Messages, current or recent run, pending input and available live text. The current page includes `model`, `context_usage` and, for personal phones, `usage_summary`. |
| `artifacts.read` | `project_id`, `session_id`, `instance_id`, `artifact_id`, `offset?` | Read an authorized published file in Base64 chunks of up to 192 KiB. Follow `next_offset` until null and verify `sha256`. |
| `run.send` | `project_id`, `session_id`, `instance_id`, `text`, `image_ids?`, `key` | Submitted run ID and state |
| `run.cancel` | `project_id`, `session_id`, `instance_id`, `run_id` | Cancellation request and observed state |
| `input.reply` | `project_id`, `session_id`, `instance_id`, `run_id`, `request_id`, `text`, `key` | Answer the original human input request |

The optional `image_upload: true` ready flag enables photo selection. Upload one file at a time per connection using a single 32-character lowercase hexadecimal key across chunks. Start at zero and send the next chunk only after the previous offset is acknowledged. Android sends 192 KiB of raw bytes per chunk as Base64. Reconnects discard unfinished buffers. Start over at offset zero with the same key and bytes. A completed file is a session artifact. The upload limit is 5 MiB and 20 megapixels per PNG, JPEG or WebP image. The three send operations accept up to four unique `image_ids` with text or an empty string. A provider must declare `images`. Message history may include `image_ids`. Fetch individual images only when needed. Audio dictation is client-local.

Use `members` to map each available target into the correct recipient array. Ordinary instances use `mentions`, managers use Agent IDs in `agent_mentions`, and joined external members use `external_mentions`. A reply links the earlier message. Only explicit recipients receive a directed notification. A saved message may have delivery issues. Read the returned counts and issues before reporting delivery.

### Group message receipts

The desktop, shared project and Android group views distinguish delivery, reading and whether an external conversation received the request. Protocol 4 adds optional counts to `chat.send` and each message in `chat`. Treat an absent count as zero. Each count applies to one message and can include multiple recipients.

| Count | What the sender sees |
| --- | --- |
| `wake_external` | Delivered to the recipient’s inbox. The original window controls the conversation. |
| `wake_pending` | Delivered. OEA is waiting for the conversation to become idle. |
| `wake_unconfirmed` | Delivered. OEA could not confirm whether the conversation started responding. |
| `queued_offline` | Saved for an offline recipient. Delivery is still pending. |

The three conversation states count toward `delivered`. Offline messages are counted separately. None of these states is a delivery issue. Refresh the affected group on a change event. Replace the previous counts with the latest receipt. When an external recipient replies to a specific message or marks messages read through a position, update that recipient’s read count and clear any waiting or original-window indication for the acknowledged messages. Reading the inbox alone leaves those receipts unchanged. Do not resend a message to refresh its receipt.

## Provider operations

In 5.0 the `ready.can_approve_provider` capability is true only for an owner phone with access to all ordinary projects. A `peer_changed` event signals the owner to refresh `peers.hosted_providers`. Answer one security prompt with `peers.provider_decide`, the original `dir_token`, `request_id` and a Boolean `allow`. A project-limited owner phone and a collaborator phone have no access to those operations. Collaborators answer business questions in the originating conversation.

When the provider exposes `children`, call `provider.children` on the selected thread and `provider.child_history` with the chosen `child_id`. A collaborator phone uses `shared.children` and `shared.child_history` in its bound session. [Child views](plugins/agent-providers.md#child-conversations) are read-only.

Use matching app and Host versions. Protocol 4 retains the existing pairing and transport. Since 4.10.3, signed-in conversations open directly with `provider.history`. Create and resume private conversations without a registration. Group membership is optional.

Every provider operation includes `project_id`. Use the `provider` ID from the current catalog for all operations except `provider.list`. Include the selected platform `session_id` for all operations except `provider.list` and `provider.logo`. The Host supplies the project’s bound working directory. Each [provider plugin](plugins/agent-providers.md) owns its client calls. The device cannot set paths, process arguments or credentials.

| Operation | Additional fields | Result or behavior |
| --- | --- | --- |
| `provider.list` | None | Enabled plugin IDs, display names, optional `logo_revision`, directory and client availability, setup details, capabilities and eligible `launch_modes` |
| `provider.logo` | `revision` | Base64 PNG in `png` for the enabled product and current revision. See [conversation presentation](#conversation-presentation). |
| `provider.threads` | None | Private and joined conversations in this session and project folder, with last registration, `logged_in`, `login_id` and `updated_at`. `other_chats` lists authorized groups with saved records, their counts and registration numbers |
| `provider.accounts` | `thread_id?` | Product accounts with availability, reason, occupancy and current selection |
| `provider.account_create` | `name`, `key` | Create a free OEA registration |
| `provider.account_rename` | `registration_no`, `name`, `key` | Edit the display name |
| `provider.account_delete` | `registration_no`, `key` | Retire a signed-out account and leave its groups, retaining historical records |
| `provider.join` | `thread_id`, `login_id`, `key`, `registration_no?` | Join the current group using the chosen free registration or create a new identity. Keep the returned route. |
| `provider.open` | `thread_id`, `registration_no?`, `key` | Reopen the saved conversation. Supplying a registration also requests membership. A different active registration causes `LOGIN_CHANGED` |
| `provider.new` | `registration_no?`, `key`, `context_window?`, `thread_id?`, `launch_mode?` | Create a private thread. Only join if a registration is specified. Supply the existing empty mobile Codex thread only to replace its window while retaining the account. |
| `provider.logout` | `thread_id`, `registration_no`, `login_id` | Release this login, preserving history, membership and offline delivery. No CLI login or account is removed. |
| `provider.leave` | `thread_id` | Leave the group. A managed conversation returns a private `thread` with a new route. |
| `provider.history` | `thread_id`, `cursor?` | Messages, status, `read_only`, available live text, `context_usage`, `usage_summary` and pending approval |
| `provider.controls` | `thread_id` | Current model, reasoning effort, permission and supported choices for this conversation |
| `provider.configure` | `thread_id`, `option`, `value` | Change one option on an idle, editable thread. Refresh settings after an uncertain result. |
| `provider.send` | `thread_id`, `text`, `image_ids?`, `key` | Start or steer a supported turn |
| `provider.stop` | `thread_id` | Request interruption of a managed turn |
| `provider.approve` | `thread_id`, `request_id`, `allow`, `session?`, `answers?` | Respond to the original prompt. Answers map question IDs to lists of strings. |

`provider.accounts` returns `current`, `occupied`, `available` and `reason` for each registration. Only a current login occupies a number. Offline memberships in other groups do not prevent reuse. Reasons distinguish `this_chat`, `other_login`, `external` and `bound`. Authorized users see the project and chat in `location` for another active group. Sign out before changing a conversation’s registration. Deletion requires a signed-out account with no pending reply requests. It preserves group history. Account names are editable and registration numbers are stable.

To view a group in `other_chats`, open its `project_id` and `session_id` and request `provider.threads` there. These shortcuts omit native thread IDs, login handles and messages. Limited pairings see only groups in the selected project. Use only thread IDs returned for this group and provider. An active private thread also has a `login_id`. Use this route on subsequent thread requests. Include `registration_no` when joined. After joining or leaving, use the new route returned by the Host. Signing out releases the login. A limited pairing manages only accounts local to the selected project. The Host rechecks the login for history, controls, commands and approvals. Leaving a group or changing logins invalidates the old selection. A phone disconnect preserves the login until the pairing is revoked or the Host exits. Ordinary OEA runs keep their own lifecycle. See [provider support and desktop limits](../mobile/README.md#provider-setup).

For a new isolated conversation, pass a declared `launch_mode` ID with the normal scope and write key. The Host checks command authorization, routes this login to a dedicated worker and retires it on exit. Existing thread IDs, numeric context windows and arbitrary process arguments cannot be combined with this mode. Providers own each option’s name, description, elevation indicator and native behavior. With no advertised modes the mobile client omits the field. The standard creation path remains unchanged. Android keeps queued follow-ups in memory and pauses dispatch on a conversation change, disconnection or stop. A background transition alone leaves the queue active.

In Codex full access, the adapter accepts only explicit field-free MCP tool approval forms for the active conversation and turn, once per invocation. Login URLs, questions, permission grants and ordinary forms retain interactive handling. No grant is persisted for later turns.

The Host advertises these controls with `chat_controls: true` on the protocol 4 ready frame. Choose `model`, `effort`, `permission` or Codex `approval` using a returned choice ID. The `commands` list supplies Codex Skills or ACP slash commands. Session grants are offered only for supported prompts. Codex reads `model/list` and applies the chosen model, effort and sandbox at the next turn. The default is read-only. Workspace write and full access require a Host started with command access. Full access permits operations outside the project folder. Antigravity uses the session's ACP select options. Only modes allowed by the Host appear.

For Codex, `window` takes a decimal token count or an empty string for the model default. The Host passes the override at thread start or resume. Changing an empty conversation's window creates a new conversation. A configured limit does not increase the provider's actual capacity. Antigravity can change the window only if ACP offers that setting. Usage comes from Codex's most recent token report or ACP usage updates. OEA reports the last request's input and indicates when the count is estimated. Missing capacity or usage remains unknown.

## Event recovery

`activity` and `provider.activity` carry an `activity` item with a stable ID, kind, title, state and text. Upsert by ID. If `delta` is present, append it only after the preceding sequence for that ID. A gap needs a fresh history page. Command and tool previews are bounded. The original capture stays on the computer. A history page interleaves activity with `user` and `assistant` messages. Only public summaries are presented as reasoning. Never infer successful execution from the end of a stream.

A `changed` event identifies the affected area and scope. Refresh the matching foreground view. A `delta` carries `instance_id`, `run_id`, `attempt_id`, `sequence` and `text`. Append each sequence once within its attempt. A `provider`, `provider.controls` or `provider.delta` event identifies the project, provider and thread. Each provider response segment has its own `attempt_id` and sequence. For `group: true`, `chat.delta` carries public message metadata, a sequence, text and a final flag. Group delivery begins after the message is committed. Private generation streams stay in their instance.

After reconnecting, restore `watch` for the selected OEA view and read its latest page. For a provider thread, reload `provider.history`. On a sequence gap refresh the snapshot and reconcile later fragments. Ignore replies for abandoned views. Use persisted history and actual terminal state to confirm completion or cancellation. Reading history never requires repeating the original run.

The [link handler](../src/oea/web/mobile.py), [workbench adapter](../src/oea/web/mobile_workspace.py) and [provider routing service](../src/oea/collaboration/providers.py) define the accepted requests. The mobile link has no general RPC forwarding or control MCP endpoint.

## Android release discovery

The app reads the [public update manifest](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest/download/oea-android.json) independently of the paired Host. Schema 1 includes `package`, `version`, `versionCode` and `sha256`. The app constructs the HTTPS release URL using the version and fixed repository. The [stable APK link](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest/download/oea-mobile.apk) supports manual installation. No project, conversation, pairing or API credentials are sent in the update check. See [on-device installation](../mobile/README.md#updates).

## Conversation presentation

The direct-link protocol stays at 4. An enabled product in a `provider.list` response can include `logo_revision`. Use `provider.logo` with `project_id`, `provider` and that `revision` to obtain a Base64 PNG in `png` over the existing paired link. Never fetch a desktop loopback URL from the phone. Use a generic icon for an older Host or a missing revision. A project change drops cached product images.

A group message can carry `product` separately from the sender's display name. External mention choices carry `provider`. Native history may include `group_mention` with `sender`, `product`, `user` and `recipient`. Its `text` is the original group body. These fields are presentation hints and convey no authority. Both clients preserve the user's reading position when earlier rows arrive. The phone requests up to 100 conversation rows per page, subject to response size limits. Directory pagination remains separate.

### Usage views

When the ready frame advertises `usage_center`, a personal phone can request `usage.summary`. Limited pairings supply an authorized `project_id`. Full personal pairings also support `usage.settings` and `usage.configure`. In `devices`, `local` identifies the paired computer. The phone has no usage row. Account limits keep their separate meters. Expand **Unattributed quota readings** to see additional snapshots without an account ID. See the [usage contract](budgets/README.md#usage-center).

<a id="project-conversations-in-522"></a>
## Project conversations in 5.2.4

The Host rejects `agent.update`, `agent.archive` and `instance.model` with `PERMISSION_DENIED` for both phone roles. The project computer controls Agent definitions, models and lifecycle. For collaborators, direct chat and group mention permissions are independent.

An unrestricted personal phone can use `peers.catalog` and `peers.request` for authorized shared projects. With `provider_workspace` enabled, use `peers.provider_workspace`, `peers.project_provider`, `peers.projected_providers` and `peers.provider_action` for [remote work](api.md#cross-device-conversations). A teammate phone or a restricted pairing cannot relay access to another computer. See [compatibility](releases/5.2.4.md).

<a id="review-and-control-in-522"></a>
## Review and control in 5.2.4

An unrestricted personal connection may invoke `projects.git_review`, `peers.reclaim_provider` and `peers.provider_action` with `action=update_workspace` on its own project host. When viewing another computer's shared project, use `peers.request` for [conversation control](peer/README.md#conversation-control). The host checks the paired desktop's rights on both computers. A project-limited personal phone and a collaborator phone cannot proxy these operations. Protocol 4 is unchanged.
