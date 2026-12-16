# Android direct-link protocol 3 (experimental)

[Install and pair](../mobile/README.md) · [中文指南](user-guide.zh-CN.md#android-手机直连) · [Web management routes](web/README.md#management-interface-adapters)

OEA 4.7.1 pairs one Android client with a running Host. Both ends must use protocol 3. Pair again after upgrading from 4.7.0. The phone can work across all ordinary projects and sessions, including eligible global Agent settings. Archived sessions are read-only. Application data and private workflow execution remain outside this scope. The separate control protocol 8.0, OAP 1.0 and state schema 16 are unchanged.

## Pairing and transport

The authenticated browser starts a link in Internet mode (`rtc`) or IP mode (`lan`). The Host generates a six-digit code. Preserve leading zeros. The QR payload is `OEA3|rtc|code` or `OEA3|lan|IP|port|code`. Each invitation is valid for five minutes and permits at most five initial proof attempts. Binding a phone consumes the invitation.

### Authentication

Each connection starts with `hello` carrying `version` 3 and a fresh phone request ID `rid`. The Host returns `challenge` with a fresh `sid`. Both IDs are 16 random bytes in lowercase hex. The phone sends `proof` and verifies the Host’s `verified` response. These messages bind both IDs and the selected mode.

- First pairing uses SRP-6a with the RFC 5054 3072-bit group and SHA-256. The phone and Host exchange proofs without sending the six-digit code or its digest. The phone generates a separate 32-byte device token encoded as 64 lowercase hex characters.
- On reconnect both sides use HMAC-SHA256 challenge responses keyed by the SHA-256 digest of the token’s ASCII text. The Host keeps this digest in memory for the lifetime of the link.
- [Authentication code](../src/oea/web/mobile_auth.py) defines the handshake fields, transcript and key derivation. Each direction has a separate AES-256-GCM key. A `box` authenticates a single message using its purpose label.

### Internet mode

Both devices use MQTT 3.1.1 over TLS at `broker.emqx.io:8883`. Messages use QoS 0, no retention and the topic prefix `oea/link/v3/`. The phone subscribes to `p/<rid>` before sending `hello` to `discover`. On reconnect it uses `r/<route>` with a keyed address derived from the device credential. Each responding Host listens on `h/<sid>`. The phone verifies up to five distinct challenges independently and uses the first authenticated Host.

Discovery is shared across all unpaired Hosts. A phone checks at most five responding Hosts per round. Proofs from other phones also count toward a Host’s five attempts, so simultaneous first pairings can exhaust an invitation or leave a Host outside the first five responses. Start a fresh link and retry, or use IP mode. Paired devices bypass shared discovery.

After mutual authentication, `offer` and `answer` carry encrypted SDP in `box` with the corresponding purpose label. Both sides use ICE with `stun:stun.miwifi.com:3478` to find a direct UDP path. The [WebRTC transport](../src/oea/web/mobile_rtc.py) accepts one ordered, reliable data channel over SCTP and DTLS. There is no TURN fallback. If the network prevents a direct connection, setup fails.

The phone closes its [signaling](../src/oea/web/mobile_signal.py) connection once the channel opens. The Host listens for reconnections while the link remains enabled. The first data channel frame contains `version` 3 and `token`. Neither the device token nor workbench messages pass through the broker.

### IP mode

The Host listens on one selected non-loopback IP and TCP port. The invitation and status both carry that interface address. `hello`, `challenge`, `proof` and `verified` are newline-delimited JSON on that socket. The Host includes a `box` labeled `pin` in `verified` with the first 16 bytes of the temporary certificate’s SHA-256 digest in lowercase hex. Both sides then upgrade the socket to TLS 1.3. The phone checks certificate validity and the authenticated fingerprint before sending `version` 3 and a `box` labeled `device` containing the token. This mode uses no public signaling or STUN.

### Workbench frames

Both transports use one UTF-8 JSON object per line. Keep client frames below 512 KiB. Text submissions accept up to 65,536 characters. A successful device check replaces any previous connection and returns `type: ready` with `version` and `host`. A rejected connection may return `type: denied` or close.

While idle, send `{"ping":1}` to receive `{"type":"pong"}`. A transport disconnect leaves the pairing in place. The phone can revoke it with `disconnect` and empty arguments. The computer can revoke it independently. A `revoked` frame or Host shutdown ends authorization.

## Calls and replies

Each request has `id` (32 lowercase hexadecimal characters), `op` and an `args` object. Match replies by ID because calls can finish out of order. A `result` frame includes `id` and `result`. An operation `error` includes `id`, `code` and `message`. An `event` includes `kind` and the fields for that event.

The operation tables list argument fields. A question mark denotes an optional field. For each keyed write the Android client sets `key` to the request ID. Retain the original key and arguments for an unconfirmed write within the same pairing. For a non-keyed operation, read current state before deciding what to do. A new pairing does not inherit old keys or provider connections.

Lists return `items` and a continuation `cursor`. Omit the cursor for the first page. Pass back the value unchanged, including its type, until it is null. History and chat pages contain the newest available page in chronological order. Their cursors load earlier items. OEA cursors are integers and provider cursors are strings. Message times are in milliseconds when supplied.

## Workbench operations

| Operation | Arguments | Result or behavior |
| --- | --- | --- |
| `projects`, `models` | `cursor?` | IDs and display names |
| `sessions`, `agents` | `project_id`, `cursor?` | Session archive status or Agent settings and revision |
| `session.create` | `project_id`, `name`, `key` | New session ID and name |
| `agent.update` | `project_id`, `agent_id`, `revision`, one or more of `name`, `description`, `enabled`, `model_ref` | Updated Agent. A null model reference clears the default. Omitted settings survive. Refresh after a revision conflict. |
| `instances`, `members`, `chat` | `project_id`, `session_id`, `cursor?` | Instances, addressable members or public group messages |
| `instance.create` | `project_id`, `session_id`, `agent_id`, `name?`, `key` | New instance identity |
| `chat.send` | `project_id`, `session_id`, `text`, `key`, `mentions?`, `agent_mentions?`, `external_mentions?`, `reply_to?`, `notify_only?` | Message ID, delivery count and issues |
| `watch` | `project_id`, `session_id`, `instance_id?`, or empty arguments | Replace the foreground subscription and return session metadata, or unsubscribe |
| `history` | `project_id`, `session_id`, `instance_id`, `cursor?` | Messages, current or recent run, pending input and available live text |
| `run.send` | `project_id`, `session_id`, `instance_id`, `text`, `key` | Submitted run ID and state |
| `run.cancel` | `project_id`, `session_id`, `instance_id`, `run_id` | Cancellation request and observed state |
| `input.reply` | `project_id`, `session_id`, `instance_id`, `run_id`, `request_id`, `text`, `key` | Answer the original human input request |

Use `members` to map each available target into the correct recipient array. Ordinary instances use `mentions`, managers use Agent IDs in `agent_mentions`, and joined external members use `external_mentions`. A reply links the earlier message. Only explicit recipients receive a directed notification. A saved message may have delivery issues. Read the returned counts and issues before reporting delivery.

## Provider operations

Every provider operation includes `project_id`. Except for `provider.list`, include `provider` set to `codex` or `antigravity`. The Host chooses the CLI and the project’s bound working directory. The device cannot set paths, process arguments or credentials.

| Operation | Additional fields | Result or behavior |
| --- | --- | --- |
| `provider.list` | None | Installation and directory availability, plus setup details |
| `provider.threads` | `cursor?` | Available thread IDs, titles and states |
| `provider.new` | `key` | New thread identity |
| `provider.history` | `thread_id`, `cursor?` | Messages, status, `read_only`, available live text and pending approval |
| `provider.send` | `thread_id`, `text`, `key` | Start or steer a supported turn |
| `provider.stop` | `thread_id` | Request interruption of a managed turn |
| `provider.approve` | `thread_id`, `request_id`, `allow` | Decide the specific pending request |

Use thread IDs returned for this project and provider. Provider processes belong to the pairing and may survive a phone disconnect. Revocation closes these processes. Ordinary OEA runs keep their own lifecycle. See [provider support and desktop limits](../mobile/README.md#provider-setup).

## Event recovery

A `changed` event identifies the affected area and scope. Refresh the matching foreground view. A `delta` carries `instance_id`, `run_id`, `attempt_id`, `sequence` and `text`. Append each sequence once within its attempt. A `provider` or `provider.delta` event identifies the project, provider and thread. Provider fragment sequence numbers belong to that thread.

After reconnecting, restore `watch` for the selected OEA view and read its latest page. For a provider thread, reload `provider.history`. On a sequence gap refresh the snapshot and reconcile later fragments. Ignore replies for abandoned views. Use persisted history and actual terminal state to confirm completion or cancellation. Reading history never requires repeating the original run.

The [link handler](../src/oea/web/mobile.py), [workbench adapter](../src/oea/web/mobile_workspace.py) and [provider adapter](../src/oea/web/mobile_providers.py) define the accepted requests. The mobile link has no general RPC forwarding or control MCP endpoint.
