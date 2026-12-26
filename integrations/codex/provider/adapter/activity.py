from oea.plugins.providers.activity import activity, joined


def patch_files(changes):
    return "\n".join(change["path"] for change in changes)


def public_text(content):
    return joined(*(item.get("text") for item in content or []
                    if isinstance(item, dict) and item.get("type") in ("text", "inputText", "outputText")))


def codex_activity(turn, item, *, final=True, thread_id=None):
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
    elif kind == "subAgentActivity":
        child = item["agentThreadId"]
        return dict(activity(key, "tool", "Agent", "", state, item.get("startedAtMs")), child_ids=[child])
    elif kind in ("dynamicToolCall", "collabAgentToolCall"):
        category, title = "tool", item["tool"]
        body = public_text(item.get("contentItems"))
        if (kind == "collabAgentToolCall" and title == "spawnAgent" and item.get("senderThreadId") == thread_id
                and item.get("receiverThreadIds")):
            return dict(activity(key, category, "Agent", body, state, item.get("startedAtMs")),
                        child_ids=item["receiverThreadIds"])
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
