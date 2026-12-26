"""Shared opt-in QUIC endpoint and endpoint-bound desktop authentication."""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import socket
import traceback

import iroh

from oea.contracts.errors import RuntimeFault, require
from oea.peer.auth import ClientAuth
from oea.peer.client import Connection, send, receive, retry_delay
from oea.peer.store import PeerKeys, device, remember, save_setting
from oea.storage.persistence import rows
from oea.web.mobile_auth import ServerAuth
from oea.web.mobile_iroh import ALPN, Listen, PathUpdates, _IrohStream, bind, direct_addresses, _relay_origin

PEER = b"oea/peer/1"
LOGGER = logging.getLogger(__name__)
_ENDPOINTS = set()


def parse_invite(value):
    try:
        prefix, payload, pin = value.split("|")
        if len(value) > 2048 or prefix != "OEA5" or not re.fullmatch("[0-9]{6}", pin):
            raise ValueError
        data = json.loads(base64.b64decode(payload + "=" * (-len(payload) % 4), altchars=b"-_", validate=True))
        ticket = data.pop("ticket")
        spec = Listen(**data)
        addr = iroh.EndpointTicket.from_string(ticket).endpoint_addr()
        relay = addr.relay_url()
        if spec.relay_mode == "disabled" and (relay or not addr.direct_addresses()) or spec.relay_mode == "custom" and (
                not relay or _relay_origin(relay) not in {_relay_origin(url) for url in spec.relay_urls}):
            raise ValueError
        return spec, ticket, addr, pin
    except (KeyError, TypeError, AttributeError, ValueError, iroh.IrohError):
        raise RuntimeFault("INVALID_REQUEST", "Invalid invitation") from None


class Network(iroh.AddrChangeCallback):
    def __init__(self, service):
        self.service, self.store = service, service.host.store
        self.keys = self.endpoint = self.spec = None
        self.lock = asyncio.Lock()
        self.tasks, self.redial, self.attempts = set(), {}, {}
        self.closing = False
        self.watcher = None
        self.name = socket.gethostname()[:80] or "OEA"

    @staticmethod
    def route(address):
        return address.relay_url(), frozenset(address.direct_addresses())

    async def on_change(self, addr):
        if self.closing or self.service.paused:
            return
        route = self.route(addr)
        if route == self.last_route:
            return
        self.last_route = route
        active = await self.store.call(lambda db: rows(db,
            "SELECT peer_id FROM peers WHERE kind='desktop' AND state='active'"))
        for row in active:
            self.retry(row["peer_id"], immediate=True)

    def task(self, coro):
        work = asyncio.create_task(coro)
        self.tasks.add(work)
        work.add_done_callback(self._done)
        return work

    def _done(self, work):
        self.tasks.discard(work)
        if not work.cancelled() and (error := work.exception()):
            if not isinstance(error, (OSError, iroh.IrohError, RuntimeFault, ValueError)):
                LOGGER.error("Peer operation failed (%s)", type(error).__name__)
            # Completed stream frames can keep the Rust socket alive across a
            # direct-only restart, even after the endpoint itself has closed.
            traceback.clear_frames(error.__traceback__)

    async def start(self, spec, address=None):
        async with self.lock:
            require(not self.service.paused and not self.closing, "PEER_PAUSED", "Connections paused")
            config = Listen(relay_mode=spec.relay_mode, relay_urls=spec.relay_urls)
            if self.endpoint:
                require(self.spec == config, "NETWORK_IN_USE", "Use the current network mode")
                return self.endpoint
            self.keys = PeerKeys(self.service.host.root)
            if "endpoint" not in self.keys.values:
                self.keys.put("endpoint", iroh.SecretKey.generate().to_bytes().hex())
            secret = bytes.fromhex(self.keys.values["endpoint"])
            try:
                endpoint = await bind(config, secret, address)
            except RuntimeFault as error:
                if not address or error.code != "BIND_FAILED":
                    raise
                # Windows can release the old QUIC socket shortly after close() resolves.
                # Retry the exact remembered address once so direct-only tickets stay valid.
                await asyncio.sleep(0.15)
                endpoint = await bind(config, secret, address)
            endpoint.set_alpns([ALPN, PEER])
            addresses = endpoint.bound_sockets()
            address = next((s for s in addresses if not s.startswith("[")), addresses[0])
            await self.store.call(lambda db: save_setting(db, "endpoint", dict(config.model_dump(), address=address)))
            self.endpoint, self.spec = endpoint, config
            PathUpdates.bind_loop(asyncio.get_running_loop())
            _ENDPOINTS.add(self)
            self.last_route = self.route(endpoint.addr())
            self.watcher = endpoint.watch_addr(self)
            self.task(self.listen(endpoint))
            return endpoint

    async def listen(self, endpoint):
        while self.endpoint is endpoint:
            incoming = await endpoint.accept_next()
            if incoming is None:
                break
            self.task(self.accept(incoming))

    async def accept(self, incoming):
        connection = None
        try:
            async with asyncio.timeout(15):
                connection = await (await incoming.accept()).connect()
            peer_id = str(connection.remote_id())
            row = await self.store.call(lambda db: device(db, peer_id, active=False))
            if self.closing or self.service.paused or row and row["state"] in {"blocked", "paused"}:
                return
            if connection.alpn() == ALPN:
                link = self.service.mobile.get(peer_id) or self.service.inviting_mobile
                if link and (not row or row["kind"] == "mobile"):
                    await link.connected(connection)
                return
            if connection.alpn() != PEER or row and row["kind"] != "desktop":
                return
            async with asyncio.timeout(310):
                stream = _IrohStream(connection, await connection.accept_bi())
                await self.authenticate(stream, peer_id, row)
            await Connection(self.service, connection, False).run()
        finally:
            if connection:
                connection.close(0, b"")

    async def authenticate(self, stream, peer_id, row):
        hello = await asyncio.wait_for(receive(stream), 10)
        rid, sid = hello["rid"], secrets.token_hex(16)
        pair = hello.get("pair") is True
        if pair:
            require(not row or row["state"] == "revoked", "PAIRING_UNAVAILABLE", "Already paired")
            offer = self.service.offer
            require(offer and offer["kind"] == "desktop", "PAIRING_UNAVAILABLE", "No invitation")
            pin, digest = offer["code"], None
        else:
            require(row and row["state"] == "active", "PERMISSION_DENIED", "Device unavailable")
            pin, digest = None, row["inbound_token_digest"]
        auth = await asyncio.to_thread(ServerAuth, pin, digest, rid, sid, str(self.endpoint.id()), peer_id)
        await send(stream, {"sid": sid, "challenge": auth.challenge()})
        proof = await asyncio.wait_for(receive(stream), 10)
        if pair:
            self.service.attempt(offer)
        try:
            answer = await asyncio.to_thread(auth.accept, proof)
        except ValueError:
            if pair and offer["attempts"] == 5:
                self.service.clear_offer(offer)
            raise
        if pair:
            name = await self.service.approval(offer, peer_id, hello.get("name"), "desktop")
        await send(stream, {"response": answer, "name": self.name})
        data = await asyncio.wait_for(receive(stream), 10)
        token = auth.open_device(data["box"])
        require(re.fullmatch("[a-f0-9]{64}", token), "PERMISSION_DENIED", "Bad credential")
        if pair:
            outbound = secrets.token_hex(32)
            await self.save(peer_id, name, token, outbound, data["ticket"])
            await send(stream, {"token": outbound})
        else:
            require(hmac.compare_digest(digest, hashlib.sha256(token.encode()).digest()),
                    "PERMISSION_DENIED", "Invalid device")
            await self.store.call(lambda db: device(db, peer_id))
            await send(stream, {"ok": True})

    async def save(self, peer_id, name, incoming, outgoing, ticket):
        addr = iroh.EndpointTicket.from_string(ticket).endpoint_addr()
        require(str(addr.id()) == peer_id and not self.service.paused and
                not (self.spec.relay_mode == "disabled" and addr.relay_url()),
                "PERMISSION_DENIED", "Identity changed")
        digest = hashlib.sha256(incoming.encode()).digest()
        self.keys.put(peer_id, outgoing)
        try:
            await self.store.call(lambda db: remember(db, peer_id, "desktop", "peer", name, digest,
                                                     self.spec.model_dump(), ticket=ticket), transaction=True)
        except BaseException:
            self.keys.put(peer_id, None)
            raise

    async def dial(self, addr, ticket, pin=None, label=""):
        peer_id = str(addr.id())
        connection = None
        try:
            async with asyncio.timeout(15):
                connection = await self.endpoint.connect(addr, PEER)
                stream = _IrohStream(connection, await connection.open_bi())
                rid = secrets.token_hex(16)
                await send(stream, {"rid": rid, "name": self.name, "pair": pin is not None})
                hello = await receive(stream)
                token = secrets.token_hex(32) if pin else self.keys.values[peer_id]
                auth = ClientAuth(pin, token, rid, hello["sid"], peer_id, str(self.endpoint.id()))
                await send(stream, await asyncio.to_thread(auth.prove, hello["challenge"]))
            answer = await asyncio.wait_for(receive(stream), 305 if pin else 10)
            auth.verify(answer["response"])
            credentials = {"box": auth.seal("device", token)}
            if pin:
                own = self.endpoint.addr()
                addresses = list(direct_addresses(own.direct_addresses()))
                credentials["ticket"] = str(iroh.EndpointTicket.from_addr(
                    iroh.EndpointAddr(own.id(), own.relay_url(), addresses)))
            await send(stream, credentials)
            result = await asyncio.wait_for(receive(stream), 10)
            if pin:
                require(re.fullmatch("[a-f0-9]{64}", result["token"]), "INVALID_REQUEST", "Invalid token")
                await self.save(peer_id, label or answer["name"][:80], result["token"], token, ticket)
            else:
                await self.store.call(lambda db: device(db, peer_id))
            self.redial.pop(peer_id, None)
            self.attempts.pop(peer_id, None)
            self.service.connecting.pop(peer_id, None)
            await Connection(self.service, connection, True).run()
        finally:
            if connection:
                connection.close(0, b"")

    def retry(self, peer_id, *, immediate=False):
        if self.closing or self.service.paused or peer_id in self.redial or peer_id in self.service.connections:
            return
        self.redial[peer_id] = self.task(self.reconnect(peer_id, immediate))

    async def reconnect(self, peer_id, immediate):
        try:
            for attempt in range(6):
                self.attempts[peer_id] = attempt + 1
                self.service.notify()
                if not immediate or attempt:
                    await asyncio.sleep(retry_delay(attempt))
                if peer_id in self.service.connections:
                    break
                row = await self.store.call(lambda db: device(db, peer_id))
                ticket = json.loads(row["last_ticket_json"])
                try:
                    await self.dial(iroh.EndpointTicket.from_string(ticket).endpoint_addr(), ticket)
                    break
                except (iroh.IrohError, OSError):
                    if self.redial.get(peer_id) is not asyncio.current_task():
                        break
        finally:
            if self.redial.get(peer_id) is asyncio.current_task():
                self.redial.pop(peer_id, None)
                self.attempts.pop(peer_id, None)
            self.service.notify()

    async def close(self):
        self.closing = True
        if self.watcher:
            await self.watcher.stop()
            self.watcher = None
        if self.endpoint:
            endpoint = self.endpoint
            await endpoint.close()
        for task in tuple(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.endpoint = None
        _ENDPOINTS.discard(self)
        if not _ENDPOINTS:
            iroh.iroh_ffi.uniffi_set_event_loop(None)
