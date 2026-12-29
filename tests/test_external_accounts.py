"""Persistent account reuse, exclusive login and historical membership contracts."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from oea import MessageSpec
from oea.contracts.errors import RuntimeFault
from oea.migration.upgrade import upgrade_state
from oea.runtime.host import Host


class ExternalAccountTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="oea-accounts-")
        self.root = Path(self.temp.name)
        self.host = await Host(self.root / "state").__aenter__()
        await self.host.projects.create("Example", project_id="p")
        self.session = await self.host.sessions.create("p")
        self.board = next(row["id"] for row in (await self.host.boards.list("p", session_id=self.session["id"]))["items"] if row["scope"] == "session")

    async def asyncTearDown(self):
        await self.host.aclose()
        self.temp.cleanup()

    async def call(self, operation, consumer="a", connection=None, **params):
        return await self.host.registry.call(operation, params, consumer_id=consumer, connection_id=connection or "connection-" + consumer, agent_name="Codex")

    async def join(self, consumer="a", connection=None):
        return await self.call("members.join", consumer, connection, project_id="p", session_id=self.session["id"])

    async def test_sequential_conversations_reuse_one_number_and_one_membership(self):
        first = await self.join()
        online = (await self.host.members.list(self.session["id"], "p"))["items"][0]
        self.assertTrue(online["logged_in"])
        self.assertEqual(online["status"], "online")
        self.assertNotIn("connection_id", online)
        await self.call("external_agents.logout")
        for index in range(6):
            consumer = "next-" + str(index)
            member = await self.join(consumer)
            self.assertEqual((member["id"], member["registration_no"]), (first["id"], first["registration_no"]))
            await self.call("external_agents.logout", consumer)
        accounts = await self.call("external_agents.list")
        members = await self.host.members.list(self.session["id"], "p")
        self.assertEqual(len(accounts["items"]), 1)
        self.assertEqual(len(members["items"]), 1)
        self.assertFalse(members["items"][0]["logged_in"])
        self.assertEqual(members["items"][0]["status"], "offline")
        self.assertTrue(members["items"][0]["can_notify"])

    async def test_occupied_numbers_are_not_stolen_and_registration_is_idempotent(self):
        parent, child = await self.join(), await self.join("child")
        self.assertNotEqual(parent["registration_no"], child["registration_no"])
        with self.assertRaises(RuntimeFault) as error:
            await self.call("external_agents.login", "child", registration_no=parent["registration_no"])
        self.assertEqual(error.exception.code, "ACCOUNT_IN_USE")
        registered = await self.call("external_agents.register", "third", idempotency_key="third-account")
        replay = await self.call("external_agents.register", "third", idempotency_key="third-account")
        self.assertEqual(registered["registration_no"], replay["registration_no"])
        self.assertTrue(replay["reused"])
        await self.call("external_agents.logout", "third")
        replay = await self.call("external_agents.register", "third", idempotency_key="third-account")
        self.assertFalse(replay["occupied"])
        self.assertEqual(len((await self.call("external_agents.list"))["items"]), 3)

    async def test_old_connection_cannot_send_or_release_a_replacement_login(self):
        member = await self.join()
        await self.call("external_agents.login", connection="replacement", registration_no=member["registration_no"])
        await self.call("external_agents.disconnect")
        accounts = await self.call("external_agents.list", connection="replacement")
        self.assertTrue(accounts["items"][0]["is_current"])
        with self.assertRaises(RuntimeFault):
            await self.call("messages.send", spec=MessageSpec(board_id=self.board, content="Stale connection", idempotency_key="stale").model_dump(mode="json"))

    async def test_logout_and_restart_preserve_group_history_and_explicit_exit(self):
        member = await self.join()
        await self.call("members.leave", project_id="p", session_id=self.session["id"])
        await self.call("external_agents.logout")
        await self.host.aclose()
        self.host = await Host(self.root / "state").__aenter__()
        accounts = await self.call("external_agents.list", "next")
        self.assertEqual(accounts["items"][0]["registration_no"], member["registration_no"])
        self.assertFalse(accounts["items"][0]["occupied"])
        members = await self.host.members.list(self.session["id"], "p")
        self.assertEqual(members["items"], [])
        await self.call("external_agents.login", "next", registration_no=member["registration_no"])
        self.assertEqual((await self.join("next"))["id"], member["id"])

    async def test_message_replay_is_bound_to_account_not_conversation(self):
        first, second = await self.join(), await self.join("b")
        spec = MessageSpec(board_id=self.board, content="Shared identity", external_mentions=(second["id"],), idempotency_key="intent").model_dump(mode="json")
        sent = await self.call("messages.send", spec=spec)
        self.assertEqual(sent["source"]["registration_no"], first["registration_no"])
        with self.assertRaises(RuntimeFault):
            await self.call("messages.send", "b", spec=spec)
        await self.call("external_agents.logout")
        await self.call("external_agents.login", "next", registration_no=first["registration_no"])
        replay = await self.call("messages.send", "next", spec=spec)
        self.assertTrue(replay["reused"])
        self.assertEqual(replay["id"], sent["id"])


class AccountMigrationTests(unittest.TestCase):
    def test_history_is_grouped_by_registered_product_and_exit_is_retained(self):
        with tempfile.TemporaryDirectory(prefix="oea-account-upgrade-") as temporary:
            root = Path(temporary)
            source, target = root / "old", root / "new"
            source.mkdir()
            text = Path(__file__).parents[1].joinpath("src/oea/storage/schema-v7.sql").read_text(encoding="utf-8")
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                db.executescript(text)
                db.executemany("INSERT INTO metadata VALUES(?,?)", [("protocol_version", "7.0"), ("schema_revision", "12"), ("schema_sha256", hashlib.sha256(text.encode()).hexdigest())])
                db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Example',1)")
                for session in ("s", "left"):
                    db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES(?,'p','Example',1)", (session,))
                    db.execute("INSERT INTO boards(id,project_id,session_id,name,scope,created_at) VALUES(?,'p',?,'Chat','session',1)", (session, session))
                for identity, session, consumer, name, left in (("m1", "s", "a", "codex-mcp-client", None), ("m2", "s", "b", "Codex", None), ("m3", "left", "c", "Codex", 10)):
                    db.execute("INSERT INTO external_members(id,project_id,session_id,consumer_id,name,joined_at,left_at) VALUES(?,'p',?,?,?,?,?)", (identity, session, consumer, name, 1, left))
                for identity, session, consumer, name in (("one", "s", "a", "codex-mcp-client"), ("two", "s", "b", "Codex"), ("three", "s", "anti", "antigravity-client"), ("four", "left", "c", "Codex")):
                    db.execute("INSERT INTO messages(id,project_id,session_id,board_id,source_json,body,idempotency_key,input_hash,created_at) VALUES(?,'p',?,?,?,'Original',?,'hash',2)", (identity, session, session, json.dumps({"kind":"external","consumer_id":consumer,"name":name}), identity))
                db.execute("INSERT INTO participant_deliveries(message_id,member_id,kind,name,delivered_at) VALUES('one','m1','external','Codex',3),('one','m2','external','Codex',3)")
            report = upgrade_state(source, target=target, apply=True)
            self.assertEqual((report["format_version"], report["schema_revision"]), ("9.0", "20"))
            with closing(sqlite3.connect(target / "oea.sqlite")) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM external_accounts").fetchone()[0], 2)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM external_members WHERE session_id='s' AND is_alias=0").fetchone()[0], 2)
                self.assertEqual(db.execute("SELECT left_at FROM external_members WHERE session_id='left' AND is_alias=0").fetchone()[0], 10)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM participant_deliveries").fetchone()[0], 2)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM messages WHERE body='Original'").fetchone()[0], 4)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertFalse(upgrade_state(target)["changed"])
