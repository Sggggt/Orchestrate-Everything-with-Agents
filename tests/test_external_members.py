"""External chat identity, durable delivery and offline conversion contracts."""

from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest

from oea import AgentDefinition, MessageSpec
from oea.contracts.errors import RuntimeFault
from oea.migration.upgrade import upgrade_state
from oea.runtime.host import Host


class ExternalMemberTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="oea-external-")
        self.root = Path(self.temp.name)
        self.host = await Host(self.root / "state").__aenter__()
        await self.host.projects.create("Example", project_id="p")
        self.session = await self.host.sessions.create("p")
        self.other = await self.host.sessions.create("p")
        self.board = next(item["id"] for item in (await self.host.boards.list("p", session_id=self.session["id"]))["items"] if item["scope"] == "session")

    async def asyncTearDown(self):
        await self.host.aclose()
        self.temp.cleanup()

    async def call(self, name, consumer="a", session=None, **params):
        return await self.host.registry.call("members." + name, {"session_id": session or self.session["id"], "project_id": "p", **params}, consumer_id=consumer, agent_name="Codex")

    async def send(self, key, targets=(), consumer=None, **options):
        return await self.host.registry.call("messages.send", {"spec": MessageSpec(board_id=self.board, content="Review this", external_mentions=targets,
            idempotency_key=key, **options).model_dump(mode="json")}, consumer_id=consumer, agent_name="Codex")

    async def test_explicit_join_same_product_distinct_conversations_and_reconnect(self):
        self.assertEqual((await self.call("list"))["items"], [])
        with self.assertRaises(RuntimeFault) as error:
            await self.send("unjoined", consumer="a")
        self.assertEqual(error.exception.code, "EXTERNAL_LOGIN_REQUIRED")
        a, b = await self.call("join"), await self.call("join", "b")
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(a["name"], "Codex")
        self.assertEqual((await self.call("join"))["id"], a["id"])
        receipt = await self.send("to-b", (b["id"],), consumer="a")
        self.assertEqual(receipt["source"]["kind"], "external")
        self.assertEqual(receipt["source"]["member_id"], a["id"])
        self.assertEqual(receipt["deliveries"][0]["member_id"], b["id"])
        self.assertEqual(receipt["deliveries"][0]["status"], "delivered")
        self.assertIsNone(receipt["deliveries"][0]["run_id"])
        self.assertTrue((await self.send("to-b", (b["id"],), consumer="a"))["reused"])
        self.assertEqual((await self.call("inbox"))["items"], [])
        await self.host.aclose()
        self.host = await Host(self.root / "state").__aenter__()
        await self.host.registry.call("external_agents.login", {"registration_no": b["registration_no"]}, consumer_id="b", agent_name="Codex")
        page = await self.call("inbox", "b")
        self.assertEqual([item["id"] for item in page["items"]], [receipt["id"]])
        await self.call("mark_read", "b", position=page["next_position"])
        self.assertEqual((await self.call("inbox", "b"))["items"], [])
        self.assertEqual(len((await self.call("inbox", "b", after=0))["items"]), 1)

    async def test_leave_and_cross_chat_deliveries(self):
        member = await self.call("join")
        foreign = await self.call("join", "b", session=self.other["id"])
        receipt = await self.send("cross", (member["id"], foreign["id"]))
        self.assertEqual({item["kind"] for item in receipt["deliveries"]}, {"external"})
        self.assertEqual(receipt["issues"][0]["target"], foreign["id"])
        with self.assertRaises(RuntimeFault):
            await self.call("mark_read", "b", session=self.other["id"], position=receipt["position"])
        await self.call("leave")
        stopped = await self.send("left", (member["id"],))
        self.assertEqual(stopped["deliveries"], [])
        self.assertEqual(stopped["issues"][0]["reason"], "NOT_DELIVERED")
        self.assertEqual(len((await self.call("inbox"))["items"]), 1)
        self.assertEqual((await self.call("join"))["id"], member["id"])

    async def test_reply_acknowledges_only_its_target_without_skipping_earlier_unread_messages(self):
        member = await self.call("join")
        other = await self.call("join", "b")
        earlier = await self.send("earlier", [member["id"]], notify_only=True)
        target = await self.send("target", [member["id"], other["id"]], notify_only=True)
        await self.send("topic", consumer="a", topic_id=target["id"])
        await self.host.registry.call("messages.send", {"spec": {"board_id": self.board, "content": "Noted",
            "reply_to": target["id"], "idempotency_key": "user-reply"}}, user_initiated=True)
        self.assertEqual([item["id"] for item in (await self.call("inbox"))["items"]],
                         [earlier["id"], target["id"]])
        reply = await self.send("reply", consumer="a", reply_to=target["id"])
        self.assertEqual(reply["reply_to"], target["id"])
        self.assertEqual(reply["deliveries"], [])
        self.assertEqual([item["id"] for item in (await self.call("inbox"))["items"]], [earlier["id"]])
        self.assertEqual([item["id"] for item in (await self.call("inbox", "b"))["items"]], [target["id"]])
        receipt = await self.host.messages.get(target["id"], project_id="p")
        read = {item["member_id"]: item["read_at"] for item in receipt["deliveries"]}
        self.assertIsNotNone(read[member["id"]])
        self.assertIsNone(read[other["id"]])
        self.assertTrue((await self.send("reply", consumer="a", reply_to=target["id"]))["reused"])
        replay = await self.host.messages.get(target["id"], project_id="p")
        self.assertEqual(replay["deliveries"], receipt["deliveries"])

    async def test_cross_group_reference_and_conflicting_reply_cannot_acknowledge_the_original(self):
        other = await self.call("join", session=self.other["id"])
        member = await self.call("join")
        board = next(row["id"] for row in (await self.host.boards.list("p", session_id=self.other["id"]))["items"]
                     if row["scope"] == "session")
        message = await self.host.messages.send(MessageSpec(board_id=board, content="Review",
            external_mentions=[other["id"]], notify_only=True, idempotency_key="source"))
        invalid = await self.send("wrong-chat", consumer="a", reply_to=message["id"])
        self.assertTrue(any(issue["field"] == "reply_to" for issue in invalid["issues"]))
        with self.assertRaises(RuntimeFault):
            await self.call("mark_read", position=message["position"])
        self.assertEqual([item["id"] for item in (await self.call("inbox", session=self.other["id"]))["items"]],
                         [message["id"]])
        unread = await self.send("same-chat", [member["id"]], notify_only=True)
        with self.assertRaises(RuntimeFault) as conflict:
            await self.send("wrong-chat", consumer="a", reply_to=unread["id"])
        self.assertEqual(conflict.exception.code, "IDEMPOTENCY_CONFLICT")
        self.assertEqual([item["id"] for item in (await self.call("inbox"))["items"]], [unread["id"]])

    async def test_application_and_workflow_sessions_cannot_join(self):
        for source in ("application", "workflow"):
            await self.host.store.call(lambda db: db.execute("UPDATE sessions SET source=? WHERE id=?", (source, self.other["id"])), transaction=True)
            with self.assertRaises(RuntimeFault):
                await self.call("join", session=self.other["id"])

    async def test_user_reads_group_text_without_a_recipient(self):
        await self.call("join")
        notice = await self.send("for-reader", consumer="a")
        self.assertEqual(notice["deliveries"], [])
        page = await self.host.messages.list(session_id=self.session["id"], project_id="p")
        self.assertEqual(page["items"][0]["content"], notice["content"])
        self.assertNotIn("user", await self.call("list"))
        read = await self.host.registry.call("messages.mark_read", {"board_id": None, "session_id": self.session["id"], "project_id": "p", "consumer_id": "browser", "position": notice["position"]}, consumer_id="browser", user_initiated=True)
        self.assertEqual(read["position"], notice["position"])

    async def test_browser_read_does_not_acknowledge_external_delivery(self):
        member = await self.call("join")
        notice = await self.send("for-external", (member["id"],))
        await self.host.registry.call("messages.mark_read", {"board_id": None, "session_id": self.session["id"], "project_id": "p", "consumer_id": "browser", "position": notice["position"]}, consumer_id="browser", user_initiated=True)
        saved = await self.host.messages.get(notice["id"], project_id="p")
        self.assertIsNone(saved["deliveries"][0]["read_at"])
        self.assertEqual(len((await self.call("inbox"))["items"]), 1)


class ExternalMemberMigrationTests(unittest.TestCase):
    def test_offline_conversion_keeps_source_and_creates_no_inferred_members(self):
        from oea.storage.persistence import encode
        with tempfile.TemporaryDirectory(prefix="oea-members-upgrade-") as temporary:
            root = Path(temporary)
            source, target = root / "old", root / "new"
            source.mkdir()
            text = Path(__file__).parents[1].joinpath("src/oea/storage/schema-v6.sql").read_text(encoding="utf-8")
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                db.executescript(text)
                db.executemany("INSERT INTO metadata VALUES(?,?)", [("protocol_version", "6.0"), ("schema_revision", "11"), ("schema_sha256", hashlib.sha256(text.encode()).hexdigest())])
                db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Example',1)")
                db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('s','p','Example',1)")
                db.execute("INSERT INTO boards(id,project_id,session_id,name,scope,created_at) VALUES('b','p','s','Chat','session',1)")
                db.execute("INSERT INTO messages(id,project_id,session_id,board_id,source_json,body,idempotency_key,input_hash,created_at) VALUES('m','p','s','b',?,'Original','key','hash',1)", (encode({"kind":"leader","consumer_id":"a","name":"Codex"}),))
            digest = hashlib.sha256((source / "oea.sqlite").read_bytes()).hexdigest()
            report = upgrade_state(source, target=target, apply=True)
            self.assertEqual(report["format_version"], "9.0")
            self.assertEqual(hashlib.sha256((source / "oea.sqlite").read_bytes()).hexdigest(), digest)
            with closing(sqlite3.connect(target / "oea.sqlite")) as db:
                self.assertEqual(dict(db.execute("SELECT key,value FROM metadata"))["schema_revision"], "18")
                self.assertEqual(db.execute("SELECT json_extract(source_json,'$.kind'),body FROM messages").fetchone(), ("external", "Original"))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM external_members WHERE is_alias=0").fetchone()[0], 1)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertFalse(upgrade_state(target)["changed"])
