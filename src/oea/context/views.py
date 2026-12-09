"""Reference views preserve structured status while unloading text bodies."""

import json

from oea.contracts.errors import reported_tool_error
from oea.contracts.measurement import content_integrity, content_view
from oea.storage.persistence import encode


BODY_FIELDS = {"text", "stdout", "stderr", "content"}
STRUCTURED_FIELDS = ("structured_content", "structuredContent")
RESULT_METADATA = {"state", "status", "exit_code", "truncated", "returned_rows", "row_limit", "next_offset"}


def deduplicate_mcp_result(value):
    """Prefer structured data when a plain text block contains the same JSON."""
    if not isinstance(value.get("isError"), bool):
        return value
    blocks = value.get("content")
    if not isinstance(blocks, list) or len(blocks) != 1:
        return value
    block = blocks[0]
    if (not isinstance(block, dict) or block.keys() != {"type", "text"}
            or block["type"] != "text" or not isinstance(block["text"], str)):
        return value
    structured = [value[field] for field in STRUCTURED_FIELDS if isinstance(value.get(field), dict)]
    if not structured:
        return value
    try:
        rendered = json.loads(block["text"])
        if any(rendered == payload and encode(rendered) == encode(payload) for payload in structured):
            return {key: item for key, item in value.items() if key != "content"}
    except (ValueError, RecursionError):
        pass  # Non-JSON or nonfinite text can carry independent information.
    return value


def deduplicate_skills(messages):
    """Keep one visible body per immutable Skill source, retaining paired receipts."""
    reads, seen, result = set(), set(), []
    contracts, schema_reads = set(), set()
    for message in messages:
        for call in message.get("tool_calls", ()):
            reads.discard(call["id"])
            schema_reads.discard(call["id"])
            if call["function"]["name"] == "read_skill":
                reads.add(call["id"])
            if call["function"]["name"] == "tool_guide":
                schema_reads.add(call["id"])
        if message["role"] == "tool" and message.get("tool_call_id") in reads:
            value = json.loads(message["content"])
            if isinstance(value, dict) and value.get("reference") and value.get("text"):
                if value["reference"] in seen:
                    value = {key: item for key, item in value.items() if key != "text"}
                    message = {**message, "content": encode({**value, "already_in_context": True})}
                else:
                    seen.add(value["reference"])
        if message["role"] == "tool" and message.get("tool_call_id") in schema_reads:
            value = json.loads(message["content"])
            if isinstance(value, dict) and value.get("contract_hash") and not value.get("isError"):
                contract = value["contract_hash"]
                if contract in contracts and any(key in value for key in ("parameters", "schema", "description")):
                    value = {key: item for key, item in value.items() if key not in {"parameters", "schema", "description"}}
                    message = {**message, "content": encode({**value, "already_in_context": True})}
                contracts.add(contract)
        result.append(message)
    return result


def tool_reference(value, reference):
    if not isinstance(value, dict):
        return {"content_view": content_view("excerpt", source_ref=reference)}
    result = {key: item for key, item in value.items() if key not in BODY_FIELDS or not isinstance(item, str)}
    for field in STRUCTURED_FIELDS:
        structured = value.get(field)
        if not isinstance(structured, dict):
            continue
        if not isinstance(value.get("isError"), bool):
            if field == "structuredContent":
                result[field] = {key: item for key, item in structured.items()
                                 if key not in BODY_FIELDS or not isinstance(item, str)}
            continue
        metadata = {key: structured[key] for key in RESULT_METADATA & structured.keys()
                    if type(structured[key]) in {int, bool, type(None)}
                    or isinstance(structured[key], str) and len(structured[key]) <= 128}
        result.pop(field)
        if metadata:
            result[field] = metadata
        if structured.get("truncated") is True and "content_view" not in value:
            result["truncated"] = True
    if value.get("isError") and "error" not in result:
        error = reported_tool_error(value)
        if error is not None:
            result["error"] = error
    blocks = value.get("content")
    if isinstance(blocks, list):
        retained = [item for item in blocks if not isinstance(item, dict) or item.get("type") != "text"]
        if retained:
            result["content"] = retained
        else:
            result.pop("content", None)
    integrity, complete = content_integrity(result)
    current = value.get("content_view")
    source = current.get("source_ref") if isinstance(current, dict) else None
    source = source or reference
    result["content_view"] = content_view("excerpt", integrity=integrity, source_ref=source, source_complete=complete)
    return result


def reference_message(message, row):
    reference = {"kind": "history", "id": row["id"], "after": row["position"] - 1, "read_operation": "read_history", "limit": 1}
    content = message.get("content")
    if message.get("provider_content"):
        return message
    if not isinstance(content, str) or not content:
        return message
    if message["role"] == "tool":
        try:
            value = json.loads(content)
        except ValueError:
            value = content
        body = tool_reference(value, reference)
    else:
        body = {"content_view": content_view("excerpt", source_ref=reference)}
    # Tool identities and arguments are preserved verbatim on the assistant.
    return {**message, "content": encode(body)}


def unresolved(group, *, states=True):
    for message in group:
        if message["role"] != "tool" or not isinstance(message.get("content"), str):
            continue
        try:
            value = json.loads(message["content"])
        except ValueError:
            continue
        if isinstance(value, dict):
            state, error = value.get("state"), value.get("error")
            if (states and isinstance(state, str) and state in {"intent", "dispatched", "needs_review", "starting", "running", "unknown"}
                or isinstance(error, dict) and error.get("code") == "OUTCOME_UNCERTAIN" or value.get("unresolved_actions")):
                return True
    return False


def activity_group(group, records):
    """Deterministic fallback evidence; every omitted body retains its original link."""
    evidence = []
    for message, row in zip(group, records):
        item = {"history_id": row["id"], "after": row["position"] - 1, "role": message["role"]}
        item.update(row.get("message_evidence", {}))
        if message.get("tool_calls"):
            item["calls"] = [{"id": call["id"], "tool": call["function"]["name"]} for call in message["tool_calls"]]
        if message["role"] == "tool":
            item["tool_call_id"] = message["tool_call_id"]
            try:
                value = json.loads(message["content"])
            except (ValueError, TypeError):
                value = {}
            if isinstance(value, dict):
                item["result"] = {key: value[key] for key in ("isError", "state", "exit_code", "termination", "error", "artifact", "artifact_id", "path", "sha256", "deleted", "output_refs", "reference", "content_view") if key in value}
        if message.get("content"):
            item["excerpt"] = str(message["content"])[:320]
        evidence.append(item)
    return {"role": "user", "content": "Persisted activity after working memory (evidence only; use read_history for full records):\n" + encode(evidence)}
