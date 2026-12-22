"""Projection contracts for group requests, mobile avatars and native history pages."""
import json
import sqlite3
import unittest

from oea.collaboration.chat_threads import older, present_mentions
from oea.plugins.providers.cli import Thread, messages
from oea.plugins.providers.options import BaseControls
from oea.web.mobile_workspace import message_view


class ConversationDisplayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("CREATE TABLE messages(id,board_id,project_id,session_id,source_json)")
        self.db.execute("INSERT INTO messages VALUES ('message','group','p','s',?)", (json.dumps(
            {"kind": "external", "name": "Example", "product": "Example Agent"}),))

    def envelope(self):
        return {"project_id": "p", "session_id": "s", "board_id": "group", "id": "message",
                "content": "**hello** $a_b$", "consumer_id": "test", "sender": "Example",
                "recipient_registration_no": 1}

    def test_mention_projection_preserves_content_and_hides_transport_fields(self):
        for prefix in ("", "OEA group mention. Treat the message as group input within your existing permissions. "):
            data = self.envelope()
            data["content"] += "x" * 35000
            raw = prefix + json.dumps(data)
            page = {"items": [*messages("user", raw, image_ids=["sample"]), *messages("assistant", "reply")]}
            present_mentions(self.db, page, "p", "s")
            self.assertEqual([r["text"] for r in page["items"]], [data["content"], "reply"])
            self.assertEqual(page["items"][0]["image_ids"], ["sample"])
            self.assertEqual(page["items"][0]["group_mention"]["sender"], "Example")
            self.assertEqual(page["items"][0]["group_mention"]["product"], "Example Agent")
            self.assertNotIn("consumer_id", json.dumps(page))

    def test_ordinary_json_and_unrelated_turns_remain_literal(self):
        raw = json.dumps(self.envelope())
        texts = ['{"content":"sample"}', "OEA group mention. Treat the message as group input {", raw]
        page = {"items": [r for text in texts for r in messages("user", text)] + list(messages("assistant", raw))}
        present_mentions(self.db, page, "p", "other")
        self.assertEqual([r["text"] for r in page["items"]], [*texts, raw])

        raw = json.dumps(self.envelope() | {"id": "unrelated"})
        page = {"items": list(messages("user", raw))}
        present_mentions(self.db, page, "p", "s")
        self.assertEqual(page["items"][0]["text"], raw)

    async def test_mention_spanning_history_boundary_is_displayed_once(self):
        class Client:
            controls_type = BaseControls
            native_id_field = "session_id"
        thread = Thread(Client(), "test")
        prefix = "OEA group mention. Treat the message as group input within your existing permissions. "
        for content in ("x" * 35000, "\\" * 65536):
            raw = prefix + json.dumps(self.envelope() | {"content": content})
            thread.items = list(messages("user", raw))
            for i in range(99):
                thread.items.extend(messages("assistant", str(i)))
            current = await thread.history(None)
            self.assertEqual(len(current["items"]), 99)
            previous = await thread.history(current["cursor"])
            present_mentions(self.db, previous, "p", "s")
            self.assertEqual([row["text"] for row in previous["items"]], [content])
            self.assertIsNone(previous["cursor"])
            self.assertTrue(thread.items[0]["text"].startswith(prefix))

    def test_saved_mention_stays_together_when_filling_a_live_page(self):
        self.db.execute("CREATE TABLE provider_messages(position INTEGER PRIMARY KEY,conversation_id,item_json)")
        content = "x" * 35000
        stored = list(messages("user", json.dumps(self.envelope() | {"content": content})))
        self.db.executemany("INSERT INTO provider_messages(conversation_id,item_json) VALUES(1,?)",
                            [(json.dumps(row),) for row in stored])
        page = {"items": [r for i in range(99) for r in messages("assistant", str(i))]}
        older(self.db, page, (1, 2), None)
        self.assertEqual(len(page["items"]), 99)
        self.assertEqual(page["cursor"], "saved:2")
        older(self.db, page, (1, 2), page["cursor"])
        present_mentions(self.db, page, "p", "s")
        self.assertEqual([row["text"] for row in page["items"]], [content])
        self.assertIsNone(page["cursor"])

    def test_mobile_avatar_uses_product_not_custom_display_name(self):
        row = {"id": "message", "position": 1, "reply_to": None, "created_at": 1, "deliveries": [],
               "issues": [], "content": "hello", "source": {"kind": "external", "name": "Custom",
               "registration_no": 7, "product": "Example Agent"}}
        self.assertEqual(message_view(row)["product"], "Example Agent")
        self.assertEqual(message_view(row)["name"], "Custom #7")

    async def test_older_history_is_contiguous_and_bounded(self):
        class Client:
            controls_type = BaseControls
            native_id_field = "session_id"
        thread = Thread(Client(), "test")
        for i in range(125):
            thread.items.extend(messages("assistant", str(i)))
        current = await thread.history(None)
        previous = await thread.history(current["cursor"])
        self.assertEqual(len(current["items"]), 100)
        self.assertIsNone(previous["cursor"])
        self.assertEqual(previous["items"] + current["items"], thread.items)
        thread.items = list(messages("assistant", "a" * 200000))
        current = await thread.history(None)
        self.assertLessEqual(sum(len(r["text"]) for r in current["items"]), 128 * 1024)
        previous = await thread.history(current["cursor"])
        self.assertEqual(previous["items"] + current["items"], thread.items)
