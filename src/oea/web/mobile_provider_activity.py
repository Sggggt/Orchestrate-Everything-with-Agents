"""Display projections for native client item streams and recovered turns."""

from oea.storage.persistence import encode


# Bound each activity preview, so a command's output cannot crowd out all chat history.
PREVIEW = 16384
TRUNCATED = "\n…（仅显示部分输出）"


def clip(text):
    return text if len(text) <= PREVIEW else text[:PREVIEW - len(TRUNCATED)] + TRUNCATED


def joined(*parts):
    return "\n".join(part for part in parts if part)


def activity(key, kind, title, text="", state="running", when=None):
    return {"id": "activity:" + key, "role": "activity", "kind": kind,
            "title": title[:256], "text": clip(text), "state": state, "time": when, "sequence": 1}


def patch_files(changes):
    return "\n".join(change["path"] for change in changes)


def public_text(content):
    return joined(*(item.get("text") for item in content or []
                    if isinstance(item, dict) and item.get("type") in ("text", "inputText", "outputText")))


def codex_activity(turn, item, *, final=True):
    key, kind = f"{turn}-{item['id']}", item["type"]
    state = {"inProgress": "running", "failed": "failed", "declined": "interrupted",
             "cancelled": "interrupted", "interrupted": "interrupted"}.get(
                 item.get("status"), "completed" if final else "running")
    if item.get("error") or item.get("success") is False:
        state = "failed"
    if kind == "commandExecution":
        exit_code = item.get("exitCode")
        title = "执行命令" if exit_code is None else f"执行命令 · 退出码 {exit_code}"
        body = joined(item.get("cwd"), item.get("command"), item.get("aggregatedOutput"))
        category = "command"
    elif kind == "fileChange":
        category, title, body = "file", "修改文件", patch_files(item.get("changes") or [])
    elif kind == "mcpToolCall":
        category, title = "tool", f"{item['server']} · {item['tool']}"
        result = item.get("result") or {}
        body = joined(public_text(result.get("content")), (item.get("error") or {}).get("message"))
    elif kind in ("dynamicToolCall", "collabAgentToolCall"):
        category, title = "tool", item["tool"]
        body = public_text(item.get("contentItems"))
    elif kind == "webSearch":
        category, title, body = "tool", "搜索网页", item.get("query") or ""
    elif kind in ("imageView", "imageGeneration"):
        category, title = "tool", "查看图片" if kind == "imageView" else "生成图片"
        body = item.get("path") or item.get("savedPath") or ""
    elif kind == "reasoning":
        # Only summaries are display content. Never consume raw reasoning items or textDelta.
        category, title, body = "reasoning", "思考摘要", joined(*(item.get("summary") or []))
    elif kind == "plan":
        category, title, body = "plan", "计划", item.get("text") or ""
    elif kind == "contextCompaction":
        category, title, body = "tool", "压缩上下文", ""
    else:
        return None
    return activity(key, category, title, body, state, item.get("startedAtMs"))


CODEX_DELTAS = {
    "item/commandExecution/outputDelta": ("command", "执行命令"),
    "item/fileChange/outputDelta": ("file", "修改文件"),
    "item/reasoning/summaryTextDelta": ("reasoning", "思考摘要"),
    "item/plan/delta": ("plan", "计划"),
    "item/mcpToolCall/progress": ("tool", "MCP"),
}


def plan_text(entries):
    markers = {"pending": "○", "in_progress": "◉", "inProgress": "◉", "completed": "✓"}
    return joined(*(markers.get(e.get("status"), "•") + " " + (e.get("step") or e.get("content") or "")
                    for e in entries))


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
