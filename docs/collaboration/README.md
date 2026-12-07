# collaboration module interface

Durable messages, board read grants, directed delivery and explicit work coordination. Source: [src/oea/collaboration/](../../src/oea/collaboration/).

- `boards.py`: project/session boards, private inboxes, explicit readers and scope checks.
- `members.py`: explicit external membership, product names, durable external delivery and acknowledged inbox positions.
- `messages.py`: free-form content, actual sender, idempotent storage, optional reference/mention issues, delivery facts and read cursors.
- `coordination.py`: reachable members/boards, authorized instance creation/assignment, related result reads, waits and ownership-based cancellation.
- `dependencies.py`: waits for real child work through original LangGraph interrupts, without a second advancement loop.

`MessageSpec` requires only board_id, content and idempotency_key. A valid envelope preserves content before reporting invalid optional recipients/references in issues, without inventing delivery or widening readership. Untargeted messages and notify_only=True do not start idle instances. The default notify_only=False requests handling: an idle internal recipient accepts a Run through the existing service in the message transaction; busy or persistently waiting recipients receive inbox context at model boundaries without another Run or implicit resume.

mentions addresses exact ordinary instances. agent_mentions addresses only an existing manager in collaborative mode; no manager means not delivered, with no ordinary-instance fallback. Explicit ordinary-instance and Agent recipients are independent. Content @name is text, not a delivery instruction. reply_to links the original message; add a recipient field to deliver a linked reply and inspect deliveries/issues.

Authenticated control MCP uses Host authority for messaging. Partner configuration governs platform Agent collaboration: the sender's effective grants constrain delivery and the recipient's effective grants constrain automatic model-input injection. Private boards still check read access.

The ordinary default is direct management and one instance per Agent, with no manager. OEA owns a manager’s graph and management-only tools; business capabilities, Skills and plugins are not inherited. Only duties, model/summary, context, budget and partners are configurable. First creation needs two ordinary business instances and no existing manager in the same Agent/session; existing managers may replenish instances. Managers operate only in collaborative mode, and unfinished manager work blocks switching to direct. Read-only access to managed results does not grant unrelated cancellation or business execution rights.

Public operations include boards.create/get/list/set_reader, messages.send/get/list/mark_read/unread and registered coordination capabilities. Discover one operation's exact parameters rather than copying schemas here. deliveries[].run_id identifies accepted directed work. Failed acceptance preserves the notice and WORK_NOT_ACCEPTED issue with the real error code, rolling back that recipient's partial acceptance. Original-key replay reads only the original receipt.

The browser group chat pages session group/private messages together by position, without a board filter. Each message identifies scope, actual recipients and undelivered mentions. Sends default to the session group board; replies retain the original board, without widening private readership for aggregation.

messages.list selects either board_id or session_id. Session aggregation retains original board information and recipient names. messages.mark_read/unread with board_id=None and session_id operate on the session while retaining per-board positions. Batch reads do not advance other sessions/readers or change Agent delivery-read facts. Execution Agent read_messages still uses original boards and explicit private read grants.

Workflows use separate engine-owned instances and private node/member families. They do not enter ordinary group chat, manager rosters or manager creation counts. Host-owned workflow facts are distinct from editable tasks and versioned input evidence. A handoff grants complete business results and artifacts, not the producer's private model instructions or tool trace. Authorized helpers use node-private notifications and original waits; supervisor visibility grants no manager access.

Reply requests use explicit human/agent modes and the shared inputs.list/get/reply operations. Human participation and reply provenance are enforced by the host. See [reply requests and tool choice](../collaboration.md#reply-requests-and-tool-choice).

`collaboration/inputs.py` provides `Inputs.list(project_id, cursor=0, limit=25, mode=None)`, `Inputs.get(request_id, project_id=...)`, and `Inputs.reply(request_id, input, idempotency_key, project_id=...)` through the shared registry. Requests carry original owner and handoff references; accepted replies retain their source. Runtime Agents use their granted wait_for_input tool rather than calling controller operations.

## External collaboration

External Agent products participate as peer chat members while keeping management authorization separate. Explicitly join with `members.join`, discover targets with `members.list`, read the current conversation's durable directed inbox with `members.inbox`, acknowledge with `members.mark_read`, and leave with `members.leave`. Send external member IDs in `external_mentions`. Write user-facing replies directly in chat without a user mention. Existing internal recipient fields retain their meaning. SDK, HTTP and the two control MCP tools share these operations and receipts. See [external chat members](../collaboration.md#external-chat-members) for scope, reconnect, pagination and read semantics.

External identities use persistent registration numbers in the .oea environment: reuse an existing free account first, and register only when existing numbers are occupied. Subagents follow the same rule. Chat history lists one member per account, retains departed members as disabled “left” entries, and never uses conversation hashes as labels. Users read chat directly without being mention recipients. See the [registered identity contract](../collaboration.md#registered-external-identities).
