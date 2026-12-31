"""Project-host end of a projected conversation's private control channel."""

from oea.collaboration.members import mention_summary
from oea.collaboration.wakes import acknowledge
from oea.contracts.errors import require
from oea.interfaces.registry import operation_context, provider_thread
from oea.peer.server import check_fields, fingerprint
from oea.plugins.providers.workspace import WorkspaceTools
from oea.storage.persistence import encode, event, one, rows


OPERATIONS = {"messages.list", "messages.send", "members.inbox", "members.mark_read", "artifacts.read", "results.read"}


class Proxy:
    def __init__(self, projections):
        self.projections = projections
        self.host = projections.host
        self.host.registry.register("peers.projected_mcp", self.forward)
        self.host.registry.register("peers.projected_workspace", self.workspace)

    def client(self, route):
        worker, owner = self.projections.routes.get(route, (None, None))
        context = operation_context.get() or {}
        tid = provider_thread.get()
        require(worker and not worker.closed and not context.get("user_initiated")
                and self.host.providers.registry.get(worker.provider) is worker.registration
                and worker.registration.spec.matches(context.get("agent_name") or "")
                and (not tid or tid == worker.thread_id), "PERMISSION_DENIED", "Conversation unavailable")
        return worker, owner

    async def workspace(self, route: str, operation: str, params: dict):
        """Only the bound worker can request project tools. Group membership is independent."""
        worker, owner = self.client(route)
        require(operation in {"workspace.list", "workspace.call"} and worker.workspace and worker.workspace.get("build")
                and worker.registration.spec.workspace.transport in {"mcp", "hybrid"},
                "PERMISSION_DENIED", "No project environment")
        await self.host.store.call(lambda db: self.projections.registration(db, owner, worker.provider))
        turn = worker.work_turn
        async def callback(action, **arguments):
            return await self.projections.workspace_call(worker, turn, dict(action=action, **arguments))
        environment = worker.workspace["environment"]
        if turn and worker.group_message:
            from oea.plugins.providers.group_reply import DECLARATION
            environment = {"tools": [*environment["tools"], DECLARATION]}
        tools = WorkspaceTools(environment, callback, preferred=worker.workspace.get("preferred_tools", ()))
        if operation == "workspace.list":
            check_fields(params, set())
            return {"tools": tools.declarations()}
        require(set(params) == {"name", "arguments", "identity"} and turn and worker.thread_id,
                "PERMISSION_DENIED", "No active turn")
        return await tools.mcp(**params)

    async def forward(self, route: str, operation: str, params: dict):
        """Route a provider worker's existing stdio MCP connection to its exact group."""
        worker, owner = self.client(route)
        token = worker.worker
        require(worker.thread_id, "PERMISSION_DENIED", "No active thread")
        row = await self.host.store.call(lambda db: self.projections.hosted(db, owner, token))
        require(row["thread_id"] == worker.thread_id and row["provider"] == worker.provider,
                "PERMISSION_DENIED", "Conversation changed")
        if row["local_project_id"]:
            return await self.dispatch(owner, token, operation, params, local=row)
        return await self.projections.service.request(owner, "mcp.call", {
            "dir_token": token, "operation": operation, "params": params})

    def scope(self, db, peer_id, token):
        row = one(db, """SELECT l.local_project_id AS project_id,l.local_session_id AS session_id,
                  l.id AS link_id,m.id AS member_id,b.id AS board_id
                  FROM remote_provider_links l JOIN remote_session_members m
                  ON m.peer_id=l.remote_peer_id AND m.remote_ref_id=l.remote_dir_token
                  AND m.session_id=l.local_session_id AND m.member_kind='remote_provider' AND m.left_at IS NULL
                  JOIN boards b ON b.session_id=m.session_id AND b.scope='session'
                  WHERE l.remote_peer_id=? AND l.remote_dir_token=? AND l.state='active'""", (peer_id, token))
        require(row, "NOT_FOUND", "Conversation unavailable")
        self.projections.service.chat.member(db, peer_id, row["session_id"], row["member_id"])
        return row

    async def dispatch(self, peer_id, token, operation, params, *, local=None):
        def current(db):
            if not local:
                return self.scope(db, peer_id, token)
            row = self.projections.hosted(db, peer_id, token)
            require(row["member_id"], "PERMISSION_DENIED", "Join this group before using group tools")
            return {"project_id": row["local_project_id"], "session_id": row["remote_session_id"],
                    "link_id": token, "board_id": row["remote_board_id"], "member_id": row["member_id"]}
        scope = await self.host.store.call(current)
        if operation == "host.guide":
            area, action = params.get("area"), params.get("action")
            if not area:
                return {"areas": ["messages", "members", "artifacts", "results"]}
            if not action:
                return {"area": area, "actions": [{"action": op.split(".")[1]} for op in sorted(OPERATIONS)
                                                  if op.startswith(area + ".")]}
            require(area + "." + action in OPERATIONS, "PERMISSION_DENIED", "Operation unavailable")
            return self.host.registry.describe(area + "." + action)
        require(operation in OPERATIONS and params.get("project_id", scope["project_id"]) == scope["project_id"],
                "PERMISSION_DENIED", "Operation unavailable")
        if operation.startswith("members."):
            require(params.get("session_id", scope["session_id"]) == scope["session_id"],
                    "PERMISSION_DENIED", "Group unavailable")
        result = await self.execute(operation, params, scope, local, peer_id, current)
        def summary(db):
            require(current(db) == scope, "LOGIN_CHANGED", "Conversation changed")
            return mention_summary(db, "SELECT ?", (scope["member_id"],))
        mentions = await self.host.store.call(summary)
        return dict(result, unread_mentions=mentions) if mentions else result

    async def execute(self, operation, params, scope, local, peer_id, current):
        pid, board = scope["project_id"], scope["board_id"]
        reader = "projection:" + scope["link_id"]
        if operation == "members.mark_read":
            check_fields(params, {"project_id", "session_id", "position"})
            position = params.get("position")
            require(type(position) is int and 0 <= position < 2**63, "INVALID_REQUEST", "Use a delivered position")
            def mark(db):
                require(current(db) == scope, "LOGIN_CHANGED", "Conversation changed")
                require(not position or one(db, """SELECT 1 FROM participant_deliveries d
                    JOIN messages m ON m.id=d.message_id WHERE d.member_id=? AND m.board_id=? AND m.position=?""",
                    (scope["member_id"], board, position)), "INVALID_REQUEST", "Use a delivered position")
                changed = acknowledge(db, scope, position=position)
                if changed:
                    event(db, "member.read", project_id=pid, session_id=scope["session_id"],
                          data={"member_id": scope["member_id"], "position": position})
                return changed
            changed = await self.host.store.call(mark, transaction=True)
            if changed:
                self.host.providers.acknowledge(changed)
                self.host.notify()
                self.projections.service.chat.changed(scope["session_id"])
            return {"position": position}
        if operation == "messages.send":
            check_fields(params, {"spec"})
            spec = params["spec"]
            check_fields(spec, {"board_id", "content", "reply_to", "topic_id", "idempotency_key",
                                "mentions", "agent_mentions", "external_mentions", "notify_only"})
            require(spec["board_id"] == board and isinstance(spec["idempotency_key"], str)
                    and 0 < len(spec["idempotency_key"]) <= 256, "PERMISSION_DENIED", "Message unavailable")
            if not local and spec["idempotency_key"].startswith("reply:"):
                turn = spec["idempotency_key"][6:]
                delivery = await self.host.store.call(lambda db: one(db, """SELECT l.remote_dir_token
                    FROM provider_work_turns t JOIN remote_provider_links l ON t.link_id=l.id
                    JOIN participant_deliveries d ON d.member_id=? JOIN messages m ON m.id=d.message_id
                    WHERE t.link_id=? AND t.turn_id=? AND t.state='active' AND m.id=? AND m.board_id=?
                    AND m.notify_only=0""", (scope["member_id"], scope["link_id"], turn, spec.get("reply_to"), board)))
                require(delivery and fingerprint([delivery["remote_dir_token"], spec["reply_to"]])[:32] == turn,
                        "PERMISSION_DENIED", "Group mention unavailable")
            spec = dict(spec, idempotency_key=fingerprint([reader, spec["idempotency_key"]]))
            if local:
                result = await self.host.registry.call(operation, {"spec": spec}, agent_name=local["provider"],
                    consumer_id=local["remote_consumer_id"], connection_id=self.host.providers.desktop, origin_peer_id=peer_id)
            else:
                result = await self.projections.service.chat.send_as(peer_id, scope["member_id"], spec)
            return {k: result[k] for k in ("id", "position", "board_id", "issues", "reused")}
        if operation in ("messages.list", "members.inbox"):
            if operation == "messages.list":
                check_fields(params, {"project_id", "board_id", "after", "limit", "order", "before", "topic_id"})
                require(params.get("board_id", board) == board, "PERMISSION_DENIED", "Group unavailable")
                query = dict(params, project_id=pid, board_id=board)
                page = await self.host.messages.list(**query)
            else:
                check_fields(params, {"project_id", "session_id", "after", "limit"})
                query = dict(params, project_id=pid, session_id=scope["session_id"])
                after, limit = params.get("after"), params.get("limit", 25)
                require((after is None or type(after) is int and 0 <= after < 2**63)
                        and type(limit) is int and 1 <= limit <= 100, "INVALID_REQUEST", "Use a bounded inbox page")
                def inbox(db):
                    items = rows(db, """SELECT m.* FROM messages m
                        JOIN participant_deliveries d ON d.message_id=m.id WHERE d.member_id=? AND m.board_id=?
                        AND m.position>? AND (?=0 OR d.read_at IS NULL) ORDER BY m.position LIMIT ?""",
                        (scope["member_id"], board, after or 0, int(after is None), limit + 1))
                    pos = items[min(limit, len(items)) - 1]["position"] if items else after or 0
                    return {"items": [self.host.messages.receipt(db, item) for item in items[:limit]],
                            "next_position": pos, "cursor": pos if len(items) > limit else None}
                page = await self.host.store.call(inbox, transaction="read")
            page["items"] = [{k: item[k] for k in ("id", "position", "content", "reply_to", "created_at", "artifact_ids")}
                             | {"sender": item["source"].get("name")} for item in page["items"]]
            if len(encode(page)) > 16384:
                return await self.host.results.issue(operation, query, page, reader, characters=16384)
            return page
        if operation == "results.read":
            check_fields(params, {"project_id", "result_ref", "json_pointer", "offset", "limit"})
            return await self.host.registry.call(operation, dict(params, project_id=pid), consumer_id=reader)
        check_fields(params, {"project_id", "artifact_id", "offset", "limit"})
        attached = await self.host.store.call(lambda db: one(db, """SELECT 1 FROM message_artifacts a
            JOIN messages m ON m.id=a.message_id WHERE m.board_id=? AND a.artifact_id=?""",
            (board, params["artifact_id"])))
        require(attached, "NOT_FOUND", "Attachment unavailable")
        data = await self.host.artifacts.read(**dict(params, project_id=pid))
        return {k: data[k] for k in ("text", "offset", "next_offset", "offset_unit")}
