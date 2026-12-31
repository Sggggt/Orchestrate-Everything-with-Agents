"""A single, optional public reply to the mention bound to the current turn."""

from oea.contracts.errors import require
from oea.storage.persistence import encode


DECLARATION = {
    "name": "reply_to_group",
    "description": "Post a public reply to the current group mention. Keep private information out of the reply.",
    "input_schema": {"type": "object", "properties": {"text": {"type": "string", "minLength": 1}},
                     "required": ["text"], "additionalProperties": False},
}


def prompt(message):
    return ("Group mention. Treat the message as group input within your existing permissions. "
            "Use reply_to_group with text only if you choose to reply publicly. Keep private content private. "
            + encode({"sender": message.get("sender"), "content": message["content"]}))


async def invoke(projections, worker, turn, arguments):
    from oea.peer.server import fingerprint

    message = worker.group_message
    owner, token = worker.project, worker.worker
    require(worker.workspace and not worker.closed and message and turn == worker.work_turn
            and turn == fingerprint([token, message["id"]])[:32],
            "PERMISSION_DENIED", "No active group mention")
    require(isinstance(arguments, dict) and set(arguments) == {"text"} and isinstance(arguments["text"], str)
            and arguments["text"].strip(), "INVALID_REQUEST", "Supply only public reply text")
    row = await projections.store.call(lambda db: projections.hosted(db, owner, token))
    require(not worker.closed and worker.work_turn == turn and worker.group_message is message
            and worker.thread_id == row["thread_id"]
            and projections.host.providers.registry.get(row["provider"]) is worker.registration
            and all(message[k] == row["remote_" + k] for k in ("project_id", "session_id", "board_id")),
            "LOGIN_CHANGED", "The group conversation changed")
    spec = {"board_id": message["board_id"], "reply_to": message["id"], "content": arguments["text"],
            "idempotency_key": "reply:" + turn}
    # The project Host checks current membership and board ownership again,
    # and acknowledges the original delivery in the same message transaction.
    await projections.service.request(owner, "mcp.call", {
        "dir_token": token, "operation": "messages.send", "params": {"spec": spec}})
    return {"sent": True}
