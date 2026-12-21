from oea.plugins.providers.activity import activity, joined
from oea.storage.persistence import encode


def acp_tool(key, update, old):
    kind = update.get("kind")
    category = {"execute": "command", "edit": "file", "delete": "file", "move": "file"}.get(kind)
    title = update.get("title") or old.get("title") or "调用工具"
    raw = update.get("rawInput")
    if not category and isinstance(raw, dict) and raw.get("command"):
        category = "command"
    category = category or old.get("kind") or "tool"
    state = {"pending": "running", "in_progress": "running", "completed": "completed",
             "failed": "failed"}.get(update.get("status"), old.get("state") or "running")
    if isinstance(raw, dict) and raw.get("command"):
        command = raw["command"] if isinstance(raw["command"], str) else encode(raw["command"])
        if command not in title:
            title += " · " + command
    parts = []
    for part in update.get("content") or []:
        if part.get("type") == "content" and part["content"]["type"] == "text":
            parts.append(part["content"]["text"])
        elif part.get("type") == "diff":
            parts.append(part["path"])
    # tool_call_update content replaces the previous list. Missing fields stay unchanged.
    body = joined(*parts) if update.get("content") is not None else old.get("text", "")
    output = update.get("rawOutput")
    if category == "command" and isinstance(output, dict) and not parts:
        lines = [output.get(key) for key in ("stdout", "stderr") if isinstance(output.get(key), str)]
        if lines:
            body = joined(*lines)
    if not body:
        body = joined(*(row.get("path") for row in update.get("locations") or []))
    return activity(key, category, title, body, state)
