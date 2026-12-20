"""Project provider-specific continuation state without changing original history."""

import json

from oea.storage.persistence import encode


def with_evidence(message, evidence):
    """Expose assigned read references without changing the saved message body."""
    additions = [label + encode(evidence[key]) for key, label in (
        ("context_refs", "Assigned context references: "),
        ("artifact_ids", "Assigned source artifacts (read_artifact): ")) if evidence.get(key)]
    return {**message, "content": message["content"] + "\n" + "\n".join(additions)} if additions else message


def retained_message(row):
    return with_evidence(json.loads(row["body_json"]), row.get("message_evidence", {}))


def with_images(text, ids):
    return [{"type": "text", "text": text}, *(
        {"type": "oea_image", "artifact_id": identity, "upload": True} for identity in ids)]


def project_message(row, model, run_id):
    message = retained_message(row)
    if row.get("board_text") is not None and row["run_id"] == run_id:
        ids = json.loads(row["reply_source_json"]).get("image_ids")
        if ids:
            message["content"] = with_images(message["content"], ids)
    if message.get("role") != "assistant":
        return message
    # Normalize only the working view of older immutable model receipts.
    if "anthropic_content" in message:
        message["provider_content"] = message.pop("anthropic_content")
    portable = {"role", "content", "tool_calls", "name"}
    calls = message.get("tool_calls", ())
    if set(message) <= portable and all(set(call) <= {"id", "type", "function"} for call in calls):
        return message
    origin = json.loads(row["model_origin"]) if row.get("model_origin") else None
    if origin is not None and len(origin) == 4:
        origin.append("openai")
    target = [model.base_url, model.model, model.credential_ref, model.thinking, model.protocol]
    if origin == target or origin is None and row["run_id"] == run_id:
        return message
    return portable_message(message)


def portable_message(message):
    """Drop route-bound continuation extensions while retaining tool pairing."""
    portable = {"role", "content", "tool_calls", "tool_call_id", "name"}
    result = {key: value for key, value in message.items() if key in portable}
    if message.get("tool_calls"):
        result["tool_calls"] = [{key: value for key, value in call.items() if key in {"id", "type", "function"}} for call in message["tool_calls"]]
    return result
