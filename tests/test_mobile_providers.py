"""Exercise the paired adapter with real pipes and deterministic CLI peers."""

import asyncio
import base64
from io import BytesIO
import json
import os
import secrets
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def peer(acp):
    def send(**frame):
        if acp:
            frame["jsonrpc"] = "2.0"
        print(json.dumps(frame), flush=True)

    def update(kind, text):
        send(method="session/update", params={"sessionId": tid, "update": {
            "sessionUpdate": kind, "content": {"type": "text", "text": text}}})

    def acp_event(event, **data):
        send(method="session/update", params={"sessionId": tid, "update": {"sessionUpdate": event, **data}})

    def complete(text):
        if acp:
            update("agent_message_chunk", text)
            for job in jobs:
                send(id=job, result={"stopReason": "end_turn"})
            jobs.clear()
        else:
            send(method="item/completed", params={**turn, "item": {
                "type": "agentMessage", "id": "answer", "text": "part " + text}})
            send(method="turn/completed", params={**turn, "turn": {"id": "turn", "status": "completed"}})

    jobs = []
    folder = os.getcwd()
    options = [{"id": key, "type": "select", "currentValue": values[0],
                "options": [{"name": v, "value": v} for v in values]} for key, values in
               (("model", ["base", "advanced"]), ("thought_level", ["low", "high"]),
                ("mode", ["default", "plan", "auto"]))]
    for line in sys.stdin.buffer:
        frame = json.loads(line)
        assert (frame.get("jsonrpc") == "2.0") == acp
        method, params, rid = frame.get("method"), frame.get("params", {}), frame.get("id")
        assert params.get("cwd", folder) == folder
        if method == "initialize":
            send(id=rid, result={"protocolVersion": 1, "agentCapabilities": {
                "loadSession": True, "promptCapabilities": {"image": True}, "sessionCapabilities": {"list": {}}}} if acp else {})
        elif method == "initialized":
            continue
        elif method == "skills/list":
            assert params["cwds"] == [folder]
            send(id=rid, result={"data": [{"cwd": folder, "skills": [
                {"name": "review", "enabled": True, "description": "Review", "path": "internal"},
                {"name": "disabled", "enabled": False}]}]})
        elif method == "model/list":
            send(id=rid, result={"data": [{"model": key, "displayName": key, "isDefault": key == "base",
                "defaultReasoningEffort": "low",
                "supportedReasoningEfforts": [{"reasoningEffort": v} for v in levels]}
                for key, levels in (("base", ["low"]), ("advanced", ["low", "high"]))]})
        elif method == "thread/unsubscribe":
            send(id=rid, result={"status": "unsubscribed"})
        elif method == "thread/list" and params.get("sourceKinds"):
            assert params["sourceKinds"] == ["subAgentThreadSpawn"] and params["cwd"] == folder
            entries = []
            for prefix, owner, cwd in (("child", tid, folder), ("nested", "child:" + tid, folder),
                                       ("other", "different", folder), ("outside", tid, str(Path(folder).parent))):
                entries.append({"id": prefix + ":" + tid, "cwd": cwd, "agentNickname": prefix,
                                "status": {"type": "active"}, "parentThreadId": owner})
            send(id=rid, result={"data": entries})
        elif method in ("session/list", "thread/list"):
            field = "sessionId" if acp else "id"
            batch = [{field: key, "cwd": folder} for key in ("past", "busy", "external", "moved", "review")]
            if acp:
                batch.extend({field: path.stem, "cwd": folder} for path in Path(folder).glob("*.acp"))
            batch.append({field: "foreign", "cwd": str(Path(folder).parent)})
            send(id=rid, result={"sessions" if acp else "data": batch})
        elif method in ("thread/read", "thread/resume", "thread/start"):
            tid = params.get("threadId", secrets.token_hex(8))
            if tid == "outside" and method == "thread/read":
                send(id=rid, result={"thread": {"id": tid, "cwd": folder, "status": {"type": "active"}}})
                continue
            if ":" in tid:
                assert method == "thread/read" and params["includeTurns"] is False
                prefix, root = tid.split(":", 1)
                owner = {"nested": "child:" + root, "cycle": tid, "fork": None}.get(prefix, root)
                thread = {"id": tid, "agentNickname": prefix, "status": {"type": "active"},
                          "cwd": str(Path(folder).parent) if prefix == "outside" else folder}
                if prefix == "child":
                    thread["source"] = {"subAgent": {"thread_spawn": {"parent_thread_id": owner, "depth": 1}}}
                elif prefix in {"fork", "ambiguous"}:
                    thread["forkedFromId"] = root
                    if prefix == "ambiguous":
                        thread["parentThreadId"] = root
                else:
                    thread["parentThreadId"] = owner
                send(id=rid, result={"thread": thread})
                continue
            if method != "thread/read":
                assert params["approvalsReviewer"] == "user" and params["sandbox"] == "read-only"
                assert tid not in ("busy", "moved", "external")
                window = params.get("config", {}).get("model_context_window")
            send(id=rid, result={"thread": {"id": tid, "cwd": str(Path(folder).parent) if tid == "moved" else folder,
                                           "status": {"type": "notLoaded"}}})
        elif method == "thread/turns/list":
            first = not params.get("cursor")
            target = params["threadId"]
            if target == "unreadable":
                send(id=rid, result={"data": [{"id": "legacy", "status": "completed", "items": []}]})
                continue
            if ":" in target:
                if first:
                    send(method="item/agentMessage/delta", params={"threadId": target, "itemId": "live", "delta": "progress"})
                send(id=rid, result={"data": [{"id": "step", "status": "inProgress", "items": [
                    {"id": "input", "type": "userMessage", "content": [{"type": "text", "text": "private input"}]},
                    {"id": "cmd", "type": "commandExecution", "command": "private command", "status": "completed"},
                    {"id": "draft", "type": "agentMessage", "text": "private draft", "phase": "commentary"},
                    {"id": "reply", "type": "agentMessage", "text": "report" if first else "earlier", "phase": "final_answer"}
                ]}], "nextCursor": "previous" if first else None})
                continue
            if target == "family":
                send(id=rid, result={"data": [{"id": "turn", "status": "completed", "items": [
                    {"type": "collabAgentToolCall", "tool": "spawnAgent", "senderThreadId": target, "id": "call",
                     "receiverThreadIds": ["child:family"], "agentsStates": {}, "status": "completed"}]}]})
                continue
            if tid == "review":
                send(id=rid, result={"data": [{"id": "old", "status": "completed", "items": [
                    {"type": "reasoning", "id": "summary", "summary": ["visible"], "content": ["private"]},
                    {"type": "commandExecution", "id": "cmd", "command": "test", "aggregatedOutput": "output",
                     "status": "completed", "exitCode": 0}]}]})
                continue
            send(id=rid, result={"data": [{"id": "last" if first else "first",
                "status": {"busy": "inProgress", "external": "interrupted"}.get(tid, "completed"), "items": [
                    {"id": "response", "type": "agentMessage", "text": "newer" if first else "older"}]}],
                "nextCursor": "more" if first else None})
        elif method == "session/load":
            tid = params["sessionId"]
            assert ("--dangerously-skip-permissions" in sys.argv) == tid.startswith("turbo-")
            update("user_message_chunk", "question")
            if tid == "review":
                acp_event("tool_call", toolCallId="review", title="Test", kind="execute", status="in_progress")
                acp_event("tool_call_update", toolCallId="review", status="completed")
                options[-1]["currentValue"] = "auto"
                send(id=rid, result={"configOptions": options})
                continue
            update("agent_message_chunk", "one")
            update("agent_message_chunk", " two")
            send(id=rid, result={"configOptions": options} if Path(tid + ".acp").is_file() else {})
        elif method == "session/new":
            tid = ("turbo-" if "--dangerously-skip-permissions" in sys.argv else "regular-") + secrets.token_hex(8)
            Path(tid + ".acp").touch()
            acp_event("available_commands_update", availableCommands=[{"name": "goal", "description": "Goal"}])
            send(id=rid, result={"sessionId": tid, "configOptions": options})
        elif method == "session/set_mode":
            assert params["modeId"] == "default"
            options[-1]["currentValue"] = "default"
            send(id=rid, result={})
        elif method == "session/set_config_option":
            slot = next(c for c in options if c["id"] == params["configId"])
            slot["currentValue"] = params["value"]
            if slot["id"] == "model":
                send(method="session/update", params={"sessionId": tid, "update": {
                    "sessionUpdate": "usage_update", "used": 0, "size": 4096}})
            send(id=rid, result={"configOptions": options})
        elif method == "session/prompt":
            tid = params["sessionId"]
            jobs.append(rid)
            if params["prompt"][-1]["type"] == "image":
                block = params["prompt"][-1]
                assert block["mimeType"] == "image/png" and base64.b64decode(block["data"]).startswith(b"\x89PNG")
                complete("image accepted")
                continue
            if params["prompt"][0]["text"].startswith("OEA group mention"):
                complete("handled " + tid)
                continue
            if params["prompt"][0]["text"] == "stream":
                acp_event("available_commands_update", availableCommands=[{"name": "test", "description": "Run"}])
                update("agent_message_chunk", "Intro")
                update("agent_thought_chunk", "Short ")
                update("agent_thought_chunk", "summary")
                acp_event("tool_call", toolCallId="exec", title="Test", kind="execute", status="in_progress")
                acp_event("tool_call_update", toolCallId="exec", status="completed",
                          content=[{"type": "content", "content": {"type": "text", "text": "output"}}])
                complete("complete")
                continue
            if len(jobs) == 1:
                send(method="session/update", params={"sessionId": tid, "update": {
                    "sessionUpdate": "usage_update", "used": 100, "size": 4096}})
                update("agent_message_chunk", "part ")
                send(id="approval", method="session/request_permission", params={"sessionId": tid,
                    "toolCall": {"title": "edit"}, "options": [
                        {"kind": kind, "optionId": value} for kind, value in
                        (("allow_always", "all"), ("allow_once", "yes"), ("reject_once", "no"))]})
        elif method == "turn/start":
            tid = params["threadId"]
            if params["input"][-1]["type"] == "image":
                assert params["input"][-1]["url"].startswith("data:image/png;base64,iVBOR")
                turn = {"threadId": tid, "turnId": "turn"}
                send(id=rid, result={"turn": {"id": "turn"}})
                send(method="turn/started", params={"threadId": tid, "turn": {"id": "turn"}})
                if params["input"][0]["type"] == "text":
                    send(method="item/completed", params={**turn, "item": {
                        "type": "userMessage", "id": "input", "content": params["input"]}})
                complete("image accepted")
                continue
            if params["input"][0]["text"] == "check controls":
                assert params["model"] == "advanced" and params["effort"] == "high"
                assert params["sandboxPolicy"]["type"] == "workspaceWrite"
            turn = {"threadId": tid, "turnId": "turn"}
            send(id=rid, result={"turn": {"id": "turn"}})
            send(method="turn/started", params={"threadId": tid, "turn": {"id": "turn"}})
            if params["input"][0]["text"] == "verify restored settings":
                assert params["model"] == "advanced" and params["effort"] == "high"
                assert params["sandboxPolicy"]["type"] == "workspaceWrite"
                assert params["approvalsReviewer"] == "auto_review" and window == 8192
                complete("settings applied")
                continue
            if params["input"][0]["text"].startswith("OEA group mention"):
                complete("handled " + tid)
                continue
            if params["input"][0]["text"] == "check projected workspace":
                assert params["sandboxPolicy"] == {"type": "workspaceWrite", "writableRoots": [folder],
                    "networkAccess": False, "excludeTmpdirEnvVar": True, "excludeSlashTmp": True}
                complete("workspace verified")
                continue
            if params["input"][0]["text"] == "private":
                complete("private response")
                continue
            if params["input"][0]["text"] == "start":
                send(method="item/started", params={**turn, "item": {
                    "id": "unfinished", "type": "commandExecution", "command": "test"}})
            if params["input"][0]["text"] == "$review change":
                assert params["input"][1] == {"type": "skill", "name": "review", "path": "internal"}
                assert params["approvalsReviewer"] == "auto_review" and params["sandboxPolicy"]["type"] == "readOnly"
                send(method="item/reasoning/textDelta", params={**turn, "itemId": "think", "delta": "private"})
                send(method="item/reasoning/summaryTextDelta", params={**turn, "itemId": "think", "delta": "visible"})
                send(method="item/completed", params={**turn, "item": {
                    "id": "think", "type": "reasoning", "summary": ["visible"], "content": ["private"]}})
                command = {"id": "exec", "type": "commandExecution", "command": "test"}
                send(method="item/started", params={**turn, "item": command})
                send(method="item/commandExecution/outputDelta", params={**turn, "itemId": "exec", "delta": "out"})
                send(method="item/completed", params={**turn, "item": {
                    **command, "status": "completed", "exitCode": 0, "aggregatedOutput": "output"}})
                send(method="item/started", params={**turn, "item": {
                    "id": "tool", "type": "mcpToolCall", "server": "fixture", "tool": "inspect"}})
                send(id=0, method="mcpServer/elicitation/request", params={**turn, "turnId": None, "serverName": "fixture",
                    "message": "Allow?", "mode": "form", "requestedSchema": {"type": "object", "properties": {}},
                    "_meta": {"codex_approval_kind": "mcp_tool_call", "persist": ["session", "always"],
                              "tool_params": {"authorization": "private"}}})
                continue
            if params["input"][0]["text"] == "mcp approval":
                send(id=5, method="mcpServer/elicitation/request", params={**turn, "turnId": None,
                    "serverName": "fixture", "mode": "form", "message": "Use tool?",
                    "requestedSchema": {"type": "object", "properties": {}},
                    "_meta": {"codex_approval_kind": "mcp_tool_call", "persist": ["session"]}})
                continue
            if params["input"][0]["text"] == "mcp form":
                send(id=7, method="mcpServer/elicitation/request", params={**turn,
                    "serverName": "fixture", "mode": "form", "message": "Optional fields",
                    "requestedSchema": {"type": "object", "properties": {"note": {"type": "string"}}},
                    "_meta": {"codex_approval_kind": "mcp_tool_call"}})
                continue
            if params["input"][0]["text"] == "unsupported":
                send(id=3, method="mcpServer/elicitation/request", params={**turn, "turnId": "other",
                    "serverName": "fixture", "message": "Expired", "mode": "form",
                    "requestedSchema": {"type": "object", "properties": {}}})
                send(id=4, method="mcpServer/elicitation/request", params={**turn,
                    "serverName": "fixture", "message": "Unsupported", "mode": "openai/form",
                    "requestedSchema": {"type": "object", "properties": {"nested": {"type": "object"}}}})
                continue
            if params["input"][0]["text"] == "questions":
                send(id=1, method="mcpServer/elicitation/request", params={**turn, "serverName": "fixture",
                    "message": "Number", "mode": "form", "requestedSchema": {"type": "object",
                        "required": ["n"], "properties": {"n": {"type": "integer", "minimum": 1},
                            "flag": {"type": "boolean"}, "tags": {"type": "array", "items": {"enum": ["a", "b"]}}}}})
                send(id=2, method="item/tool/requestUserInput", params={**turn, "questions": [
                    {"id": "q", "question": "Choice", "options": [{"label": "one"}, {"label": "two"}]},
                    {"id": "b", "question": "Text", "options": None}]})
                continue
            send(method="thread/tokenUsage/updated", params={**turn, "tokenUsage": {
                "last": {"totalTokens": 100, "inputTokens": 80, "outputTokens": 20, "cachedInputTokens": 10},
                "total": {"totalTokens": 12000}, "modelContextWindow": 4096}})
            send(method="item/agentMessage/delta", params={**turn, "delta": "part "})
            send(id="approval", method="item/commandExecution/requestApproval", params={**turn, "command": "demo"})
        elif method == "turn/steer":
            assert params["expectedTurnId"] == "turn"
            send(id=rid, result={"turnId": "turn"})
        elif method == "turn/interrupt":
            send(id=rid, result={})
            send(method="turn/completed", params={**turn, "turn": {"id": "turn", "status": "interrupted"}})
        elif method == "session/cancel":
            continue
        elif rid == 0:
            assert frame["result"] == {"action": "accept", "content": {}, "_meta": {"persist": "session"}}
            send(method="item/mcpToolCall/progress", params={**turn, "itemId": "tool", "message": "working"})
            send(method="item/completed", params={**turn, "item": {"id": "tool", "type": "mcpToolCall",
                "server": "fixture", "tool": "inspect", "status": "completed",
                "result": {"content": [{"type": "text", "text": "done"}]}}})
            complete("ok")
        elif rid == 1:
            assert frame["result"] == {"action": "accept", "content": {"n": 5, "flag": False, "tags": ["a", "b"]}}
        elif rid == 2:
            assert frame["result"] == {"answers": {"q": {"answers": ["two"]}, "b": {"answers": ["value"]}}}
            complete("ok")
        elif rid == 5:
            assert frame["result"] == {"action": "accept", "content": {}}
            send(id=6, method="mcpServer/elicitation/request", params={**turn,
                "serverName": "fixture", "mode": "form", "message": "Separate confirmation",
                "requestedSchema": {"type": "object", "properties": {}}})
        elif rid == 6:
            assert frame["result"]["action"] == "decline"
            complete("unmarked prompt declined")
        elif rid == 7:
            assert frame["result"]["action"] == "decline"
            send(id=8, method="mcpServer/elicitation/request", params={**turn,
                "serverName": "fixture", "mode": "url", "message": "Sign in",
                "url": "https://example.com/authorize", "_meta": {"codex_approval_kind": "mcp_tool_call"}})
        elif rid == 8:
            assert frame["result"]["action"] == "decline"
            complete("declined login")
        elif rid in (3, 4):
            assert frame["result"] == {"action": "cancel"}
            if rid == 4:
                complete("cancelled")
        elif rid == "approval":
            if acp:
                outcome = frame["result"]["outcome"]
                if outcome["outcome"] == "cancelled":
                    for job in jobs:
                        send(id=job, result={"stopReason": "cancelled"})
                    jobs.clear()
                    continue
                answer = outcome["optionId"]
                assert answer in ("yes", "no")
                complete(answer)
            else:
                complete(frame["result"]["decision"])
        else:
            raise AssertionError(method)


if __name__ == "__main__" and sys.argv[1:2] == ["peer"]:
    if sys.argv[2] == "claude-code":
        if "--strict-mcp-config" in sys.argv:
            assert "--restricted" not in sys.argv and "--safe-mode" in sys.argv
            assert sys.argv[sys.argv.index("--tools") + 1] == "Read,Glob,Grep"
            assert sys.argv[sys.argv.index("--permission-mode") + 1] == "dontAsk"
        flag = "--resume" if "--resume" in sys.argv else "--session-id"
        tid = sys.argv[sys.argv.index(flag) + 1]
        model = "default"
        for line in sys.stdin:
            packet = json.loads(line)
            if packet["type"] == "control_request":
                if packet["request"]["subtype"] == "set_model":
                    model = packet["request"]["model"]
                print(json.dumps({"type": "control_response", "response": {"subtype": "success",
                      "request_id": packet["request_id"], "response": {"models": [
                          {"value": "default", "displayName": "Default"},
                          {"value": "advanced", "displayName": "Advanced"}]}}}), flush=True)
                continue
            assert packet["type"] == "user" and packet["session_id"] == tid
            source = packet["message"]["content"][0].get("source")
            if source:
                assert source["media_type"] == "image/png" and base64.b64decode(source["data"]).startswith(b"\x89PNG")
            else:
                assert flag == "--resume"
                if packet["message"]["content"][0]["text"] == "verify restored settings":
                    assert model == "advanced" and sys.argv[sys.argv.index("--permission-mode") + 1] == "plan"
            print(json.dumps({"type": "assistant", "session_id": tid, "message": {"content": [
                {"type": "thinking", "thinking": "hidden"}, {"type": "text", "text": "image accepted"}]}}))
            print(json.dumps({"type": "result", "subtype": "success", "session_id": tid}), flush=True)
        sys.exit(0)
    peer(sys.argv[2] == "antigravity")
    sys.exit()


from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea import MessageSpec


class MobileProvidersTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.host = await self.enterAsyncContext(Host(root / "state"))
        self.sessions = {}
        for name in ("a", "b"):
            (root / name).mkdir()
            await self.host.projects.create(name, project_id=name, folder=root / name)
            self.sessions[name] = (await self.host.sessions.create(name))["id"]
        self.events = asyncio.Queue()
        self.received = []
        self.enterContext(patch("oea.plugins.providers.catalog.command",
            lambda product: (sys.executable, "-I", "-B", "-u", str(Path(__file__).resolve()), "peer", product.id)))
        self.providers = self.host.providers
        self.providers.output = self.receive
        self.addAsyncCleanup(self.providers.close)

    async def receive(self, event):
        self.received.append(event)
        await self.events.put(event)

    async def call(self, op, **args):
        if op in ("new", "open", "send", "account_create", "account_rename", "account_delete"):
            args.setdefault("key", secrets.token_hex(16))
        args.setdefault("session_id", self.sessions.get(args.get("project_id", "a"), "unknown"))
        scope = {"project_id": args.get("project_id", "a"), "provider": args.get("provider", "codex"),
                 "session_id": args["session_id"]}
        if op == "new" and not args.get("thread_id") and "registration_no" not in args:
            account = await self.call("account_create", **scope, name=scope["provider"], key=args["key"][::-1])
            args.update(account)
        return await self.providers.call("provider." + op, {**scope, **args})

    async def login(self, tid, provider="codex", project="a", consumer=None, connection=None):
        return await self.host.registry.call("members.join", {"session_id": self.sessions[project], "project_id": project},
            consumer_id=consumer or provider + tid, connection_id=connection, agent_name=provider, provider_thread_id=tid)

    async def mention(self, member, key, **values):
        board = next(b for b in (await self.host.boards.list("a", session_id=self.sessions["a"]))["items"]
                     if b["scope"] == "session")
        return await self.host.messages.send_public(MessageSpec(board_id=board["id"], content="Please review",
            idempotency_key=key, external_mentions=[member, member], **values), lambda db: None)

    async def test_incompatible_cli_never_displays_saved_turns_as_a_new_conversation(self):
        await self.login("unreadable")
        with self.assertRaises(RuntimeFault) as caught:
            await self.call("history", thread_id="unreadable")
        self.assertEqual(caught.exception.code, "PROVIDER_UNSUPPORTED")

    async def test_external_codex_keeps_the_inbox_without_a_wait_or_an_automatic_send(self):
        member = await self.login("outside")
        first = await self.mention(member["id"], "deferred")
        await asyncio.wait_for(asyncio.gather(*self.providers.wakes), 8)
        final = await self.host.messages.get(first["id"], project_id="a")
        self.assertEqual(final["issues"][0]["reason"], "WAKE_EXTERNAL")
        self.assertEqual(final["deliveries"][0]["status"], "delivered")
        self.assertIsNone(final["deliveries"][0]["read_at"])
        self.assertFalse(self.providers.pending_wakes)
        page = await self.call("history", thread_id="outside")
        self.assertTrue(page["read_only"])
        self.assertFalse(any("handled outside" in r["text"] for r in page["items"]))

    async def test_waiting_mention_cannot_follow_a_replaced_login(self):
        member = await self.login("past", consumer="same", connection="old")
        await self.call("history", thread_id="past")
        client = next(c for c in self.providers.clients.values() if c.provider == "codex")
        with patch.object(client, "call", side_effect=RuntimeFault("PROVIDER_BUSY", "Managed turn running")):
            first = await self.mention(member["id"], "before")
            async with asyncio.timeout(6):
                while not self.providers.pending_wakes:
                    await asyncio.sleep(.01)
            await self.host.registry.call("external_agents.login", {"registration_no": member["registration_no"]},
                consumer_id="same", connection_id="new", agent_name="codex", provider_thread_id="review")
            await asyncio.wait_for(asyncio.gather(*self.providers.wakes), 5)
        final = await self.host.messages.get(first["id"], project_id="a")
        self.assertEqual(final["issues"][0]["code"], "LOGIN_CHANGED")
        self.assertFalse(self.providers.pending_wakes)

    async def test_busy_wake_preserves_order_without_locking_history_or_replaying(self):
        member = await self.login("past", provider="antigravity")
        await self.call("history", provider="antigravity", thread_id="past")
        client = next(c for c in self.providers.clients.values() if c.provider == "antigravity")
        real_call, sent = client.call, []
        busy = True

        async def call(method, tid, **params):
            if method == "prepare" and busy:
                raise RuntimeFault("PROVIDER_BUSY", "Awaiting a decision")
            if method == "wake":
                sent.append(params["message"]["id"])
                return {"state": "running"}
            return await real_call(method, tid, **params)

        with patch.object(client, "call", call):
            original = await self.mention(member["id"], "one")
            second = await self.mention(member["id"], "two")
            async with asyncio.timeout(5):
                while len(self.providers.pending_wakes) != 2:
                    await asyncio.sleep(.01)
            await self.call("history", provider="antigravity", thread_id="past")
            replay = await self.mention(member["id"], "one")
            self.assertEqual(replay["issues"][0]["reason"], "WAKE_PENDING")
            self.assertFalse(sent)
            busy = False
            await client.receive({"method": "event", "params": {"kind": "provider", "thread_id": "past", "turn_idle": True}})
            await asyncio.wait_for(asyncio.gather(*self.providers.wakes), 5)
            self.assertEqual(sent, [original["id"], second["id"]])
            self.assertEqual((await self.mention(member["id"], "two"))["issues"], [])
            self.assertEqual(len(sent), 2)

    async def test_busy_after_dispatch_is_not_retried(self):
        member = await self.login("past")
        await self.call("history", thread_id="past")
        client = next(c for c in self.providers.clients.values() if c.provider == "codex")
        real_call, calls = client.call, []
        async def call(method, tid, **params):
            if method == "wake":
                calls.append(tid)
                raise RuntimeFault("PROVIDER_BUSY", "Writer changed")
            return await real_call(method, tid, **params)
        with patch.object(client, "call", call):
            await self.mention(member["id"], "attempt")
            await asyncio.wait_for(asyncio.gather(*self.providers.wakes), 5)
            self.assertEqual(calls, ["past"])
            self.assertFalse(self.providers.pending_wakes)
            self.assertEqual((await self.mention(member["id"], "attempt"))["issues"][0]["reason"], "WAKE_UNCONFIRMED")

    async def test_child_reader_checks_lineage_folder_and_group_without_opening_another_login(self):
        await self.login("family")
        scope = {"thread_id": "family"}
        parent = await self.call("history", **scope)
        self.assertEqual(parent["items"][0]["child_ids"], ["child:family"])
        active = await self.host.members.list(self.sessions["a"], "a")
        child, = (await self.call("children", **scope))["items"]
        self.assertEqual((child["id"], child["state"]), ("child:family", "running"))
        nested, = (await self.call("children", **scope, parent_id=child["id"]))["items"]
        self.assertEqual(nested["parent_id"], child["id"])
        page = await self.call("child_history", **scope, child_id=nested["id"])
        self.assertTrue(page["read_only"])
        self.assertEqual(page["live"], "progress")
        self.assertTrue(any(item.get("kind") == "command" for item in page["items"]))
        self.assertTrue(any(event.get("thread_id") == "family" and event.get("child_id") == nested["id"]
                            for event in self.received))
        previous = await self.call("child_history", **scope, child_id=nested["id"], cursor=page["cursor"])
        self.assertEqual(previous["items"][-1]["text"], "earlier")
        for target in ("family", "unrelated", "outside:family", "child:foreign", "cycle:family", "fork:family", "ambiguous:family"):
            with self.subTest(target=target), self.assertRaises(RuntimeFault):
                await self.call("child_history", **scope, child_id=target)
        with self.assertRaises(RuntimeFault):
            await self.call("child_history", project_id="b", **scope, child_id=child["id"])
        self.assertEqual(active, await self.host.members.list(self.sessions["a"], "a"))
        with self.assertRaises(RuntimeFault):
            await self.call("send", thread_id=child["id"], text="No implicit child login")


    async def test_private_thread_joins_once_and_survives_leave(self):
        scope = dict(provider="codex", project_id="a", session_id=self.sessions["a"])
        async def desktop(action, **data):
            return await self.providers.call("provider." + action, {**scope, **data}, desktop=True)
        thread = await desktop("new", key=secrets.token_hex(16))
        target = dict(thread_id=thread["id"], login_id=thread["login_id"])
        self.assertIsNone(thread["registration_no"])
        self.assertFalse(thread["joined"])
        self.assertEqual((await desktop("accounts"))["items"], [])
        self.assertEqual((await self.host.members.list(**{k:v for k,v in scope.items() if k != "provider"}))["items"], [])
        await desktop("send", **target, text="private", key=secrets.token_hex(16))
        original = await self.state({"thread_id": thread["id"]}, "idle")
        key = secrets.token_hex(16)
        joined = await desktop("join", **target, key=key)
        self.assertTrue(joined["joined"])
        self.assertEqual(joined, await desktop("join", **target, key=key))
        with self.assertRaises(RuntimeFault):
            await desktop("join", **target, key=secrets.token_hex(16))
        self.assertEqual(len((await desktop("accounts"))["items"]), 1)
        result = await desktop("leave", thread_id=thread["id"], login_id=joined["login_id"])
        private = result["thread"]
        self.assertEqual(private["id"], thread["id"])
        self.assertFalse(private["joined"])
        self.assertEqual(private["last_registration_no"], joined["registration_no"])
        self.assertEqual((await desktop("history", thread_id=thread["id"], login_id=private["login_id"]))["items"],
                         original["items"])

    async def test_account_management_sign_out_and_reopen(self):
        scope = dict(provider="codex", project_id="a", session_id=self.sessions["a"])
        async def desktop(action, **data):
            return await self.providers.call("provider." + action, {**scope, **data}, desktop=True)

        key = secrets.token_hex(16)
        first = await desktop("account_create", key=key, name="One")
        self.assertEqual(first, await desktop("account_create", key=key, name="One"))
        await self.call("account_rename", **first, name="Renamed")
        second = await self.call("account_create", name="Two")
        thread = await desktop("new", key=secrets.token_hex(16), **first)
        target = dict(thread_id=thread["id"])
        self.assertIn("Renamed", thread["title"])
        self.assertTrue((await self.call("accounts", **target))["items"][0]["current"])
        self.assertFalse((await self.call("accounts"))["items"][0]["available"])
        for op in ("new", "account_delete"):
            with self.assertRaises(RuntimeFault) as busy:
                await self.call(op, **first)
            self.assertEqual(busy.exception.code, "ACCOUNT_IN_USE")
        choices = (await self.call("accounts", **target))["items"]
        self.assertEqual(choices[1]["reason"], "bound")
        with self.assertRaises(RuntimeFault) as changed:
            await self.call("open", **target, **second)
        self.assertEqual(changed.exception.code, "LOGIN_CHANGED")
        self.assertEqual((await desktop("history", **target, **first))["login_id"], thread["login_id"])
        self.assertTrue((await self.call("logout", **target, **first, login_id=thread["login_id"]))["logged_out"])
        self.assertEqual([(t["id"], t["logged_in"]) for t in (await self.call("threads"))["items"]],
                         [(thread["id"], False)])
        members = (await self.host.members.list(self.sessions["a"], "a"))["items"]
        self.assertTrue(members[0]["can_notify"])
        self.assertFalse(members[0]["logged_in"])
        await self.mention(members[0]["id"], "offline-after-logout")
        self.assertFalse(self.providers.wakes)
        self.assertEqual((await self.call("open", **target, **second))["registration_no"], second["registration_no"])
        with self.assertRaises(RuntimeFault):
            await desktop("send", **target, **first, text="stale", key=secrets.token_hex(16))
        self.assertEqual((await desktop("history", **target, **second))["id"], thread["id"])
        await self.call("leave", **target, **second)
        await self.call("account_delete", **second)
        self.assertEqual([a["name"] for a in (await desktop("accounts"))["items"]], ["Renamed"])
        with self.assertRaises(RuntimeFault):
            await self.host.registry.call("external_agents.login", second, consumer_id="old", agent_name="Codex")
        with self.assertRaises(RuntimeFault):
            await self.call("open", **target, **second)
        with self.assertRaises(RuntimeFault):
            await self.call("open", thread_id="unknown", **first)
        other = (await self.host.sessions.create("a"))["id"]
        with self.assertRaises(RuntimeFault):
            await self.call("accounts", **target, session_id=other)
        with self.assertRaises(RuntimeFault):
            await self.call("open", **target, session_id=other, **first)
        self.assertEqual((await desktop("open", key=secrets.token_hex(16), **target, **first))["id"], thread["id"])
        self.assertEqual(len((await self.call("threads"))["items"]), 1)

    async def test_offline_memberships_do_not_reserve_numbers_or_activate_other_chats(self):
        group = dict(project_id="a", session_id=self.sessions["a"])
        second = dict(project_id="b", session_id=self.sessions["b"])
        original = await self.login("past")
        number = original["registration_no"]
        await self.host.registry.call("external_agents.logout", consumer_id="codexpast", agent_name="codex")
        # All numbers in the target group's picker can have existing offline memberships.
        for i in range(2):
            extra = await self.call("new", **group)
            await self.call("logout", thread_id=extra["id"], login_id=extra["login_id"],
                            registration_no=extra["registration_no"], **group)
        options = (await self.call("accounts", **second))["items"]
        self.assertEqual(len(options), 3)
        self.assertTrue(all(row["available"] and not row["occupied"] for row in options))
        listing = await self.call("threads", **second)
        self.assertEqual(listing["items"], [])
        location, = listing["other_chats"]
        self.assertEqual((location["project_id"], location["session_id"], location["total"]),
                         ("a", group["session_id"], 3))
        self.assertNotIn("past", json.dumps(location))
        self.assertNotIn("login_id", location)
        restricted = await self.providers.call("provider.threads", dict(second, provider="codex"), limited=True)
        self.assertFalse(restricted["other_chats"])
        created = await self.call("new", **second, registration_no=number)
        self.assertTrue((await self.host.members.list(**second))["items"][0]["logged_in"])
        prior = (await self.host.members.list(**group))["items"][0]
        self.assertEqual(prior["id"], original["id"])
        self.assertTrue(prior["can_notify"])
        self.assertFalse(prior["logged_in"])
        self.assertFalse(any(t["logged_in"] for t in (await self.call("threads", **group))["items"]))
        self.assertEqual(len((await self.mention(original["id"], "offline"))["deliveries"]), 1)
        self.assertFalse(self.providers.wakes)
        caller = dict(consumer_id="plugin", agent_name="codex", provider_thread_id=created["id"])
        for op in ("members.inbox", "members.leave", "members.join"):
            with self.assertRaises(RuntimeFault) as denied:
                await self.host.registry.call(op, group, **caller)
            self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        board = next(b for b in (await self.host.boards.list(**group))["items"] if b["scope"] == "session")
        with self.assertRaises(RuntimeFault):
            await self.host.registry.call("messages.send", {"spec": {"board_id": board["id"],
                "content": "wrong chat", "idempotency_key": "cross-group"}}, **caller)
        with self.assertRaises(RuntimeFault):
            await self.call("open", **group, thread_id="past", registration_no=number)
        await self.call("logout", **second, thread_id=created["id"], registration_no=number,
                        login_id=created["login_id"])
        await self.call("open", **group, thread_id="past", registration_no=number)
        inbox = await self.host.registry.call("members.inbox", group, **dict(caller, provider_thread_id="past"))
        self.assertEqual(len(inbox["items"]), 1)
        self.assertFalse((await self.host.members.list(**second))["items"][0]["logged_in"])

    async def test_occupancy_distinguishes_other_projects_and_unmapped_logins(self):
        other = await self.login("elsewhere", project="b")
        local = await self.login("past")
        external = await self.login(None, consumer="standalone")
        choices = {a["registration_no"]: a for a in (await self.call("accounts"))["items"]}
        foreign = choices[other["registration_no"]]
        self.assertEqual(foreign["reason"], "other_login")
        self.assertEqual(foreign["location"]["project"], "b")
        self.assertNotIn("elsewhere", json.dumps(foreign))
        self.assertEqual(choices[local["registration_no"]]["reason"], "this_chat")
        self.assertEqual(choices[external["registration_no"]]["reason"], "external")
        self.assertFalse(any(a["available"] for a in choices.values()))
        self.assertEqual([t["id"] for t in (await self.call("threads"))["items"]], ["past"])
        scope = dict(project_id="a", session_id=self.sessions["a"], provider="codex")
        limited = await self.providers.call("provider.accounts", scope, limited=True)
        self.assertNotIn(other["registration_no"], [a["registration_no"] for a in limited["items"]])

    async def test_native_reuse_never_creates_history_in_prior_groups(self):
        original = await self.login("past", consumer="first")
        await self.host.registry.call("external_agents.logout", consumer_id="first", agent_name="codex")
        reused = await self.login("review", project="b", consumer="second")
        self.assertEqual(original["registration_no"], reused["registration_no"])
        prior = (await self.call("threads"))["items"]
        self.assertEqual([(t["id"], t["logged_in"]) for t in prior], [("past", False)])
        self.assertFalse((await self.host.members.list(self.sessions["a"], "a"))["items"][0]["logged_in"])
        await self.host.registry.call("external_agents.logout", consumer_id="second", agent_name="codex")
        await self.host.registry.call("external_agents.login", {"registration_no": reused["registration_no"]},
                                      consumer_id="second", agent_name="codex", provider_thread_id="review")
        self.assertTrue((await self.call("threads", project_id="b"))["items"][0]["logged_in"])
        self.assertEqual((await self.call("threads"))["items"], prior)
        await self.login("review", consumer="second")
        self.assertEqual({t["id"] for t in (await self.call("threads"))["items"]}, {"past", "review"})
        for project in ("a", "b"):
            self.assertTrue((await self.host.members.list(self.sessions[project], project))["items"][0]["logged_in"])

    async def test_logout_requires_the_observed_login_even_after_same_number_reconnects(self):
        member = await self.login("past", consumer="same", connection="original")
        first = (await self.call("threads"))["items"][0]
        registration = member["registration_no"]
        await self.host.registry.call("external_agents.login", {"registration_no": registration},
            consumer_id="same", connection_id="replacement", agent_name="codex", provider_thread_id="past")
        old = dict(thread_id="past", registration_no=registration, login_id=first["login_id"])
        for op in ("logout", "history", "leave"):
            with self.assertRaises(RuntimeFault) as denied:
                await self.call(op, **old)
            self.assertEqual(denied.exception.code, "LOGIN_CHANGED")
        stale = await self.host.registry.call("external_agents.logout", consumer_id="same", connection_id="original",
                                              agent_name="codex", provider_thread_id="past")
        self.assertFalse(stale["logged_out"])
        current = (await self.call("threads"))["items"][0]
        self.assertNotEqual(current["login_id"], first["login_id"])
        args = dict(**old, project_id="a", session_id=self.sessions["a"], provider="codex")
        args["login_id"] = current["login_id"]
        with self.assertRaises(RuntimeFault):
            await self.providers.call("provider.logout", dict(args, project_id="b", session_id=self.sessions["b"]), desktop=True)
        self.assertTrue((await self.providers.call("provider.logout", args, desktop=True))["logged_out"])
        self.assertFalse((await self.call("threads"))["items"][0]["logged_in"])
        self.assertFalse(any(client.rpc for client in self.providers.clients.values()))

    async def test_managed_agent_can_sign_out_its_own_thread_without_leaving(self):
        created = await self.call("new")
        caller = dict(consumer_id="plugin", connection_id="plugin-client", agent_name="codex",
                      provider_thread_id=created["id"])
        self.assertTrue((await self.host.registry.call("external_agents.logout", **caller))["logged_out"])
        history = (await self.call("threads"))["items"]
        self.assertEqual([(r["id"], r["logged_in"]) for r in history], [(created["id"], False)])
        self.assertTrue((await self.call("accounts"))["items"][0]["available"])
        self.assertTrue((await self.host.members.list(self.sessions["a"], "a"))["items"][0]["can_notify"])

    async def test_agent_sign_out_releases_number_before_its_turn_finishes(self):
        scope = dict(provider="codex", project_id="a", session_id=self.sessions["a"])
        number = await self.call("account_create", name="Review")
        created = await self.providers.call("provider.new", dict(scope, **number, key=secrets.token_hex(16)), desktop=True)
        worker = next(client for client in self.providers.clients.values() if client.worker)
        call = worker.call
        observed = asyncio.Event()

        async def active(method, tid, **params):
            result = await call(method, tid, **params)
            observed.set()
            return dict(result, state="running")

        with patch.object(worker, "call", active):
            result = await self.host.registry.call("external_agents.logout", consumer_id="native",
                connection_id="native", agent_name="codex", provider_thread_id=created["id"])
            self.assertTrue(result["logged_out"])
            await asyncio.wait_for(observed.wait(), 5)
            self.assertFalse(worker.closed)
            self.assertTrue((await self.call("accounts"))["items"][0]["available"])
        await worker.receive({"method": "event", "params": {"kind": "provider", "thread_id": created["id"]}})
        await asyncio.wait_for(worker.rpc.process.wait(), 5)
        self.assertFalse((await self.call("threads"))["items"][0]["logged_in"])

    async def restart(self):
        root = self.host.root
        await self.host.aclose()
        self.host = await self.enterAsyncContext(Host(root))
        self.providers = self.host.providers
        self.providers.output = self.receive

    async def test_history_survives_restart_without_restoring_logins(self):
        original = await self.login("past")
        number = dict(registration_no=original["registration_no"])
        await self.restart()
        self.assertEqual([(r["id"], r["logged_in"]) for r in (await self.call("threads"))["items"]],
                         [("past", False)])
        with self.assertRaises(RuntimeFault):
            await self.call("history", thread_id="past")
        with self.assertRaises(RuntimeFault):
            await self.call("open", thread_id="past", provider="antigravity", **number)
        await self.call("open", thread_id="past", **number)
        self.assertEqual((await self.call("history", thread_id="past"))["items"][0]["text"], "newer")

    async def test_private_controls_survive_restart_and_recheck_commands_on_open(self):
        self.host.tools.providers["exec_command"].commands_enabled = True
        created = await self.call("new", registration_no=None)
        settings = dict(permission="workspaceWrite", approval="auto_review", model="advanced", effort="high")
        for option, value in settings.items():
            await self.call("configure", thread_id=created["id"], option=option, value=value)
        new = await self.call("new", thread_id=created["id"], context_window=8192)
        scope = dict(thread_id=new["id"])
        self.assertEqual((await self.call("controls", **scope))["effort"]["value"], "high")
        with self.assertRaises(RuntimeFault):
            await self.call("configure", **scope, option="model", value="missing")
        await self.restart()
        await self.call("open", **scope)
        narrowed = await self.call("controls", **scope)
        self.assertEqual(narrowed["model"]["value"], "advanced")
        self.assertEqual(narrowed["permission"]["value"], "readOnly")
        self.assertEqual(narrowed["approval"]["value"], "user")
        self.assertIn("不可用", narrowed["notice"])
        await self.restart()
        self.host.tools.providers["exec_command"].commands_enabled = True
        opened = await self.providers.call("provider.open", dict(scope, project_id="a", session_id=self.sessions["a"],
            provider="codex", key=secrets.token_hex(16)), desktop=True)
        self.assertFalse(opened["logged_in"])
        controls = await self.call("controls", **scope)
        self.assertEqual({k: controls[k]["value"] for k in settings}, settings)
        self.assertEqual(controls["context_window"], 8192)
        await self.call("send", **scope, text="verify restored settings")
        self.assertEqual((await self.state(scope, "idle"))["items"][-1]["text"], "part settings applied")
        await self.call("configure", **scope, option="model", value="base")
        await self.call("configure", **scope, option="window", value="")
        await self.restart()
        await self.call("open", **scope)
        changed = await self.call("controls", **scope)
        self.assertEqual(changed["model"]["value"], "base")
        self.assertEqual(changed["effort"]["value"], "low")
        self.assertIsNone(changed["context_window"])

    async def test_turbo_resume_requires_current_grant_and_exact_isolated_worker(self):
        self.host.tools.providers["exec_command"].commands_enabled = True
        provider = "antigravity"
        fast = await self.call("new", provider=provider, launch_mode="turbo")
        plain = await self.call("new", provider=provider, registration_no=None)
        scope = dict(provider=provider, thread_id=fast["id"])
        normal = dict(provider=provider, thread_id=plain["id"])
        await self.call("configure", **scope, option="model", value="advanced")
        await self.call("configure", **normal, option="permission", value="plan")
        await self.restart()
        threads = (await self.call("threads", provider=provider))["items"]
        self.assertFalse(any(t["logged_in"] for t in threads))
        self.assertIn("Turbo", next(t["title"] for t in threads if t["id"] == fast["id"]))
        with self.assertRaises(RuntimeFault) as denied:
            await self.call("open", **scope)
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        self.host.tools.providers["exec_command"].commands_enabled = True
        await self.call("open", **normal)
        await self.call("open", **scope, registration_no=fast["registration_no"])
        self.assertEqual((await self.call("controls", **normal))["permission"]["value"], "plan")
        restored = await self.call("controls", **scope)
        self.assertEqual(restored["permission"]["value"], "turbo")
        self.assertEqual(restored["model"]["value"], "advanced")
        with self.assertRaises(RuntimeFault):
            await self.call("open", **normal, launch_mode="turbo")

    async def test_restricted_device_cannot_manage_unrelated_accounts(self):
        foreign = await self.call("account_create", name="Private", project_id="b")
        scope = dict(project_id="a", session_id=self.sessions["a"], provider="codex")
        async def limited(op, **args):
            return await self.providers.call("provider." + op, {**scope, **args}, limited=True)
        self.assertFalse((await limited("accounts"))["items"])
        for op in ("account_delete", "new"):
            with self.assertRaises(RuntimeFault):
                await limited(op, **foreign, key=secrets.token_hex(16))
        local = await limited("account_create", key=secrets.token_hex(16), name="Local")
        await limited("account_rename", **local, key=secrets.token_hex(16), name="Changed")
        self.assertEqual((await limited("accounts"))["items"][0]["name"], "Changed")
        await limited("account_delete", **local, key=secrets.token_hex(16))

    async def test_paired_logo_reads_are_revision_scoped(self):
        products = (await self.providers.call("provider.list", {"project_id": "a"}))["items"]
        product = next(p for p in products if p["id"] == "codex")
        args = dict(project_id="a", provider=product["id"], revision=product["logo_revision"])
        logo = await self.providers.call("provider.logo", args, limited=True)
        self.assertTrue(base64.b64decode(logo["png"], validate=True).startswith(b"\x89PNG"))
        with self.assertRaises(RuntimeFault):
            await self.providers.call("provider.logo", dict(args, revision=args["revision"] + 1), limited=True)
        with self.assertRaises(RuntimeFault):
            await self.providers.call("provider.logo", dict(args, path="other.png"), limited=True)

    async def test_desktop_permission_change_stays_with_the_native_session(self):
        authority = self.host.tools.providers["exec_command"]
        with patch.object(authority, "commands_enabled", True):
            created = await self.call("new", provider="claude-code", key=secrets.token_hex(16))
            thread = dict(provider="claude-code", thread_id=created["id"])
            controls = await self.call("configure", **thread, option="permission", value="plan")
            self.assertEqual(controls["permission"]["value"], "plan")
            self.assertEqual((await self.call("history", **thread))["id"], created["id"])
            await self.call("leave", **thread)
            await self.call("open", **thread, registration_no=created["registration_no"])
            controls = await self.call("configure", **thread, option="permission", value="plan")
            self.assertEqual(controls["permission"]["value"], "plan")
        controls = await self.call("controls", **thread)
        self.assertFalse(controls["editable"])
        self.assertNotIn("permission", controls)
        with self.assertRaises(RuntimeFault) as denied:
            await self.call("configure", **thread, option="permission", value="acceptEdits")
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")

    async def test_claude_resumes_with_saved_permission_and_model(self):
        self.host.tools.providers["exec_command"].commands_enabled = True
        created = await self.call("new", provider="claude-code", registration_no=None)
        scope = dict(provider="claude-code", thread_id=created["id"])
        await self.call("configure", **scope, option="permission", value="plan")
        await self.call("configure", **scope, option="model", value="advanced")
        await self.restart()
        self.host.tools.providers["exec_command"].commands_enabled = True
        await self.call("open", **scope)
        self.assertFalse((await self.call("history", **scope))["items"])
        view = await self.call("controls", **scope)
        self.assertEqual(view["permission"]["value"], "plan")
        self.assertEqual(view["model"]["value"], "advanced")
        await self.call("send", **scope, text="verify restored settings")
        self.assertEqual((await self.state(scope, "idle"))["items"][-1]["role"], "assistant")

    async def test_image_blocks_and_desktop_group_logins(self):
        from PIL import Image
        from oea.web.mobile_workspace import Workspace
        image = BytesIO()
        Image.new("RGB", (10, 12)).save(image, format="PNG")
        scope = {"project_id": "a", "session_id": self.sessions["a"]}
        phone = Workspace(self.host, "mobile", self.receive, lambda: True)
        self.addAsyncCleanup(phone.close)
        uploaded = await phone.call("image.upload", dict(scope, key=secrets.token_hex(16), offset=0, final=True,
            data=base64.b64encode(image.getvalue()).decode()))
        for product in ("codex", "antigravity", "claude-code"):
            with self.subTest(product=product):
                args = dict(scope, provider=product)
                account = await self.call("account_create", **args, name=product)
                created = await self.providers.call("provider.new", dict(args, **account, key=secrets.token_hex(16)), desktop=True)
                thread = dict(args, thread_id=created["id"])
                await self.call("history", **thread)
                await self.call("send", **thread, text="", image_ids=[uploaded["id"]])
                history = await self.state(thread, "idle")
                self.assertIn("image accepted", history["items"][-1]["text"])
                self.assertEqual([item.get("image_ids") for item in history["items"] if item["role"] == "user"],
                                 [[uploaded["id"]]])
                self.assertNotIn("base64", json.dumps(history))
                self.assertNotIn("hidden", json.dumps(history))
                members = (await self.host.members.list(**scope))["items"]
                member = next(m for m in members if m["registration_no"] == created["registration_no"])
                await self.mention(member["id"], secrets.token_hex(16), image_ids=[uploaded["id"]])
                await asyncio.gather(*self.providers.wakes)
                again = await self.state(thread, "idle")
                self.assertGreater(len(again["items"]), len(history["items"]))
                self.assertEqual(sum(bool(item.get("image_ids")) for item in again["items"]), 2)
                await self.providers.detach()
                self.assertEqual((await self.call("history", **thread))["id"], created["id"])
                self.providers.output = self.receive
                if product == "claude-code":
                    await self.call("logout", **thread, **account, login_id=created["login_id"])
                    await self.call("open", **thread, **account)
                    saved = await self.call("history", **thread)
                    self.assertEqual(saved["items"], again["items"])
                    self.assertFalse((await self.call("controls", **thread))["editable"])
                    await self.call("send", **thread, text="continue")
                    resumed = await self.state(thread, "idle")
                    self.assertEqual(resumed["items"][:-2], saved["items"])
                    self.assertEqual(resumed["items"][-2]["text"], "continue")

    async def state(self, thread, expected):
        async with asyncio.timeout(5):
            while True:
                history = await self.call("history", **thread)
                if history["state"] == expected:
                    return history
                await self.events.get()

    async def test_mention_uses_login_once_and_never_forwards_private_output(self):
        group = {"project_id": "a", "session_id": self.sessions["a"]}
        other = (await self.host.sessions.create("a"))["id"]
        for provider in ("codex", "antigravity"):
            first, second = [await self.call("new", provider=provider) for _ in range(2)]
            scope = {"provider": provider, "thread_id": first["id"]}
            rows = (await self.call("threads", provider=provider))["items"]
            self.assertEqual([v["registration_no"] for v in rows], [second["registration_no"], first["registration_no"]])
            self.assertEqual((await self.call("threads", provider=provider, session_id=other))["items"], [])
            with self.assertRaises(RuntimeFault):
                await self.call("history", **scope, session_id=other)
            member = next(m for m in (await self.host.members.list(**group))["items"]
                          if m["registration_no"] == first["registration_no"])
            await self.mention(member["id"], provider + "-notify", notify_only=True)
            self.assertFalse(self.providers.wakes)
            # No history subscription or foreground phone is required for group wake.
            sent = await self.mention(member["id"], provider)
            self.assertTrue((await self.mention(member["id"], provider))["reused"])
            self.assertIsNone(sent["deliveries"][0]["run_id"])
            await asyncio.gather(*self.providers.wakes)
            history = await self.state(scope, "idle")
            replies = [r["text"] for r in history["items"] if r["role"] == "assistant"]
            self.assertEqual(len(replies), 1)
            self.assertIn("handled " + first["id"], replies[0])
            self.assertEqual((await self.call("history", provider=provider, thread_id=second["id"]))["items"], [])
            chat = await self.host.messages.list(project_id="a", board_id=sent["board_id"])
            self.assertFalse(any("handled " in m["content"] for m in chat["items"]))
            # The installed plugin on that native thread replies under the same account.
            caller = dict(consumer_id="plugin", agent_name=provider, provider_thread_id=first["id"], connection_id="mcp")
            reply = await self.host.registry.call("messages.send", {"spec": {"board_id": sent["board_id"],
                "reply_to": sent["id"], "content": "Shared answer", "idempotency_key": provider + "-reply"}}, **caller)
            self.assertEqual(reply["source"]["member_id"], member["id"])
            await self.host.registry.call("members.leave", group, **caller)
            self.assertEqual([(r["id"], r["logged_in"]) for r in (await self.call("threads", provider=provider))["items"]],
                             [(second["id"], True), (first["id"], False)])
            for op in ("history", "controls", "send", "stop"):
                with self.assertRaises(RuntimeFault):
                    await self.call(op, **scope, **({"text": "late"} if op == "send" else {}))
            replacement = await self.call("new", provider=provider, registration_no=first["registration_no"])
            self.assertEqual(replacement["registration_no"], first["registration_no"])
            self.assertNotEqual(replacement["id"], first["id"])
            await self.call("leave", provider=provider, thread_id=replacement["id"])

    async def test_existing_desktop_login_wakes_before_phone_connects(self):
        self.providers.output = None
        for provider in ("codex", "antigravity"):
            member = await self.login("past", provider, connection="desktop-" + provider)
            original = await self.mention(member["id"], "desktop-" + provider)
            await asyncio.gather(*self.providers.wakes)
            self.providers.output = self.receive
            history = await self.state({"provider": provider, "thread_id": "past"}, "idle")
            self.assertIn("handled past", history["items"][-1]["text"])
            # The resumed process has its own MCP connection but the same native thread.
            sender = dict(consumer_id="resumed", connection_id="resumed", agent_name=provider,
                          provider_thread_id="past")
            receipt = await self.host.registry.call("messages.send", {"spec": {
                "board_id": original["board_id"], "reply_to": original["id"], "content": "Public answer",
                "idempotency_key": "reply-" + provider}}, **sender)
            self.assertEqual(receipt["source"]["member_id"], member["id"])
            await self.host.registry.call("external_agents.disconnect", **sender)
            self.assertEqual(len((await self.call("threads", provider=provider))["items"]), 1)

    async def test_relogin_while_wake_waits_never_redirects_or_replays(self):
        for provider in ("codex", "antigravity"):
            consumer = "sdk-" + provider
            member = await self.login("past", provider, consumer=consumer, connection="original")
            await self.call("history", provider=provider, thread_id="past")
            client = next(c for c in self.providers.clients.values() if c.provider == provider)
            async with client.lock("past"):
                await self.mention(member["id"], provider + "-old")
                await self.host.registry.call("external_agents.login", {"registration_no": member["registration_no"]},
                    consumer_id=consumer, connection_id="replacement", agent_name=provider, provider_thread_id="review")
            await asyncio.gather(*self.providers.wakes)
            self.assertEqual((await client.call("resolve", "past"))["state"], "idle")
            past = await client.call("history", "past")
            self.assertFalse(any("handled" in r["text"] for r in past["items"]))
            self.assertEqual([r["id"] for r in (await self.call("threads", provider=provider))["items"]], ["review", "past"])
            replay = await self.mention(member["id"], provider + "-old")
            self.assertTrue(replay["reused"])
            self.assertEqual(replay["issues"][0]["reason"], "WAKE_UNCONFIRMED")
            self.assertEqual(replay["issues"][0]["code"], "LOGIN_CHANGED")
            self.assertFalse(self.providers.wakes)
            with self.assertRaises(RuntimeFault):
                await self.call("history", provider=provider, thread_id="past")
            await self.host.registry.call("external_agents.logout", consumer_id=consumer,
                                          connection_id="replacement", agent_name=provider)
            self.assertFalse(any(row["logged_in"] for row in (await self.call("threads", provider=provider))["items"]))
            offline = await self.mention(member["id"], provider + "-offline")
            self.assertEqual(len(offline["deliveries"]), 1)
            self.assertFalse(self.providers.wakes)

    async def test_revoke_releases_mobile_login_and_preserves_independent_desktop(self):
        desktop = await self.login("past", "antigravity")
        await self.call("threads", provider="antigravity")
        phone = await self.call("new")
        await self.providers.detach()
        self.assertFalse((await self.call("threads"))["items"][0]["logged_in"])
        with self.assertRaises(RuntimeFault):
            await self.call("history", thread_id=phone["id"])
        await self.mention(desktop["id"], "after-revoke")
        await asyncio.gather(*self.providers.wakes)
        self.providers.output = self.receive
        page = await self.state({"provider": "antigravity", "thread_id": "past"}, "idle")
        self.assertIn("handled past", page["items"][-1]["text"])

    async def test_missing_identity_never_guesses_and_window_preserves_number(self):
        await self.login(None, consumer="past")
        self.assertFalse((await self.call("threads"))["items"])
        with self.assertRaises(RuntimeFault):
            await self.call("history", thread_id="past")
        original = await self.call("new")
        replacement = await self.call("new", thread_id=original["id"], context_window=4096)
        self.assertEqual(original["registration_no"], replacement["registration_no"])
        self.assertEqual([r["id"] for r in (await self.call("threads"))["items"]], [replacement["id"]])
        with self.assertRaises(RuntimeFault):
            await self.call("history", thread_id=original["id"])

    async def test_codex_full_access_only_auto_grants_plain_tool_calls(self):
        authority = self.host.tools.providers["exec_command"]
        authority.commands_enabled = True
        scope = {"thread_id": (await self.call("new"))["id"]}
        await self.call("configure", **scope, option="permission", value="dangerFullAccess")
        await self.call("send", **scope, text="mcp approval")
        pending = (await self.state(scope, "waiting"))["pending"]
        self.assertIn("Separate confirmation", pending["prompt"])
        await self.call("approve", **scope, request_id=pending["id"], allow=False)
        await self.state(scope, "idle")
        await self.call("send", **scope, text="mcp form")
        form = (await self.state(scope, "waiting"))["pending"]
        self.assertEqual(form["questions"][0]["id"], "note")
        await self.call("approve", **scope, request_id=form["id"], allow=False)
        url = (await self.state(scope, "waiting"))["pending"]
        self.assertIn("https://example.com/authorize", url["prompt"])
        await self.call("approve", **scope, request_id=url["id"], allow=False)
        await self.state(scope, "idle")
        await self.call("configure", **scope, option="permission", value="workspaceWrite")
        await self.call("send", **scope, text="mcp approval")
        pending = (await self.state(scope, "waiting"))["pending"]
        self.assertIn("Use tool?", pending["prompt"])

    async def test_turbo_requires_grant_and_owns_only_one_login(self):
        args = {"provider": "antigravity"}
        authority = self.host.tools.providers["exec_command"]
        self.assertFalse(next(x for x in (await self.providers.call("provider.list",
            {"project_id": "a"}))["items"] if x["id"] == "antigravity")["launch_modes"])
        with self.assertRaises(RuntimeFault):
            await self.call("new", **args, launch_mode="turbo")
        authority.commands_enabled = True
        with self.assertRaises(RuntimeFault):
            await self.call("new", launch_mode="turbo")
        normal = await self.call("new", **args)
        self.assertTrue(normal["id"].startswith("regular-"))
        with self.assertRaises(RuntimeFault):
            await self.call("new", **args, launch_mode="turbo", thread_id=normal["id"])
        key = secrets.token_hex(16)
        fast = await self.call("new", **args, key=key, launch_mode="turbo")
        self.assertEqual(fast, await self.call("new", **args, key=key, launch_mode="turbo"))
        self.assertTrue(fast["id"].startswith("turbo-"))
        scope = dict(args, thread_id=fast["id"])
        self.assertEqual((await self.call("controls", **scope))["permission"]["value"], "turbo")
        with self.assertRaises(RuntimeFault):
            await self.call("configure", **scope, option="permission", value="default")
        self.assertEqual((await self.call("controls", **args, thread_id=normal["id"]))["permission"]["value"], "default")
        self.assertEqual(len((await self.call("threads", **args))["items"]), 2)
        member = next(m for m in (await self.host.members.list(self.sessions["a"], "a"))["items"]
                      if m["registration_no"] == fast["registration_no"])
        await self.mention(member["id"], "wake-turbo")
        await asyncio.gather(*self.providers.wakes)
        self.assertIn("handled " + fast["id"], (await self.state(scope, "idle"))["items"][-1]["text"])
        self.assertFalse((await self.call("history", **args, thread_id=normal["id"]))["items"])
        isolated = next(c for c in self.providers.clients.values() if c.worker)
        authority.commands_enabled = False
        with self.assertRaises(RuntimeFault):
            await self.call("send", **scope, text="revoked")
        await self.call("leave", **scope)
        await asyncio.wait_for(isolated.rpc.process.wait(), 5)
        self.assertEqual(sum(r["logged_in"] for r in (await self.call("threads", **args))["items"]), 1)

    async def test_codex_activity_skill_and_elicitation(self):
        await self.login("review")
        await self.call("threads")
        past = await self.call("history", thread_id="review")
        self.assertEqual([row["kind"] for row in past["items"]], ["reasoning", "command"])
        self.assertNotIn("private", str(past))
        scope = {"thread_id": (await self.call("new"))["id"]}
        controls = await self.call("controls", **scope)
        self.assertEqual(controls["commands"], [{"id": "$review", "name": "Review"}])
        with self.assertRaises(RuntimeFault):
            await self.call("configure", **scope, option="approval", value="auto_review")
        self.host.tools.providers["exec_command"].commands_enabled = True
        settings = await self.call("configure", **scope, option="approval", value="auto_review")
        self.assertEqual(settings["permission"]["value"], "readOnly")
        await self.call("history", **scope)
        await self.call("send", **scope, text="$review change")
        snapshot = await self.state(scope, "waiting")
        self.assertEqual([item["kind"] for item in snapshot["items"]], ["reasoning", "command", "tool"])
        self.assertNotIn("private", str(snapshot))
        self.assertTrue(snapshot["pending"]["session"])
        self.assertEqual(snapshot["items"][1]["text"], "test\noutput")
        self.assertEqual(snapshot["items"][-1]["state"], "running")
        await self.call("approve", **scope, request_id=snapshot["pending"]["id"], allow=True, session=True)
        result = await self.state(scope, "idle")
        self.assertEqual(result["items"][2]["text"], "done")
        self.assertNotIn("private", str(self.received))
        self.assertTrue(any(e.get("delta") == "\nout" and e["activity"]["sequence"] == 2 for e in self.received))

    async def test_codex_forms_validate_before_consuming_pending_request(self):
        scope = {"thread_id": (await self.call("new"))["id"]}
        await self.call("send", **scope, text="questions")
        first = (await self.state(scope, "waiting"))["pending"]
        self.assertTrue(first["questions"][-1]["multiple"])
        for answers in ({}, {"n": ["0"]}, {"n": ["2"], "flag": ["invalid"]}):
            with self.assertRaises(RuntimeFault):
                await self.call("approve", **scope, request_id=first["id"], allow=True, answers=answers)
        await self.call("approve", **scope, request_id=first["id"], allow=True,
                        answers={"n": ["5"], "flag": ["false"], "tags": ["a", "b"]})
        second = (await self.state(scope, "waiting"))["pending"]
        self.assertNotEqual(first["id"], second["id"])
        await self.call("approve", **scope, request_id=second["id"], allow=True,
                        answers={"q": ["two"], "b": ["value"]})
        self.assertEqual((await self.state(scope, "idle"))["items"][-1]["text"], "part ok")

    async def test_unsupported_elicitation_is_cancelled_without_a_user_decline(self):
        scope = {"thread_id": (await self.call("new"))["id"]}
        await self.call("send", **scope, text="unsupported")
        result = await self.state(scope, "idle")
        self.assertIn("不支持", result["detail"])
        self.assertNotIn("pending", result)
        self.assertEqual(result["items"][-1]["text"], "part cancelled")

    async def test_acp_modes_activity_and_commands(self):
        for project, authorized in (("a", True), ("b", False)):
            scope = {"project_id": project, "provider": "antigravity"}
            if project == "b":
                await self.host.registry.call("external_agents.logout", consumer_id="a", agent_name="antigravity")
            await self.login("review", "antigravity", project, consumer=project)
            await self.call("threads", **scope)
            self.host.tools.providers["exec_command"].commands_enabled = authorized
            scope["thread_id"] = "review"
            history = await self.call("history", **scope)
            self.assertEqual(history["items"][1]["kind"], "command")
            self.assertEqual(history["items"][1]["state"], "completed")
            controls = await self.call("controls", **scope)
            self.assertEqual(controls["permission"]["value"], "auto" if authorized else "default")
            self.assertEqual(bool(controls["notice"]), not authorized)
            await self.call("send", **scope, text="stream")
            result = await self.state(scope, "idle")
            self.assertEqual([r["text"] for r in result["items"][-4:]], ["Intro", "Short summary", "output", "complete"])
            commands = (await self.call("controls", **scope))["commands"]
            self.assertEqual(commands, [{"id": "/test", "name": "Run"}])

    async def test_directory_scope_and_saved_history(self):
        await self.host.projects.create("Unbound", project_id="empty")
        result = await self.providers.call("provider.list", {"project_id": "empty"})
        self.assertFalse(any(item["available"] for item in result["items"]))
        with self.assertRaises(RuntimeFault):
            await self.call("new", project_id="empty")
        with self.assertRaises(RuntimeFault):
            await self.call("new", cwd=str(Path.cwd()))
        with self.assertRaises(RuntimeFault):
            await self.call("threads", provider="other")
        self.assertEqual((await self.call("threads"))["items"], [])
        for tid in ("past", "moved", "busy", "external"):
            await self.login(tid)
        threads = await self.call("threads")
        self.assertEqual({r["id"] for r in threads["items"]}, {"past", "busy", "external", "moved"})
        self.assertNotIn("foreign", {t["id"] for t in threads["items"]})
        for tid in ("foreign", "moved", "busy", "external"):
            with self.assertRaises(RuntimeFault):
                await self.call("send", thread_id=tid, text="message")
        self.assertTrue((await self.call("history", thread_id="busy"))["read_only"])
        self.assertTrue((await self.call("history", thread_id="external"))["read_only"])
        page = await self.call("history", thread_id="past")
        self.assertEqual(page["items"][0]["text"], "newer")
        older = await self.call("history", thread_id="past", cursor=page["cursor"])
        self.assertEqual(older["items"][0]["text"], "older")
        self.assertIsNone(older["cursor"])
        await self.login("past", "antigravity")
        await self.call("threads", provider="antigravity")
        past = await self.call("history", provider="antigravity", thread_id="past")
        self.assertEqual([item["text"] for item in past["items"]], ["question", "one two"])

    async def test_session_controls_and_live_context_follow_actual_provider_choices(self):
        for provider in ("codex", "antigravity"):
            created = await self.call("new", provider=provider)
            scope = dict(thread_id=created["id"], provider=provider)
            controls = await self.call("controls", **scope)
            self.assertEqual(controls["model"]["value"], "base")
            if provider == "antigravity":
                self.assertEqual(controls["commands"], [{"id": "/goal", "name": "Goal"}])
            for option, value in [("model", "hidden"), ("permission", "dangerFullAccess"), ("effort", "unknown")]:
                with self.assertRaises(RuntimeFault):
                    await self.call("configure", **scope, option=option, value=value)
            for option, value in [("model", "advanced"), ("effort", "high")]:
                settings = await self.call("configure", **scope, option=option, value=value)
                self.assertEqual(settings[option]["value"], value)
            if provider == "codex":
                with self.assertRaises(RuntimeFault):
                    await self.call("configure", **scope, option="window", value="-1")
                self.host.tools.providers["exec_command"].commands_enabled = True
                permission = "workspaceWrite"
            else:
                page = await self.call("history", **scope)
                self.assertEqual(page["context_usage"]["context_window_tokens"], 4096)
                permission = "plan"
            selected = await self.call("configure", **scope, option="permission", value=permission)
            self.assertEqual(selected["permission"]["value"], permission)
            await self.call("send", **scope, text="check controls")
            page = await self.state(scope, "waiting")
            self.assertEqual(page["context_usage"]["input_tokens"], 100)
            self.assertEqual(page["context_usage"]["context_window_tokens"], 4096)
            self.assertEqual(page["live"], "part ")
            with self.assertRaises(RuntimeFault):
                await self.call("configure", **scope, option="model", value="base")
            await self.call("approve", **scope, request_id=page["pending"]["id"], allow=False)
            await self.state(scope, "idle")
            if provider == "codex":
                configured = await self.call("configure", **scope, option="window", value="8192")
                self.assertEqual(configured["context_window"], 8192)

    async def test_steer_decide_and_replay(self):
        for provider in ("codex", "antigravity"):
            key = secrets.token_hex(16)
            first, replay = await asyncio.gather(*(self.call("new", provider=provider, key=key) for _ in range(2)))
            self.assertEqual(first, replay)
            thread = {"provider": provider, "thread_id": first["id"]}
            key = secrets.token_hex(16)
            sent = await self.call("send", **thread, key=key, text="first")
            self.assertEqual(sent, await self.call("send", **thread, key=key, text="first"))
            with self.assertRaises(RuntimeFault):
                await self.call("send", **thread, key=key, text="other")
            history = await self.state(thread, "waiting")
            self.assertEqual(history["live"], "part ")
            self.assertEqual(history["sequence"], 1)
            request = history["pending"]["id"]
            await self.call("send", **thread, text="follow up")
            for changes in ({"allow": "true"}, {"project_id": "b"}, {"request_id": "wrong"}):
                with self.assertRaises(RuntimeFault):
                    await self.call("approve", **{**thread, "request_id": request, "allow": True, **changes})
            await self.call("approve", **thread, request_id=request, allow=provider == "antigravity")
            with self.assertRaises(RuntimeFault):
                await self.call("approve", **thread, request_id=request, allow=True)
            history = await self.state(thread, "idle")
            answer = "part yes" if provider == "antigravity" else "part decline"
            self.assertEqual(history["items"][-1]["text"], answer)
            self.assertFalse(history["live"])

    async def test_cancel_and_rebind_active_projects(self):
        async def run(provider, project):
            scope = {"provider": provider, "project_id": project}
            thread = {**scope, "thread_id": (await self.call("new", **scope))["id"]}
            await self.call("send", **thread, text="start")
            await self.state(thread, "waiting")
            return thread
        a, b = await asyncio.gather(run("codex", "a"), run("antigravity", "b"))
        for thread in (a, b):
            await self.call("stop", **thread)
            stopped = await self.state(thread, "interrupted")
            self.assertNotIn("pending", stopped)
            if thread["provider"] == "codex":
                self.assertEqual(stopped["items"][0]["state"], "unknown")
        project = await self.host.projects.get("a")
        key = secrets.token_hex(16)
        await self.call("new", key=key)
        original = next(c for c in self.providers.clients.values() if c.project == "a")
        await self.host.projects.update("a", "a", expected_revision=project["revision"],
                                        folder=Path((await self.host.projects.get("b"))["folder"]))
        await asyncio.wait_for(original.rpc.process.wait(), 5)
        with self.assertRaises(RuntimeFault):
            await self.call("history", **a)
        with self.assertRaises(RuntimeFault) as caught:
            await self.call("new", key=key)
        self.assertEqual(caught.exception.code, "IDEMPOTENCY_CONFLICT")
        self.assertEqual((await self.call("history", **b))["state"], "interrupted")

    async def test_antigravity_matches_uri_style_windows_cwd(self):
        import importlib.util
        from pathlib import PureWindowsPath
        from unittest.mock import AsyncMock

        path = Path(__file__).resolve().parents[1] / "integrations/antigravity/provider/provider.py"
        spec = importlib.util.spec_from_file_location("oea_antigravity_test", path,
                                                      submodule_search_locations=[str(path.parent)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(module)

        match = module._matches_directory
        project = PureWindowsPath(r"C:\Projects\Sample Project")
        self.assertTrue(match(r"C:\Projects\Sample Project", project))
        self.assertTrue(match("C:/Projects/Sample Project", project))
        self.assertTrue(match("/C:/Projects/Sample%20Project", project))
        self.assertTrue(match("/c:/Projects/Sample%20Project", project))
        self.assertTrue(match("/C:/Projects/Demo-App", PureWindowsPath(r"C:\Projects\Demo-App")))
        self.assertTrue(match("/C:/Projects/Sample%2520Project", PureWindowsPath(r"C:\Projects\Sample%20Project")))
        self.assertFalse(match(r"C:\Projects\Sample%20Project", project))
        self.assertFalse(match("/C:/Projects/Sample%20Project/sub", project))
        self.assertFalse(match("/C:/Projects/Other%20Project", project))
        self.assertFalse(match("/C:/Projects/Sample%20Project/../Sample%20Project", project))
        self.assertFalse(match("", project))
        self.assertFalse(match(None, project))

        if os.name == "nt":
            with tempfile.TemporaryDirectory(prefix="oea space ") as folder:
                directory = Path(folder).resolve()
                provider = module.Provider(project="p", provider="antigravity", directory=directory,
                                           emit=AsyncMock(), executable=("agy",))
                provider.capabilities = {"sessionCapabilities": {"list": {}}}
                provider.connect = AsyncMock()
                encoded = "/" + directory.as_posix().replace(" ", "%20")
                provider.rpc = AsyncMock()
                provider.rpc.request.return_value = {"sessions": [
                    {"sessionId": "ok", "cwd": encoded},
                    {"sessionId": "sub", "cwd": encoded + "/sub"},
                ]}
                thread = await provider.native_thread("ok")
                self.assertEqual(thread.id, "ok")
                with self.assertRaises(RuntimeFault) as denied:
                    await provider.native_thread("sub")
                self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
