# Peer collaboration

The 5.0 design keeps one authoritative host for each project. The control
protocol is 9.0. Desktop connections use `oea/peer/1` alongside the Android
`oea/mobile/4` protocol on the same endpoint. No remote management port is
required. See the [interface guide](../peer-ui.md) for the user flows.

## Device identity

An invitation expires after five minutes or five proof attempts. Verification
binds the two endpoint identities. The receiving user must also approve the
connection before either side stores a credential. A device label is local
display text. The encrypted peer vault holds endpoint and outbound keys.
SQLite holds public identities and inbound digests.

Use `peers.invite`, `peers.connect`, `peers.list` and `peers.confirm` to pair.
`peers.update` controls one device. Pause retains pairing and denies incoming
connections. Revocation discards credentials. Unblocking requires fresh pairing.
`peers.pause_all` controls the host. An inactive installation needs no listener.
When resuming, the Host briefly retries the saved address to preserve direct
connections. If the port remains unavailable, connections stay paused.
Free the port and resume again with the existing pairings.

## Project and tool access

New projects are private by default. The [offline upgrade](../migration/README.md#peer-collaboration-in-500) to schema 20 makes
projects from 4.x private and preserves the sharing settings of revisions 18 and 19. Use `peers.sharing` to obtain the current revision
before calling `peers.set_sharing`. Shared projects can include every paired
device, only selected devices, or every device except those excluded.
`peers.provider_sharing` and `peers.set_provider_sharing` manage independent
tool policies with a private default. An explicit tool policy takes precedence
over the global policy.

The project host filters its own catalog before sending it to a collaborator.
Scope changes invalidate affected snapshots. Reconnection reconciles the
catalog even when a notification was missed. Group membership grants access
to that group's public conversation only. Only the machine running a tool
can authorize its local security prompts. Application data remains isolated.

## Requests and receipts

`peers.request` uses a scoped operation on an authenticated connection.
For a write, retain the same 32-character lowercase hexadecimal idempotency
key across retries. A changed payload needs a new intent. Check the original
receipt when the outcome is unknown.

Project asset changes can return `awaiting_approval`. Owners review changes
with `inbox.list` and `inbox.resolve`. Workspace confirmations are separate
from project changes. A workspace decision continues the original suspended
action. Existing conversations and runs retain the project's budget rules.
Remote directory selection, security settings, credentials, permanent project
deletion and sharing controls are never delegated to a collaborator.

Collaborators can start a session or a conversation with an existing Agent
and enter a shared group directly. Leaving stops delivery until the user
chooses to rejoin. Use `peers.outgoing` to review submitted changes after
reconnecting. Acknowledging a decision preserves its receipt and any
conversation it created.

An unrestricted personal phone can decide security prompts for tools hosted
on its computer. A phone limited to selected projects can only see and decide
requests in that scope. It cannot proxy another computer. The workspace owner
can allow future actions on a specific binding from a pending confirmation.
Use `inbox.resolve` with `approve=true`, `always=true` and a confirmed `duration`
(`hour`, `day`, `week` or `permanent`). Only the current request and the
additional pending IDs in `approve_ids` are approved. For `peers.workspace_grant`
with `policy=allow`, provide a duration and explicitly select any pending IDs.
Switch back to `confirm` to revoke unattended execution. Expiry restores
confirmation for new writes and commands.

Pass the returned `cursor` unchanged to `inbox.list` and `peers.outgoing` until
it is null. Inbox cursors order by time and ID. Keep the same `status`
(`all`, `pending`, `processed`), `kind` (`all`, `approval`, `workspace`,
`message`, `notice`, `messages`) and optional `binding` (device, project and
agent IDs in that order) on each page. Unread counts cover the entire
authorized inbox.

## Working in another project

Use `peers.catalog` to select a device and a project. The device ID and
project ID together identify a remote project. Keep the same pair when
opening a cached view. The client discards that view if the next directory
update removes the project.

| Goal | Operation | Ownership |
| --- | --- | --- |
| Start a conversation | `peers.request` with `session.create`, then `instance.create` | The project computer checks the session and existing Agent. |
| Copy an Agent into a binding | `peers.bind` | The original Agent stays in place. The copy uses the project computer's execution environment. |
| Add the copy to a group | `peers.join_agent` | The group host records the member. The Agent's owner controls who can wake it through `peers.agent_wake_policy`. |
| Change a workspace grant | `peers.workspace_grant` | The project computer checks the binding revision. Switching to read-only or removing the binding cancels affected pending actions. |
| Open a sender's conversation | `messages.open_target` | The host checks the original message, group, current login and access before returning a destination. |

The model, its credentials and budget stay on the computer that owns the
Agent. File edits, commands and published files stay on the project computer.
The command session remains bound to the original Agent and run. A long
confirmation waits at a persistent graph interrupt outside the transport
request. Reconnection checks the saved decision before the run continues.

## Third-party conversations

The bundled Codex, Antigravity and Claude Code adapters support sharing.
DeepSeek Harness and Hermes use the
[optional provider packages](../../integrations/README.md#conversation-providers).
The host checks the installed adapter before offering it for sharing.
New conversations start privately. Joining and leaving a group are explicit
[provider operations](../api.md#cross-device-conversations).

Computer-wide [usage sharing](../budgets/README.md#device-sharing) is
independent of project and provider access. Each computer grants access to
specific peers with `usage.configure`. The receiving computer requests only
the granting computer's local totals over `usage.read`.

The projected MCP connection can read its own directed inbox and acknowledge
deliveries in the selected group. It cannot select another group or act for
another recipient. A reply acknowledges only the message it quotes. When the
original window controls a conversation, the request remains in the inbox
and the group shows that status until the recipient acknowledges it.

When the tool reports a verifiable child conversation, open it from the
parent activity or the conversation header. The dialog preserves the parent
draft and reading position. A remote view is limited to public content and
navigation. Local commands, private input and permission prompts stay with
the running computer. See [child conversations](../plugins/agent-providers.md#child-conversations)
for the supported native relationships.
