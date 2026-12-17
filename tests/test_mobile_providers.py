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
        elif method == "model/list":
            send(id=rid, result={"data": [{"model": key, "displayName": key, "isDefault": key == "base",
                "defaultReasoningEffort": "low",
                "supportedReasoningEfforts": [{"reasoningEffort": v} for v in levels]}
                for key, levels in (("base", ["low"]), ("advanced", ["low", "high"]))]})
        elif method == "thread/unsubscribe":
            send(id=rid, result={"status": "unsubscribed"})
        elif method in ("session/list", "thread/list"):
            field = "sessionId" if acp else "id"
            batch = [{field: key, "cwd": folder} for key in ("past", "busy", "external", "moved")]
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
            send(id=rid, result={"data": [{"id": "last" if first else "first",
                "status": {"busy": "inProgress", "external": "interrupted"}.get(tid, "completed"), "items": [
                    {"id": "response", "type": "agentMessage", "text": "newer" if first else "older"}]}],
                "nextCursor": "more" if first else None})
        elif method == "session/load":
            tid = params["sessionId"]
            update("user_message_chunk", "question")
            update("agent_message_chunk", "one")
            update("agent_message_chunk", " two")
            send(id=rid, result={})
        elif method == "session/new":
            tid = secrets.token_hex(8)
            send(id=rid, result={"sessionId": tid, "configOptions": options})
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
        self.enterContext(patch("oea.web.mobile_provider_rpc.command",
            lambda product: (sys.executable, "-I", "-B", "-u", str(Path(__file__).resolve()), "peer", product)))
        self.providers = Providers(self.host, self.events.put)
        self.addAsyncCleanup(self.providers.close)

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
            self.assertNotIn("pending", await self.state(thread, "interrupted"))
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
