# Android direct-link protocol 2 (experimental)

[Install and pair](../mobile/README.md) · [中文指南](user-guide.zh-CN.md#android-手机直连) · [Web management routes](web/README.md#management-interface-adapters)

OEA 4.7.0 pairs one Android client with a running Host. The phone can work across all ordinary projects and sessions, including eligible global Agent settings. Archived sessions are read-only. Application data and private workflow execution remain outside this scope. The separate control protocol 8.0, OAP 1.0 and state schema 16 are unchanged.

## Pairing and transport

The authenticated browser starts a temporary TLS 1.3 listener on one selected IP and port. The invitation is `OEA2|IP|port|code`. The 56 hexadecimal characters encode the first 16 bytes of the certificate’s SHA-256 digest followed by a random 12-byte secret. The phone verifies the certificate pin and validity during TLS negotiation. A v1 invitation cannot authorize access.

Each frame is one UTF-8 JSON object followed by a newline. Keep client frames below 512 KiB. Text submissions accept up to 65,536 characters. The phone generates a random 32-byte device token. Both the token and secret use lowercase hexadecimal.

1. On the first connection send `version` equal to 2, `token` and the one-time secret in `pair`. An unused invitation expires after five minutes.
2. Expect `type: ready` with `version` and `host`, or `type: denied`. A successful connection consumes the invitation. To reconnect, send the same version and token without `pair`. The Host keeps only the token digest in memory and replaces the previous connection.
3. While idle, send `{"ping":1}` to receive `{"type":"pong"}`. A transport disconnect leaves the pairing in place. The phone can revoke it with `disconnect` and empty arguments. The computer can revoke it independently. A `revoked` frame or Host shutdown ends authorization.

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

The [listener](../src/oea/web/mobile.py), [workbench adapter](../src/oea/web/mobile_workspace.py) and [provider adapter](../src/oea/web/mobile_providers.py) define the accepted requests. This listener has no general RPC forwarding or control MCP endpoint.
