"""Project-host end of a projected conversation's private control channel."""

from oea.contracts.errors import require
from oea.interfaces.registry import operation_context, provider_thread
from oea.peer.server import check_fields, fingerprint
from oea.storage.persistence import encode, one


OPERATIONS = {"messages.list", "messages.send", "artifacts.read", "results.read"}


class Proxy:
    def __init__(self, projections):
        self.projections = projections
        self.host = projections.host
        self.host.registry.register("peers.projected_mcp", self.forward)

    async def forward(self, route: str, operation: str, params: dict):
        """Route a provider worker's existing stdio MCP connection to its exact group."""
        worker, owner = self.projections.routes.get(route, (None, None))
        context = operation_context.get() or {}
        tid = provider_thread.get()
        require(worker and worker.thread_id and not worker.closed and not context.get("user_initiated")
                and self.host.providers.registry.get(worker.provider) is worker.registration
                and worker.registration.spec.matches(context.get("agent_name") or "")
                and (not tid or tid == worker.thread_id), "PERMISSION_DENIED", "Conversation unavailable")
        token = worker.worker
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
        if local:
            scope = {"project_id": local["local_project_id"], "link_id": token, "board_id": local["remote_board_id"]}
        else:
            scope = await self.host.store.call(lambda db: self.scope(db, peer_id, token))
        pid, board = scope["project_id"], scope["board_id"]
        reader = "projection:" + scope["link_id"]
        if operation == "host.guide":
            area, action = params.get("area"), params.get("action")
            if not area:
                return {"areas": ["messages", "artifacts", "results"]}
            if not action:
                return {"area": area, "actions": [{"action": op.split(".")[1]} for op in sorted(OPERATIONS)
                                                  if op.startswith(area + ".")]}
            require(area + "." + action in OPERATIONS, "PERMISSION_DENIED", "Operation unavailable")
            return self.host.registry.describe(area + "." + action)
        require(operation in OPERATIONS and params.get("project_id", pid) == pid,
                "PERMISSION_DENIED", "Operation unavailable")
        if operation == "messages.send":
            check_fields(params, {"spec"})
            spec = params["spec"]
            check_fields(spec, {"board_id", "content", "reply_to", "topic_id", "idempotency_key",
                                "mentions", "agent_mentions", "external_mentions", "notify_only"})
            require(spec["board_id"] == board and isinstance(spec["idempotency_key"], str)
                    and 0 < len(spec["idempotency_key"]) <= 256, "PERMISSION_DENIED", "Message unavailable")
            spec = dict(spec, idempotency_key=fingerprint([reader, spec["idempotency_key"]]))
            if local:
                result = await self.host.registry.call(operation, {"spec": spec}, agent_name=local["provider"],
                    consumer_id=local["remote_consumer_id"], connection_id=self.host.providers.desktop)
            else:
                result = await self.projections.service.chat.send_as(peer_id, scope["member_id"], spec)
            return {k: result[k] for k in ("id", "position", "board_id", "issues", "reused")}
        if operation == "messages.list":
            check_fields(params, {"project_id", "board_id", "after", "limit", "order", "before", "topic_id"})
            require(params.get("board_id", board) == board, "PERMISSION_DENIED", "Group unavailable")
            query = dict(params, project_id=pid, board_id=board)
            page = await self.host.messages.list(**query)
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
