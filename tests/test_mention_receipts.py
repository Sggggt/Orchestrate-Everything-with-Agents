"""Mention delivery through the public registry, with a controlled provider boundary."""

import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oea.contracts.errors import RuntimeFault
from oea.plugins.providers.client import Client
from oea.runtime.host import Host


class Conversation:
    """Delay preparation or dispatch without inspecting the host's wait queues."""

    def __init__(self, prepare_error=None):
        self.prepare_error = prepare_error
        self.prepared = asyncio.Event()
        self.dispatched = asyncio.Event()
        self.release = asyncio.Event()
        self.block = None
        self.sent = []
        self.attempts = 0

    async def call(self, client, method, thread, **params):
        self.client, self.thread = client, thread
        if method == "prepare":
            self.attempts += 1
            error = self.prepare_error
            self.prepared.set()
            if self.block == "prepare":
                await self.release.wait()
            if error:
                raise RuntimeFault(error, "Not dispatched")
            return {}
        if method != "wake":
            raise AssertionError(method)
        self.sent.append(params["message"]["id"])
        self.dispatched.set()
        if self.block == "wake":
            await self.release.wait()
            raise RuntimeFault("PROVIDER_TIMEOUT", "Dispatch outcome unknown")
        return {"state": "running"}

    async def idle(self):
        await self.client.receive({"method": "event", "params": {
            "kind": "provider", "thread_id": self.thread, "turn_idle": True}})


class MentionReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="oea-mentions-")))
        self.threads = {}

        async def provider(client, method, tid=None, **params):
            return await self.threads[tid].call(client, method, tid, **params)

        self.enterContext(patch.object(Client, "call", provider))
        folder = root / "project"
        folder.mkdir()
        self.host = await self.enterAsyncContext(Host(root / "state"))
        await self.host.projects.create("Project", project_id="p", folder=folder)
        self.scope = {"project_id": "p", "session_id": (await self.host.sessions.create("p"))["id"]}
        self.board = next(row["id"] for row in (await self.host.boards.list(**self.scope))["items"]
                          if row["scope"] == "session")

    async def as_member(self, name, operation, **params):
        return await self.host.registry.call(operation, params, consumer_id=name, connection_id="client-" + name,
                                             agent_name="antigravity", provider_thread_id=name)

    async def join(self, name, error=None):
        thread = self.threads[name] = Conversation(error)
        self.addCleanup(thread.release.set)
        thread.member = (await self.as_member(name, "members.join", **self.scope))["id"]
        return thread

    async def mention(self, key, *threads):
        return await self.host.registry.call("messages.send", {"spec": {
            "board_id": self.board, "idempotency_key": key, "content": "Review",
            "external_mentions": [thread.member for thread in threads]}}, user_initiated=True)

    async def receipt(self, message, *, wait_for=None):
        async with asyncio.timeout(5):
            while True:
                result = await self.host.registry.call("messages.get", {"project_id": "p", "message_id": message["id"]})
                if wait_for is None or {i["target"]: i["reason"] for i in result["issues"]} == wait_for:
                    return result
                await asyncio.sleep(0.01)

    async def mark(self, name, message):
        async with asyncio.timeout(5):
            return await self.as_member(name, "members.mark_read", position=message["position"], **self.scope)

    async def reply(self, name, message):
        return await self.as_member(name, "messages.send", spec={
            "board_id": self.board, "content": "Noted", "reply_to": message["id"],
            "idempotency_key": "response-" + message["id"]})

    async def test_mixed_recipients_cannot_acknowledge_each_others_waits(self):
        free = await self.join("free")
        busy = await self.join("busy", "PROVIDER_BUSY")
        external = await self.join("external", "PROVIDER_EXTERNAL_CONTROL")
        message = await self.mention("shared", free, busy, external)
        waiting = {busy.member: "WAKE_PENDING", external.member: "WAKE_EXTERNAL"}
        await self.receipt(message, wait_for=waiting)
        await asyncio.wait_for(free.dispatched.wait(), 5)
        await self.as_member("busy", "messages.list", board_id=self.board, project_id="p")
        for name in ("free", "busy", "external"):
            page = await self.as_member(name, "members.inbox", **self.scope)
            self.assertEqual([row["id"] for row in page["items"]], [message["id"]])
        self.assertTrue(all(row["read_at"] is None for row in (await self.receipt(message))["deliveries"]))

        await self.mark("external", message)
        current = await self.receipt(message)
        self.assertEqual([(i["target"], i["reason"]) for i in current["issues"]], [(busy.member, "WAKE_PENDING")])
        self.assertEqual({row["member_id"] for row in current["deliveries"] if row["read_at"]}, {external.member})
        self.assertFalse((await self.as_member("external", "members.inbox", **self.scope))["items"])

        busy.prepare_error = None
        await self.reply("busy", message)
        current = await self.receipt(message)
        self.assertFalse(current["issues"])
        self.assertEqual({row["member_id"] for row in current["deliveries"] if row["read_at"]},
                         {busy.member, external.member})
        later = await self.mention("later", busy)
        await asyncio.wait_for(busy.dispatched.wait(), 5)
        self.assertEqual(busy.sent, [later["id"]])
        self.assertEqual(free.sent, [message["id"]])
        self.assertEqual((external.attempts, external.sent), (1, []))

    async def test_mark_read_cancels_only_a_prefix_and_reply_only_the_selected_queued_message(self):
        busy = await self.join("busy", "PROVIDER_BUSY")
        messages = []
        for key in ("first", "second", "third", "fourth"):
            item = await self.mention(key, busy)
            await self.receipt(item, wait_for={busy.member: "WAKE_PENDING"})
            messages.append(item)
        first, second, third, fourth = messages
        await self.reply("busy", fourth)
        await self.mark("busy", second)
        await self.mark("busy", first)
        for message in (first, second, fourth):
            current = await self.receipt(message)
            self.assertFalse(current["issues"])
            self.assertIsNotNone(current["deliveries"][0]["read_at"])
        page = await self.as_member("busy", "members.inbox", **self.scope)
        self.assertEqual([row["id"] for row in page["items"]], [third["id"]])
        self.assertEqual(page["items"][0]["issues"][0]["reason"], "WAKE_PENDING")
        busy.prepare_error = None
        await busy.idle()
        await self.receipt(third, wait_for={})
        self.assertEqual(busy.sent, [third["id"]])
        self.assertFalse((await self.mention("fourth", busy))["issues"])

    async def test_read_during_preparation_cannot_recreate_a_wait_or_dispatch_a_stale_request(self):
        for error in (None, "PROVIDER_BUSY"):
            name = "ready" if error is None else "busy"
            with self.subTest(prepare=name):
                thread = await self.join(name, error)
                thread.block = "prepare"
                message = await self.mention(name, thread)
                await asyncio.wait_for(thread.prepared.wait(), 5)
                await self.mark(name, message)
                thread.prepare_error = None
                thread.release.set()
                later = await self.mention("after-" + name, thread)
                await asyncio.wait_for(thread.dispatched.wait(), 5)
                self.assertEqual(thread.sent, [later["id"]])
                self.assertFalse((await self.receipt(message))["issues"])

    async def test_busy_then_external_control_stops_waiting_without_dispatch(self):
        thread = await self.join("one", "PROVIDER_BUSY")
        message = await self.mention("first", thread)
        await self.receipt(message, wait_for={thread.member: "WAKE_PENDING"})
        thread.prepare_error = "PROVIDER_EXTERNAL_CONTROL"
        await thread.idle()
        await self.receipt(message, wait_for={thread.member: "WAKE_EXTERNAL"})
        thread.prepare_error = None
        await thread.idle()
        later = await self.mention("second", thread)
        await asyncio.wait_for(thread.dispatched.wait(), 5)
        self.assertEqual(thread.sent, [later["id"]])
        self.assertEqual((await self.receipt(message))["issues"][0]["reason"], "WAKE_EXTERNAL")
        await self.reply("one", message)
        self.assertFalse((await self.receipt(message))["issues"])

    async def test_read_during_dispatch_does_not_cancel_or_erase_an_unknown_outcome(self):
        thread = await self.join("in-flight")
        thread.block = "wake"
        message = await self.mention("attempt", thread)
        await asyncio.wait_for(thread.dispatched.wait(), 5)
        await self.mark("in-flight", message)
        thread.release.set()
        final = await self.receipt(message, wait_for={thread.member: "WAKE_UNCONFIRMED"})
        self.assertEqual(final["issues"][0]["code"], "PROVIDER_TIMEOUT")
        self.assertIsNotNone(final["deliveries"][0]["read_at"])
        await self.reply("in-flight", message)
        replay = await self.mention("attempt", thread)
        self.assertEqual(replay["issues"], final["issues"])
        self.assertEqual(thread.sent, [message["id"]])
