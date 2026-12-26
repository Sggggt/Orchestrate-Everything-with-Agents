"""Deterministic stream-json peer for projected Claude Code sessions."""

import json
import os
import sys
from uuid import uuid4


def arg(name):
    return sys.argv[sys.argv.index(name) + 1]


def send(packet):
    print(json.dumps(packet), flush=True)


def complete(text):
    send({"type": "assistant", "session_id": session, "message": {
        "content": [{"type": "text", "text": text}]}})
    send({"type": "result", "subtype": "success", "session_id": session})


assert arg("--permission-mode") == "manual"
assert arg("--permission-prompt-tool") == "stdio"
assert "--strict-mcp-config" in sys.argv and arg("--setting-sources") == ""
assert "--dangerously-skip-permissions" not in sys.argv
assert os.environ.get("OEA_PROJECTED_PROVIDER")
assert os.environ["OEA_PROJECTED_PROVIDER"] not in arg("--mcp-config")
server = json.loads(arg("--mcp-config"))["mcpServers"]["oea_chat"]
assert server["type"] == "stdio" and server["command"] and server["args"]
session = arg("--session-id" if "--session-id" in sys.argv else "--resume")
pending = {}
for line in sys.stdin:
    packet = json.loads(line)
    if packet["type"] == "control_request":
        request = packet["request"]
        assert request["subtype"] in {"initialize", "interrupt"}
        send({"type": "control_response", "response": {
            "request_id": packet["request_id"], "subtype": "success", "response": {"models": []}}})
        if request["subtype"] == "interrupt":
            send({"type": "result", "subtype": "interrupted", "session_id": session})
    elif packet["type"] == "control_response":
        response = packet["response"]
        kind = pending.pop(response["request_id"])
        result = response["response"]
        assert response["subtype"] == "success" and "updatedPermissions" not in result
        if result["behavior"] == "allow":
            if kind == "business":
                assert result["updatedInput"]["answers"] == {"Continue?": "Yes"}
            elif kind == "security":
                assert result["updatedInput"] == {"command": "echo example"}
            else:
                assert kind == "edit"
            complete("allowed")
        else:
            assert result["behavior"] == "deny"
            complete("denied")
    else:
        assert packet["type"] == "user" and packet["session_id"] == session
        text = packet["message"]["content"][-1]["text"]
        if text == "business":
            tool, data = "AskUserQuestion", {"questions": [{"question": "Continue?", "header": "Choice",
                "options": [{"label": choice, "description": choice} for choice in ("Yes", "No")], "multiSelect": False}]}
        elif text == "security":
            tool, data = "Bash", {"command": "echo example"}
        elif text in {"outside", "edit"}:
            tool, data = "Write", {"file_path": "../unrelated" if text == "outside" else "note.txt", "content": "example"}
        else:
            complete("ok")
            continue
        token = uuid4().hex
        pending[token] = text
        send({"type": "control_request", "session_id": session, "request_id": token, "request": {
            "subtype": "can_use_tool", "tool_name": tool, "input": data, "tool_use_id": uuid4().hex}})
