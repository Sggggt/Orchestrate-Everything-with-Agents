"""ACP child views are derived from events on one authorized connection."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from oea.contracts.errors import RuntimeFault
from oea.peer.providers import public_children
from oea.plugins.providers.acp_children import ACPChildren
from oea.plugins.providers.activity import activity
from oea.plugins.providers.api import MESSAGE_CHUNK
from oea.plugins.providers.cli import CLIProvider


class ChildSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "project"
        self.directory.mkdir()
        self.client = ACPChildren()
        self.client.directory = self.directory
        self.client.threads = {name: SimpleNamespace(items=[]) for name in ("first", "second")}
        self.client.emit = AsyncMock()

    async def update(self, sid, kind, **data):
        def tool(key, update, previous):
            return activity(key, "command", "Command", update["rawInput"]["command"])
        return await self.client.child_update(sid, dict(sessionUpdate=kind, **data), tool)

    async def announce(self, sid, child, **fields):
        await self.update(sid, "subagent_update", sessionId=child, **fields)

    async def test_projected_acp_settings_require_an_actual_advertised_command(self):
        thread = SimpleNamespace(loaded=True, controls=SimpleNamespace(commands=[{"id": "/permissions"}, {"id": "/help"}]))
        client = SimpleNamespace(projected=True, action="acp", threads={"first": thread}, submit=AsyncMock(),
                                 rpc=SimpleNamespace(reader=SimpleNamespace(done=lambda: False)))
        with self.assertRaises(RuntimeFault):
            await CLIProvider.send(client, "first", " /permissions full")
        for text in ("/permissions/file.txt", "Describe /permissions", "```\n/permissions\n```", "/help", "/mode"):
            await CLIProvider.send(client, "first", text)
            client.submit.assert_awaited_with(thread, text, ())

    async def test_parentage_and_directory_changes_invalidate_descendants(self):
        self.assertEqual((await self.client.children("first"))["items"], [])
        await self.announce("missing", "unrelated")
        await self.announce("first", "child", cwd=str(self.directory))
        await self.announce("child", "grandchild")
        await self.announce("grandchild", "first")
        await self.announce("second", "grandchild")
        await self.announce("first", "outside", cwd=str(self.directory.parent))
        await self.announce("first", "extra", additionalDirectories=[str(self.directory.parent)])
        self.assertEqual([r["id"] for r in (await self.client.children("first"))["items"]], ["child"])
        self.assertEqual((await self.client.children("second"))["items"], [])
        self.assertEqual((await self.client.child_history("first", "grandchild"))["parent_id"], "child")
        for root, target in (("first", "first"), ("second", "grandchild"), ("first", "outside"),
                             ("first", "extra"), ("first", "unrelated")):
            with self.assertRaises(RuntimeFault):
                await self.client.child_history(root, target)
        await self.announce("first", "child", additionalDirectories=[str(self.directory.parent)])
        with self.assertRaises(RuntimeFault):
            await self.client.child_history("first", "grandchild")
        self.assertEqual((await self.client.children("first"))["items"], [])

    async def test_replaying_the_same_child_report_preserves_text_and_chunk_ids(self):
        await self.announce("first", "child")
        direction = dict(senderSessionId="child", recipientSessionId="first", messageId="answer")
        text = "a" * (MESSAGE_CHUNK + 1)
        for part in (text, "b"):
            await self.update("child", "session_message_chunk", **direction, content={"type": "text", "text": part})
        streamed = await self.client.child_history("first", "child")
        self.assertEqual(len({row["id"] for row in streamed["items"]}), 2)
        self.client.child_sessions.clear()
        await self.announce("first", "child")
        for _ in range(2):
            await self.update("child", "session_message", **direction, content={"type": "text", "text": text + "b"})
            self.assertEqual(await self.client.child_history("first", "child"), streamed)

    async def test_projected_reader_only_gets_the_childs_report_to_its_parent(self):
        await self.announce("first", "child", state={"state": "running"}, title="Review")
        self.assertEqual(self.client.threads["first"].items[0]["child_ids"], ["child"])
        await self.update("child", "agent_message_chunk", content={"type": "text", "text": "draft"})
        await self.update("child", "agent_thought_chunk", content={"type": "text", "text": "thought"})
        await self.update("child", "tool_call", toolCallId="one", rawInput={"command": "private command"})
        await self.update("child", "session_message", senderSessionId="child", recipientSessionId="second",
                          content=[{"type": "text", "text": "unrelated note"}])
        local = await self.client.child_history("first", "child")
        self.assertTrue(local["read_only"])
        self.assertIn("private command", str(local))
        self.assertNotIn("thought", str(local))
        remote = public_children("child_history", local)
        self.assertEqual((remote["state"], remote["items"]), ("running", []))
        await self.update("child", "session_message", senderSessionId="child", recipientSessionId="first",
                          content=[{"type": "text", "text": "Ready"}])
        await self.announce("first", "child", state={"state": "idle", "stopReason": "end_turn"})
        remote = public_children("child_history", await self.client.child_history("first", "child"))
        self.assertEqual(remote["state"], "completed")
        self.assertEqual([r["text"] for r in remote["items"]], ["Ready"])
        self.client.emit.assert_awaited_with({"kind": "provider", "thread_id": "first", "child_id": "child"})
