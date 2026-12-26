"""A minimal ACP 1 CLI for exercising projected provider adapters over real pipes."""

import json
import os
from pathlib import Path
import secrets
import sys


def send(**frame):
    print(json.dumps({"jsonrpc": "2.0", **frame}), flush=True)


def complete(request, text):
    send(method="session/update", params={"sessionId": session, "update": {
        "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}})
    send(id=request, result={"stopReason": "end_turn"})


def verify_options(params):
    assert Path(params["cwd"]).resolve() == Path.cwd()
    bridge, = [server for server in params["mcpServers"] if server["name"] == "oea_chat"]
    assert bridge["command"] and "-I" in bridge["args"] and "-B" in bridge["args"]
    env = {entry["name"]: entry["value"] for entry in bridge["env"]}
    assert env["OEA_PROJECTED_PROVIDER"] == os.environ["OEA_PROJECTED_PROVIDER"]


if __name__ == "__main__":
    product = sys.argv[1]
    assert sys.argv[2] == "acp"
    assert "--dangerously-skip-permissions" not in sys.argv
    if product == "deepseek-harness":
        assert os.environ["DSH_PERMISSION_MODE"] == "workspace-write"
        assert Path(sys.argv[sys.argv.index("--patch") + 1]).is_file()
    session = "chat-" + secrets.token_hex(12)
    pending = {}
    for line in sys.stdin.buffer:
        frame = json.loads(line)
        assert frame["jsonrpc"] == "2.0"
        method, params, rid = frame.get("method"), frame.get("params", {}), frame.get("id")
        if method == "initialize":
            assert params["clientCapabilities"]["subagents"] == {}
            send(id=rid, result={"protocolVersion": 1, "agentCapabilities": {
                "loadSession": True, "sessionCapabilities": {"list": {}, "resume": {}}}})
        elif method == "session/new":
            verify_options(params)
            send(id=rid, result={"sessionId": session})
        elif method == "session/list":
            send(id=rid, result={"sessions": [{"sessionId": session, "cwd": str(Path.cwd())}]})
        elif method == "session/set_mode":
            assert params["modeId"] == "default"
            send(id=rid, result={})
        elif method == "session/prompt":
            assert params["sessionId"] == session
            text = params["prompt"][0]["text"]
            if text == "children":
                child = "child-" + secrets.token_hex(8)
                send(method="session/update", params={"sessionId": session, "update": {
                    "sessionUpdate": "subagent_update", "sessionId": child, "title": "Review",
                    "cwd": str(Path.cwd()), "state": {"state": "running"}}})
                send(method="session/update", params={"sessionId": child, "update": {
                    "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "private draft"}}})
                send(method="session/update", params={"sessionId": child, "update": {
                    "sessionUpdate": "session_message", "senderSessionId": child, "recipientSessionId": session,
                    "messageId": "reply", "content": [{"type": "text", "text": "review ready"}]}})
                complete(rid, "child reported")
                continue
            if text not in ("security", "business"):
                complete(rid, "ok")
                continue
            token = secrets.token_hex(8)
            pending[token] = rid, text
            if text == "security":
                send(id=token, method="session/request_permission", params={
                    "sessionId": session, "toolCall": {"toolCallId": token, "kind": "execute",
                                                       "title": "Confirm local action"},
                    "options": [{"kind": "allow_once", "optionId": "yes", "name": "Allow"},
                                {"kind": "reject_once", "optionId": "no", "name": "Decline"}]})
            else:
                send(id=token, method="elicitation/create", params={
                    "sessionId": session, "mode": "form", "message": "Choose a name",
                    "requestedSchema": {"type": "object", "required": ["name"],
                                        "properties": {"name": {"type": "string", "title": "Name"}}}})
        elif method is None and rid in pending:
            job, kind = pending.pop(rid)
            answer = frame["result"]
            if kind == "security":
                outcome = answer["outcome"]
                granted = outcome.get("outcome") == "selected" and outcome.get("optionId") == "yes"
            else:
                granted = answer["action"] == "accept" and answer["content"]["name"] == "Example"
            complete(job, "allowed" if granted else "denied")
        elif rid is not None:
            send(id=rid, error={"code": -32601, "message": "Unsupported operation"})
