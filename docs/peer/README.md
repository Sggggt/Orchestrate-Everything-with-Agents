# Peer collaboration

OEA keeps one authoritative host for each project. The control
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

New projects are private. The [offline upgrade](../migration/README.md#peer-collaboration-in-500)
keeps projects from 4.x private and preserves existing device scopes in
schema revisions 18 through 20. A shared project can include every paired
device, only selected devices, or every device except those excluded.

On the project computer, call `peers.sharing` with `project_id`. Its `agents`
list contains each project Agent's `id`, `name`, `allow_chat` and
`allow_mentions`. Call `peers.set_sharing` with the current
`expected_revision`, project visibility, device scope and approval setting.
Supply `agent_access` to replace the interaction grants. Each entry takes
`agent_id` and the two independent booleans. An empty list revokes all
grants. Omitting the field preserves the current selection. A newly created
Agent has neither grant. Pairing a device or sharing a project alone grants
no access to Agents.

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

A project rename or new hosted provider conversation can return `awaiting_approval`. Owners review changes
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
requests in that scope. It cannot proxy another computer. Neither phone
role can change an OEA Agent's definition, model, lifecycle or workspace.
Manage those settings directly on the project computer.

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
| Find an Agent | `agents.list` through `peers.request` | Only Agents granted direct chat appear. Each entry contains the ID, name, description and enabled state. |
| Start a conversation | `session.create` if needed, then `instance.create` | The project computer checks the session and existing Agent. Give each request its own stable key. |
| Continue a conversation | `instances.list`, `instances.history`, `runs.submit`, `inputs.reply`, `runs.cancel` | The host checks the requesting device, conversation and current grant. Only the device's own direct requests can be controlled. |
| Mention a group member | `members.list` and `messages.send` | The group must contain the member and the Agent must have a separate group mention grant. |
| Open a sender's conversation | `messages.open_target` | The host checks the original message, group, current login and direct chat access. A group-only member can reply in the group. |

The project computer runs its own Agents with its own model credentials,
tools, context and budget. Only that computer can create or manage their
definitions. A peer cannot configure a model, supply execution settings,
launch arbitrary workflows, or bind a local Agent to the other computer.
These limits apply to direct messages, group mentions, delegated work and
recovery. Remote requests cannot use the Agent Factory to create new Agents.

The upgrade keeps prior receipts and messages. It cancels pending remote
Agent changes and workspace approvals with reason `AGENT_HOST_ONLY`. Old
cross-device Agent bindings stop accepting work. A prior conversation with
a single verified creator remains associated with that device. Its private
history becomes available when the owner grants chat access. Ambiguous
conversations remain on the project computer.

## Third-party conversations

The bundled Codex, Antigravity and Claude Code adapters support sharing.
DeepSeek Harness and Hermes use the
[optional provider packages](../../integrations/README.md#conversation-providers).
The host checks the installed adapter before offering it for sharing.
For projects on a different computer, a separate workspace compatibility check
applies. See [5.2.4 support](../releases/5.2.4.md). The project computer owns
the sandbox, permissions, tools, files and approval receipts. The program
computer owns the native login and records model usage.
Approve work on the project computer. Choose the [native model connection](../../integrations/README.md#native-model-connections) on the program computer. OEA does not collect login files, test API keys or relay model requests. Network permission covers project commands and
selected business services. A configured model connection is separate.
Changing a session setting requires the program owner's grant and affects
only that conversation. On disconnect, unfinished work remains unconfirmed. The project computer stops owned command trees and withdraws pending approvals. A completed action can be recovered from its original receipt. Disabling or replacing an adapter invalidates its earlier workspace revision. Before updating the program, [check which remote chats can resume](compatibility.md).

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

Codex, Harness and Hermes support native child conversations with the
project's grants. Claude Code and Antigravity disable subagents and background
work in [cross-device workspaces](../releases/5.2.4.md#compatible-main-conversations). Open a verified child conversation from the
parent activity or the conversation header. The dialog preserves the parent
draft and reading position. A remote view is limited to public content and
navigation. The project owner reviews work requests. The program owner manages
login permissions. See [child conversations](../plugins/agent-providers.md#child-conversations)
for the supported native relationships.

## Conversation control

`provider.conversations` keeps its existing `items` and adds `handoffs`. The project computer checks the current project and session. The program computer checks the original binding and the requesting device's access to that program. Both checks apply to history and actions. The original program computer may use its own program. A shared project alone does not grant access to a third party's program.

Use `peers.request` on the project computer connection with `project_id`, `session_id` and `link_id` in `params`. Read `handoff.history` for the current `control` and opaque `revision`. Supply that revision for `handoff.take`, `handoff.release`, `handoff.send`, `handoff.answer`, `handoff.stop` and `handoff.review`. Preserve the idempotency key for a retry of the same write. Re-read history when control changes. Only the holder can request a Git list or patch through this route.

Control belongs to the current connection. Reclaim, disconnect or withdrawal of either share invalidates it. The program computer retains sign-in and the project computer retains tool selection and work approvals. No device can forward control to an unpaired device. Use matching 5.2.4 hosts for handoff and workspace updates.
