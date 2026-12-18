"""Exercise the paired adapter with real pipes and deterministic CLI peers."""

import asyncio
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
                "loadSession": True, "sessionCapabilities": {"list": {}}}} if acp else {})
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
        elif method in ("session/list", "thread/list"):
            field = "sessionId" if acp else "id"
            batch = [{field: key, "cwd": folder} for key in ("past", "busy", "external", "moved", "review")]
            batch.append({field: "foreign", "cwd": str(Path(folder).parent)})
            send(id=rid, result={"sessions" if acp else "data": batch})
        elif method in ("thread/read", "thread/resume", "thread/start"):
            tid = params.get("threadId", secrets.token_hex(8))
            if method != "thread/read":
                assert params["approvalsReviewer"] == "user" and params["sandbox"] == "read-only"
                assert tid not in ("busy", "moved", "external")
            send(id=rid, result={"thread": {"id": tid, "cwd": str(Path(folder).parent) if tid == "moved" else folder,
                                           "status": {"type": "notLoaded"}}})
        elif method == "thread/turns/list":
            first = not params.get("cursor")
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
            update("user_message_chunk", "question")
            if tid == "review":
                acp_event("tool_call", toolCallId="review", title="Test", kind="execute", status="in_progress")
                acp_event("tool_call_update", toolCallId="review", status="completed")
                options[-1]["currentValue"] = "auto"
                send(id=rid, result={"configOptions": options})
                continue
            update("agent_message_chunk", "one")
            update("agent_message_chunk", " two")
            send(id=rid, result={})
        elif method == "session/new":
            tid = secrets.token_hex(8)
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
            if params["input"][0]["text"] == "check controls":
                assert params["model"] == "advanced" and params["effort"] == "high"
                assert params["sandboxPolicy"]["type"] == "workspaceWrite"
            turn = {"threadId": tid, "turnId": "turn"}
            send(id=rid, result={"turn": {"id": "turn"}})
            send(method="turn/started", params={"threadId": tid, "turn": {"id": "turn"}})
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
                "last": {"totalTokens": 100}, "total": {"totalTokens": 12000}, "modelContextWindow": 4096}})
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
    peer(sys.argv[2] == "antigravity")
    sys.exit()


from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.web.mobile_providers import Providers


class MobileProvidersTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.host = await self.enterAsyncContext(Host(root / "state"))
        for name in ("a", "b"):
            (root / name).mkdir()
            await self.host.projects.create(name, project_id=name, folder=root / name)
        self.events = asyncio.Queue()
        self.received = []
        self.enterContext(patch("oea.web.mobile_provider_rpc.command",
            lambda product: (sys.executable, "-I", "-B", "-u", str(Path(__file__).resolve()), "peer", product)))
        self.providers = Providers(self.host, self.receive)
        self.addAsyncCleanup(self.providers.close)

    async def receive(self, event):
        self.received.append(event)
        await self.events.put(event)

    async def call(self, op, **args):
        if op in ("new", "send"):
            args.setdefault("key", secrets.token_hex(16))
        return await self.providers.call("provider." + op, {"project_id": "a", "provider": "codex", **args})

    async def state(self, thread, expected):
        async with asyncio.timeout(5):
            while True:
                history = await self.call("history", **thread)
                if history["state"] == expected:
                    return history
                await self.events.get()

    async def test_codex_activity_skill_and_elicitation(self):
        await self.call("threads")
        past = await self.call("history", thread_id="review")
        self.assertEqual([row["kind"] for row in past["items"]], ["reasoning", "command"])
        self.assertNotIn("private", str(past))
        scope = {"thread_id": (await self.call("new"))["id"]}
        controls = await self.call("controls", **scope)
        self.assertEqual(controls["commands"], [{"id": "$review", "name": "Review"}])
        with self.assertRaises(RuntimeFault):
            await self.call("configure", **scope, option="approval", value="auto_review")
        next(iter(self.providers.clients.values())).commands = True
        settings = await self.call("configure", **scope, option="approval", value="auto_review")
        self.assertEqual(settings["permission"]["value"], "readOnly")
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
            await self.call("threads", **scope)
            client = next(c for c in self.providers.clients.values() if c.project == project)
            client.commands = authorized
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
        threads = await self.call("threads")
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
                client = next(c for c in self.providers.clients.values() if c.provider == provider)
                client.commands = True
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
