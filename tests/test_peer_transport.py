"""Desktop pairing and catalog reconciliation on disposable, direct-only hosts."""

import asyncio
import hashlib
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from oea.contracts.errors import RuntimeFault
from oea.peer.client import Connection, retry_delay
from oea.peer.store import PeerKeys
from oea.runtime.host import Host


async def call(host, name, /, **params):
    return await host.registry.call(name, params, user_initiated=True)


async def eventually(fetch, predicate, timeout=8):
    async with asyncio.timeout(timeout):
        while True:
            result = await fetch()
            if predicate(result):
                return result
            await asyncio.sleep(0.025)


class PeerCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="oea-peers-")))
        self.a = await self.open_host("a")
        self.b = await self.open_host("b")

    async def open_host(self, name, **options):
        return await self.enterAsyncContext(Host(self.root / name, **options))

    async def online(self, host, peer_id, value=True):
        return await eventually(lambda: call(host, "peers.list"),
                                lambda data: any(item["peer_id"] == peer_id and item["online"] is value
                                                 for item in data["items"]))

    async def begin_pair(self, caller, host):
        invite = await call(host, "peers.invite", kind="desktop", relay_mode="disabled")
        result = await call(caller, "peers.connect", invitation=invite["invitation"])
        self.assertEqual(result["status"], "connecting")
        listing = await eventually(lambda: call(host, "peers.list"), lambda data: data["pending"])
        pending, = listing["pending"]
        self.assertEqual(pending["kind"], "desktop")
        self.assertNotIn(pending["peer_id"], {item["peer_id"] for item in listing["items"]})
        return pending

    async def pair(self, caller, host):
        pending = await self.begin_pair(caller, host)
        await call(host, "peers.confirm", request_id=pending["request_id"], approve=True)
        listing = await eventually(lambda: call(caller, "peers.list"),
                                   lambda data: any(item["online"] for item in data["items"]))
        remote, = listing["items"]
        await self.online(host, pending["peer_id"])
        return pending["peer_id"], remote["peer_id"]

    async def catalog(self, host, *projects):
        return await eventually(lambda: call(host, "peers.catalog"),
                                lambda data: {item["project_id"] for item in data["items"]} == set(projects))

    async def share(self, host, project, *, scope="all_peers", peers=(), visibility="shared", approval=True,
                    agent_access=None):
        current = await call(host, "peers.sharing", project_id=project)
        return await call(host, "peers.set_sharing", project_id=project, visibility=visibility,
                          share_scope=scope, peer_ids=list(peers), approval_required=approval,
                          expected_revision=current["revision"],
                          **({} if agent_access is None else {"agent_access": agent_access}))

    async def enable_agent(self, host, project, agent, *, chat=True, mentions=False, **sharing):
        access = dict(agent_id=agent, allow_chat=chat, allow_mentions=mentions)
        return await self.share(host, project, agent_access=[access], **sharing)


class DesktopTransportTests(PeerCase):
    async def test_simultaneous_dials_keep_one_matching_preferred_connection(self):
        aid, bid = await self.pair(self.a, self.b)
        with patch.object(self.a.peers.network, "retry"), patch.object(self.b.peers.network, "retry"):
            self.b.peers.connections[aid].raw.close(0, b"")
            await self.online(self.a, bid, False)
            await self.online(self.b, aid, False)

        # Hold both ends of both authenticated dials until all four are ready.
        barrier = asyncio.Barrier(4)
        original = Connection.run

        async def simultaneous(connection):
            async with asyncio.timeout(5):
                await barrier.wait()
            await original(connection)

        with patch.object(Connection, "run", simultaneous):
            await asyncio.gather(call(self.a, "peers.update", peer_id=bid, action="connect"),
                                 call(self.b, "peers.update", peer_id=aid, action="connect"))
            async with asyncio.timeout(8):
                while not all(peer_id in host.peers.connections and host.peers.connections[peer_id].preferred
                              for host, peer_id in ((self.a, bid), (self.b, aid))):
                    await asyncio.sleep(0.025)
        for host, peer_id in ((self.a, bid), (self.b, aid)):
            self.assertEqual(list(host.peers.connections), [peer_id])
            await call(host, "peers.request", peer_id=peer_id, operation="projects.list", params={})

    async def test_provider_selection_overrides_the_default_and_is_independent_of_projects(self):
        c = await self.open_host("c")
        await self.b.projects.create("Shared", project_id="p", visibility="shared")
        aid, _ = await self.pair(self.a, self.b)
        await self.pair(c, self.b)

        async def verify(host, *expected):
            result = await self.catalog(host, "p")
            self.assertEqual({row["provider_id"] for row in result["providers"]}, set(expected))

        await verify(self.a)
        await verify(c)
        supported = {item["id"] for item in (await call(self.b, "peers.list"))["supported_providers"]}
        self.assertTrue({"codex", "claude-code", "antigravity"}.issubset(supported))
        await call(self.b, "peers.set_provider_sharing", provider_id="*", visibility="shared",
                   share_scope="selected_peers", peer_ids=[aid])
        await verify(self.a, *supported)
        await verify(c)
        await call(self.b, "peers.set_provider_sharing", provider_id="codex", visibility="shared",
                   share_scope="exclude_peers", peer_ids=[aid])
        await verify(self.a, *(supported - {"codex"}))
        await verify(c, "codex")
        await call(self.b, "peers.set_provider_sharing", provider_id="codex", visibility="private",
                   share_scope="all_peers", peer_ids=[])
        await verify(c)
        await verify(self.a, *(supported - {"codex"}))

    async def test_vault_holds_outbound_credentials_and_sqlite_only_inbound_digests(self):
        aid, bid = await self.pair(self.a, self.b)
        for host, sender, caller_id, remote_id in ((self.a, self.b, aid, bid), (self.b, self.a, bid, aid)):
            keys = PeerKeys(host.root).values
            token = PeerKeys(sender.root).values[caller_id]
            row = await host.store.call(lambda db: db.execute(
                "SELECT inbound_token_digest FROM peers WHERE peer_id=?", (remote_id,)).fetchone())
            self.assertTrue(row["inbound_token_digest"] == hashlib.sha256(token.encode()).digest())
            private = (keys["endpoint"].encode(), bytes.fromhex(keys["endpoint"]), keys[remote_id].encode(),
                       token.encode())
            # SQLite keeps data pages in the database and WAL. The shared-memory
            # index contains active byte-range locks that Windows prevents us reading.
            for name in ("oea.sqlite", "oea.sqlite-wal", "peer-keys.enc"):
                content = (host.root / name).read_bytes()
                self.assertFalse(any(value in content for value in private), name)

    async def test_rejection_never_pairs_and_invalidates_the_confirmation(self):
        pending = await self.begin_pair(self.a, self.b)
        self.assertEqual((await call(self.a, "peers.list"))["items"], [])
        await call(self.b, "peers.confirm", request_id=pending["request_id"], approve=False)
        with self.assertRaises(RuntimeFault) as expired:
            await call(self.b, "peers.confirm", request_id=pending["request_id"], approve=True)
        self.assertEqual(expired.exception.code, "NOT_FOUND")
        for host in (self.a, self.b):
            status = await call(host, "peers.list")
            self.assertEqual(status["items"], [])
            self.assertEqual(status["pending"], [])

    async def test_cancel_retires_the_request_before_returning(self):
        pending = await self.begin_pair(self.a, self.b)
        await call(self.b, "peers.cancel")
        with self.assertRaises(RuntimeFault) as expired:
            await call(self.b, "peers.confirm", request_id=pending["request_id"], approve=True)
        self.assertEqual(expired.exception.code, "NOT_FOUND")
        self.assertFalse((await call(self.b, "peers.list"))["pending"])

    async def test_three_hosts_project_rules_and_no_transitive_access(self):
        c = await self.open_host("c")
        await self.a.projects.create("A", project_id="a", visibility="shared")
        await self.b.projects.create("B", project_id="b", visibility="shared")
        await self.b.projects.create("Hidden", project_id="hidden")
        await c.projects.create("C", project_id="c", visibility="shared")
        aid, bid = await self.pair(self.a, self.b)
        cid, same_bid = await self.pair(c, self.b)
        self.assertEqual(same_bid, bid)
        await self.catalog(self.b, "a", "c")
        await self.catalog(self.a, "b")
        await self.catalog(c, "b")
        remote = await call(self.a, "peers.request", peer_id=bid, operation="projects.list", params={})
        self.assertEqual([row["id"] for row in remote["items"]], ["b"])
        await self.share(self.b, "b", scope="selected_peers", peers=[aid])
        await self.catalog(c)
        await self.catalog(self.a, "b")
        await self.share(self.b, "b", scope="exclude_peers", peers=[aid])
        await self.catalog(self.a)
        await self.catalog(c, "b")
        codes = set()
        for project in ("b", "hidden", "unknown"):
            with self.assertRaises(RuntimeFault) as denied:
                await call(self.a, "peers.request", peer_id=bid, operation="agents.list",
                           params={"project_id": project})
            codes.add(denied.exception.code)
        self.assertEqual(codes, {"NOT_FOUND"})
        await self.share(self.b, "b", visibility="private")
        await self.catalog(c)
        for peer_id in (aid, cid):
            await self.online(self.b, peer_id)

    async def test_pause_offline_revocation_and_reconnect_reconcile(self):
        await self.b.projects.create("Visible", project_id="p", visibility="shared")
        session = await self.b.sessions.create("p")
        aid, bid = await self.pair(self.a, self.b)
        await self.catalog(self.a, "p")
        request = dict(peer_id=bid, operation="sessions.list", params={"project_id": "p"})
        cached = await call(self.a, "peers.request", **request)
        self.assertEqual([item["id"] for item in cached["items"]], [session["id"]])
        await call(self.a, "peers.update", peer_id=bid, action="pause")
        await self.online(self.b, aid, False)
        snapshot = (await self.catalog(self.a, "p"))["items"][0]
        self.assertFalse(snapshot["online"])
        self.assertEqual(await call(self.a, "peers.request", **request), dict(cached, offline=True))
        with self.assertRaises(RuntimeFault):
            await call(self.a, "inbox.send", peer_id=bid, content="Offline", idempotency_key=secrets.token_hex(16))
        await self.share(self.b, "p", visibility="private")
        await self.catalog(self.a, "p")
        await call(self.a, "peers.update", peer_id=bid, action="connect")
        await self.online(self.a, bid)
        await self.catalog(self.a)
        await call(self.a, "peers.update", peer_id=bid, action="pause")
        with self.assertRaises(RuntimeFault) as gone:
            await call(self.a, "peers.request", **request)
        self.assertEqual(gone.exception.code, "PEER_OFFLINE")
        self.assertEqual((await call(self.b, "inbox.list"))["items"], [])

    async def test_lost_response_and_restart_do_not_resend_a_persisted_write(self):
        aid, bid = await self.pair(self.a, self.b)
        intent = dict(peer_id=bid, content="One message", idempotency_key=secrets.token_hex(16))
        original = Connection.call

        async def lose_ack(connection, operation, params, key=None):
            result = await original(connection, operation, params, key)
            if operation == "inbox.send":
                raise RuntimeFault("UNCERTAIN", "Reply lost")
            return result

        with patch.object(Connection, "call", lose_ack), self.assertRaises(RuntimeFault) as unknown:
            await call(self.a, "inbox.send", **intent)
        self.assertEqual(unknown.exception.code, "UNCERTAIN")
        item, = (await call(self.b, "inbox.list"))["items"]
        with patch.object(self.b.peers.server, "mutation", wraps=self.b.peers.server.mutation) as writes:
            await self.a.aclose()
            await self.online(self.b, aid, False)
            self.a = await self.open_host("a")
            await self.online(self.a, bid)
            await call(self.a, "peers.request", peer_id=bid, operation="projects.list", params={})
            writes.assert_not_awaited()
        receipt = await call(self.a, "inbox.send", **intent)
        self.assertEqual(receipt["request_id"], item["id"])
        self.assertEqual((await call(self.b, "inbox.list"))["items"], [item])

    async def test_global_pause_disconnects_all_devices_and_unblocking_does_not_repair(self):
        c = await self.open_host("c")
        aid, bid = await self.pair(self.a, self.b)
        cid, _ = await self.pair(c, self.b)
        await call(self.b, "peers.pause_all", paused=True)
        await self.online(self.a, bid, False)
        await self.online(c, bid, False)
        status = await call(self.b, "peers.list")
        self.assertTrue(status["paused"])
        self.assertEqual({p["peer_id"] for p in status["items"]}, {aid, cid})
        await call(self.b, "peers.pause_all", paused=False)
        await self.online(self.b, aid)
        await self.online(self.b, cid)
        await call(self.b, "peers.update", peer_id=aid, action="block")
        await self.online(self.a, bid, False)
        await call(self.b, "peers.update", peer_id=aid, action="unblock")
        devices = {row["peer_id"]: row for row in (await call(self.b, "peers.list"))["items"]}
        self.assertEqual(devices[aid]["state"], "revoked")
        self.assertFalse(devices[aid]["online"])
        self.assertTrue(devices[cid]["online"])
        with self.assertRaises(RuntimeFault):
            await call(self.b, "peers.update", peer_id=aid, action="connect")

    async def test_resume_preserves_direct_address_and_can_retry_after_a_busy_port(self):
        import gc
        from oea.web.mobile_iroh import bind
        aid, bid = await self.pair(self.a, self.b)
        # A rejected database-backed request must release its QUIC stream
        # before the next cyclic garbage collection.
        if gc.isenabled():
            self.addCleanup(gc.enable)
            gc.disable()
        with self.assertRaises(RuntimeFault) as denied:
            await self.a.peers.request(bid, "usage.read", {"days": 7, "offset": 0})
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        await call(self.b, "peers.pause_all", paused=True)
        await self.online(self.a, bid, False)
        with patch("oea.peer.transport.bind", side_effect=RuntimeFault("BIND_FAILED", "Port in use")) as blocked:
            with self.assertRaises(RuntimeFault) as failed:
                await call(self.b, "peers.pause_all", paused=False)
        self.assertEqual(failed.exception.code, "BIND_FAILED")
        self.assertTrue((await call(self.b, "peers.list"))["paused"])
        address = blocked.await_args.args[2]
        self.assertTrue(address)
        attempts = []

        async def releasing(config, key, target):
            attempts.append(target)
            if len(attempts) == 1:
                raise RuntimeFault("BIND_FAILED", "Port in use")
            return await bind(config, key, target)

        with patch("oea.peer.transport.bind", releasing):
            await call(self.b, "peers.pause_all", paused=False)
        self.assertEqual(set(attempts), {address})
        await self.online(self.b, aid)
        await self.online(self.a, bid)

    async def test_reconnect_stops_after_six_failures_and_manual_connect_wakes_it(self):
        aid, bid = await self.pair(self.a, self.b)
        for attempt, maximum in enumerate([1, 2, 4, 8, 16, 30]):
            delay = retry_delay(attempt)
            self.assertLessEqual(maximum / 2, delay)
            self.assertLessEqual(delay, maximum)
        network = self.a.peers.network
        failed = AsyncMock(side_effect=ConnectionError("Unreachable"))
        with patch.object(self.b.peers.network, "retry"), patch.object(network, "dial", failed), \
                patch("oea.peer.transport.retry_delay", return_value=0):
            self.b.peers.connections[aid].raw.close(0, b"")
            await self.online(self.a, bid, False)
            async with asyncio.timeout(5):
                while not failed.await_count or bid in network.redial:
                    await asyncio.sleep(0.01)
            self.assertEqual(failed.await_count, 6)
        await call(self.a, "peers.update", peer_id=bid, action="connect")
        await self.online(self.b, aid)
        await self.online(self.a, bid)
