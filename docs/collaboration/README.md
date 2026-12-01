# collaboration module interface

Durable messages, board read grants, directed delivery and explicit work coordination. Source: [src/oea/collaboration/](../../src/oea/collaboration/).

- `boards.py`: project/session boards, private inboxes, explicit readers and scope checks.
- `messages.py`: free-form content, actual sender, idempotent storage, optional reference/mention issues, delivery facts and read cursors.
- `coordination.py`: reachable members/boards, authorized instance creation/assignment, related result reads, waits and ownership-based cancellation.
- `dependencies.py`: waits for real child work through original LangGraph interrupts, without a second advancement loop.

`MessageSpec` requires only board_id, content and idempotency_key. A valid envelope preserves content before reporting invalid optional recipients/references in issues, without inventing delivery or widening readership. Untargeted messages and notify_only=True do not start idle instances. The default notify_only=False requests handling: an idle recipient accepts a Run through the existing service in the message transaction; busy or persistently waiting recipients receive inbox context at model boundaries without another Run or implicit resume.

mentions contains exact instance IDs; agent_mentions contains definition IDs. Within the session, the Host selects a unique reachable instance, or a unique reachable manager when several exist. A valid exact target takes precedence over that Agent's generic mention. Ambiguity returns RECIPIENT_AMBIGUOUS in issues so callers can select an instance. Project-board Agent sends retain their own session; controllers may select exact instance recipients.

Authenticated control MCP uses Host authority for messaging. Partner configuration governs platform Agent collaboration: the sender's effective grants constrain delivery and the recipient's effective grants constrain automatic model-input injection. Private boards still check read access.

Roles share capability types. New definitions enable a manager with editable generic instructions; manager=None disables it. manager.model_ref=None follows the Agent default, while a reference selects an independent model. New work pins the resolved model; accepted/resumed work retains its snapshot. All platform roles can assign work within partner, project/session, board-read and root-ownership boundaries. The retired can_request field remains readable but no longer gates assignment. Receiving, reading and business completion are separate facts. Messages/material do not grant source-tool execution.

Public operations include boards.create/get/list/set_reader, messages.send/get/list/mark_read/unread and registered coordination capabilities. Discover one operation's exact parameters rather than copying schemas here. deliveries[].run_id identifies accepted directed work. Failed acceptance preserves the notice and WORK_NOT_ACCEPTED issue with the real error code, rolling back that recipient's partial acceptance. Original-key replay reads only the original receipt.

Controller group chat pages session group/private messages together by position, without a board filter. Each message identifies scope, actual recipients and undelivered mentions. Sends default to the session group board; replies retain the original board, without widening private readership for aggregation.

messages.list selects either board_id or session_id. Session aggregation retains original board information and recipient names. messages.mark_read/unread with board_id=None and session_id operate on the session while retaining per-board positions. Batch reads do not advance other sessions/readers or change Agent delivery-read facts. Execution Agent read_messages still uses original boards and explicit private read grants.
