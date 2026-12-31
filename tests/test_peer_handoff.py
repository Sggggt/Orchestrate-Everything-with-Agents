"""A runs the program, B owns its project and C is an independent collaborator."""

import asyncio
import secrets
from unittest.mock import patch

from oea.contracts.errors import RuntimeFault
from projection_support import install_conversation_peer
from test_peer_transport import PeerCase, call, eventually


def key():
    return secrets.token_hex(16)


class ProjectionHandoffTests(PeerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        install_conversation_peer(self, self.a)
        self.folder = self.root / "project"
        self.folder.mkdir()
        await self.b.projects.create("Example", project_id="p", folder=self.folder, visibility="private")
        self.scope = {"project_id": "p", "session_id": (await self.b.sessions.create("p"))["id"]}
        self.aid, self.bid = await self.pair(self.a, self.b)
        await self.share_program(self.bid)
        link = await call(self.b, "peers.project_provider", **self.scope, peer_id=self.aid,
                          provider_id="codex", idempotency_key=key())
        self.link = link["id"]
        self.worker, = self.a.peers.projections.workers.values()

    async def share_program(self, *peers):
        await call(self.a, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                   share_scope="selected_peers", peer_ids=list(peers))

    async def list_links(self, caller):
        listing = await caller.peers.request(self.bid, "provider.conversations", self.scope)
        self.assertEqual(listing["items"], [])
        return listing["handoffs"]

    async def request(self, caller, action="history", revision=None, *, intent=None, **args):
        params = dict(self.scope, link_id=self.link)
        if revision is not None:
            params["revision"] = revision
        params.update(args)
        return await caller.peers.request(self.bid, "handoff." + action, params,
                                          None if action in {"history", "review"} else intent or key())

    async def local(self, action, **params):
        return await call(self.b, "peers.provider_action", link_id=self.link, action=action,
                          params=params, idempotency_key=key())

    async def take(self, caller):
        page = await self.request(caller)
        self.assertEqual(page["control"], "available")
        result = await self.request(caller, "take", page["revision"])
        self.assertEqual(result["control"], "self")
        return result["revision"]

    async def test_original_thread_history_answers_and_single_writer(self):
        thread = self.worker.thread_id
        await self.local("send", text="private")
        before = await eventually(lambda: self.local("history"), lambda p: p["state"] == "idle" and p["items"])
        with self.assertRaises(RuntimeFault):
            await self.list_links(self.a)
        with self.assertRaises(RuntimeFault):
            await self.request(self.a)
        await self.share(self.b, "p")
        link, = await self.list_links(self.a)
        self.assertEqual(link["id"], self.link)
        page = await self.request(self.a)
        self.assertEqual(page["items"], before["items"])
        for secret in ("workspace", "projection", "dir_token", self.worker.worker, thread):
            self.assertNotIn(secret, str(page))
        revision = await self.take(self.a)
        self.assertTrue((await self.local("history"))["projection"]["handoff"])
        with self.assertRaises(RuntimeFault):
            await self.local("send", text="private")
        with self.assertRaises(RuntimeFault):
            await self.request(self.a, "send", revision, text="test", image_ids=["foreign"])
        for op in ("delete", "update_workspace", "configure", "join", "logout", "approve"):
            with self.assertRaises(RuntimeFault):
                await self.request(self.a, op, revision)
        intent = key()
        async def send():
            return await self.request(self.a, "send", revision, text="business question", intent=intent)
        self.assertEqual(await send(), await send())
        pending = await eventually(lambda: self.request(self.a), lambda p: p["pending"])
        await self.request(self.a, "answer", revision, request_id=pending["pending"][0]["id"],
                           answers={"q": ["two"], "b": ["value"]})
        await eventually(lambda: self.request(self.a), lambda p: p["state"] == "idle")
        await self.request(self.a, "send", revision, text="start")
        approval = await eventually(lambda: self.request(self.a), lambda p: p["waiting_for_owner"])
        self.assertFalse(approval["pending"])
        stop = key()
        result = await self.request(self.a, "stop", revision, intent=stop)
        await eventually(lambda: self.local("history"), lambda p: p["state"] == "interrupted")
        await self.request(self.a, "send", revision, text="start")
        await eventually(lambda: self.request(self.a), lambda p: p["waiting_for_owner"])
        self.assertEqual(await self.request(self.a, "stop", revision, intent=stop), result)
        self.assertTrue(await self.b.store.call(lambda db: db.execute(
            "SELECT 1 FROM provider_work_turns WHERE state='active'").fetchone()))
        await self.request(self.a, "stop", revision)
        release = key()
        saved = await self.request(self.a, "release", revision, intent=release)
        self.assertEqual(saved, await self.request(self.a, "release", revision, intent=release))
        self.assertIsNone((await self.local("history"))["projection"]["handoff"])
        later = await self.take(self.a)
        self.assertNotEqual(later, revision)
        with self.assertRaises(RuntimeFault):
            await self.request(self.a, "stop", revision)
        self.assertEqual(self.worker.thread_id, thread)
        self.assertEqual(len(self.a.peers.projections.workers), 1)

    async def test_review_requires_the_current_binding_and_uninterrupted_control(self):
        await self.share(self.b, "p")
        revision = await self.take(self.a)
        started, resume = asyncio.Event(), asyncio.Event()
        async def review(project, **options):
            started.set()
            await resume.wait()
            return {"state": "ready", "patch": "unavailable"}
        with patch.object(self.b.projects, "git_review", new=review):
            async with asyncio.timeout(6):
                reading = asyncio.create_task(self.request(self.a, "review", revision))
                await started.wait()
                await call(self.b, "peers.reclaim_provider", link_id=self.link)
                resume.set()
                with self.assertRaises(RuntimeFault):
                    await reading
        revision = await self.take(self.a)
        changed = self.root / "new"
        changed.mkdir()
        project = await self.b.projects.get("p")
        await self.b.projects.update("p", "Example", folder=changed, expected_revision=project["revision"])
        with patch.object(self.b.projects, "git_review") as other:
            with self.assertRaises(RuntimeFault):
                await self.request(self.a, "review", revision)
            other.assert_not_called()

    async def test_independent_program_and_project_permissions_with_immediate_revocation(self):
        c = await self.open_host("c")
        cid, _ = await self.pair(c, self.b)
        await self.share(self.b, "p")
        self.assertFalse(await self.list_links(c))
        with self.assertRaises(RuntimeFault):
            await self.request(c)
        pending = await self.begin_pair(c, self.a)
        await call(self.a, "peers.confirm", request_id=pending["request_id"], approve=True)
        await self.online(self.a, cid)
        self.assertFalse(await self.list_links(c))
        await self.share_program(self.bid, cid)
        self.assertEqual((await self.list_links(c))[0]["id"], self.link)
        with self.assertRaises(RuntimeFault):
            await self.request(c, session_id=(await self.b.sessions.create("p"))["id"])
        revision = (await self.request(c))["revision"]
        results = await asyncio.gather(*(self.request(caller, "take", revision) for caller in (c, self.a)),
                                       return_exceptions=True)
        self.assertEqual(sum(isinstance(item, RuntimeFault) for item in results), 1)
        await call(self.b, "peers.reclaim_provider", link_id=self.link)
        revision = await self.take(c)
        with self.assertRaises(RuntimeFault):
            await self.request(self.a, "stop", revision)
        with patch.object(self.b.projects, "git_review", return_value={"state": "clean"}) as review:
            self.assertEqual(await self.request(c, "review", revision), {"state": "clean"})
            review.assert_awaited_once_with("p", section=None, path=None)
        await self.request(c, "send", revision, text="private")
        await eventually(lambda: self.local("history"), lambda p: p["state"] == "idle" and p["items"])
        await self.share_program(self.bid)
        self.assertFalse(await self.list_links(c))
        with self.assertRaises(RuntimeFault):
            await self.request(c, "send", revision, text="private")
        self.assertIsNone((await self.local("history"))["projection"]["handoff"])
        await self.share_program(self.bid, cid)
        revision = await self.take(c)
        await self.share(self.b, "p", scope="selected_peers", peers=[self.aid])
        self.assertIsNone((await self.local("history"))["projection"]["handoff"])
        for op in ("history", "send", "review"):
            with self.assertRaises(RuntimeFault):
                await self.request(c, op, revision if op != "history" else None)
        self.assertEqual((await self.request(self.a))["control"], "available")

    async def test_disconnect_releases_control_and_retry_does_not_replay(self):
        await self.share(self.b, "p")
        previous = await self.take(self.a)
        intent = key()
        await self.request(self.a, "send", previous, text="private", intent=intent)
        await eventually(lambda: self.local("history"), lambda p: p["state"] == "idle" and p["items"])
        await call(self.a, "peers.update", peer_id=self.bid, action="pause")
        await self.online(self.b, self.aid, False)
        self.assertIsNone(self.b.peers.handoffs.controller(self.link))
        await call(self.a, "peers.update", peer_id=self.bid, action="connect")
        await self.online(self.a, self.bid)
        await self.online(self.b, self.aid)
        await eventually(lambda: self.list_links(self.a), bool)
        current = await self.take(self.a)
        self.assertNotEqual(current, previous)
        with self.assertRaises(RuntimeFault):
            await self.request(self.a, "send", previous, text="private")
        self.assertEqual((await self.request(self.a, "send", current, text="private", intent=intent))["status"], "delivered")
        rows = await self.b.store.call(lambda db: list(db.execute("SELECT turn_id FROM provider_work_turns")))
        self.assertEqual(len(rows), 1)
