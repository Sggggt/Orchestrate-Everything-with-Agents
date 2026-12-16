"""Ephemeral rendezvous only. The broker never receives a workbench frame."""

import asyncio
import json
import re
import secrets
import ssl
from contextlib import suppress

from paho.mqtt import client as mqtt

from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import encode
from oea.web.mobile_auth import route
from oea.web.mobile_rtc import answer


PREFIX = "oea/link/v3/"
DISCOVER = PREFIX + "discover"
BROKER = "broker.emqx.io"
ID = re.compile("[0-9a-f]{32}")


class Rendezvous:
    """Use a fresh reply address per exchange and a keyed topic after pairing."""

    def __init__(self, link):
        self.link = link
        self.loop = asyncio.get_running_loop()
        self.ready = asyncio.Event()
        self.topic = DISCOVER
        self.pending = {}
        self.requests = set()
        self.sessions = set()
        self.closed = False
        self.listening = None
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "oea-" + secrets.token_hex(16),
                                  clean_session=True, protocol=mqtt.MQTTv311)
        self.client.tls_set_context(ssl.create_default_context())
        self.client.connect_timeout = 8
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.on_connect = self._connected
        self.client.on_disconnect = self._disconnected
        self.client.on_subscribe = self._subscribed
        self.client.on_message = self._message

    async def start(self):
        self.client.connect_async(BROKER, 8883, keepalive=30)
        self.client.loop_start()
        try:
            await asyncio.wait_for(self.ready.wait(), 30)
        except TimeoutError:
            raise RuntimeFault("SIGNAL_UNAVAILABLE", "无法连接公网信令服务，请重试或选择 IP 直连。") from None

    def _connected(self, client, userdata, flags, reason, properties):
        if not reason.is_failure:
            self.loop.call_soon_threadsafe(self._listen)

    def _disconnected(self, client, userdata, flags, reason, properties):
        if not self.closed:
            self.loop.call_soon_threadsafe(self._offline)

    def _offline(self):
        self.ready.clear()
        self.listening = None
        self.link.notify()

    def _listen(self):
        if not self.closed:
            self.listening = self.client.subscribe(self.topic)[1]

    def _subscribed(self, client, userdata, mid, reasons, properties):
        if reasons and not reasons[0].is_failure:
            self.loop.call_soon_threadsafe(self._online, mid)

    def _online(self, mid):
        if not self.closed and self.listening == mid:
            self.ready.set()
            self.link.notify()

    def paired(self, key):
        self.topic = PREFIX + "r/" + route(key)
        self.client.unsubscribe(DISCOVER)
        self._listen()

    def _message(self, client, userdata, msg):
        if not self.closed and not msg.retain and 0 < len(msg.payload) <= 65536:
            self.loop.call_soon_threadsafe(self.receive, msg.topic, msg.payload)

    def receive(self, topic, payload):
        if self.closed:
            return
        try:
            frame = json.loads(payload)
        except (ValueError, RecursionError):
            return
        if not isinstance(frame, dict):
            return
        rid = frame.get("rid")
        if not isinstance(rid, str) or not ID.fullmatch(rid):
            return
        if topic == self.topic:
            if frame.get("type") != "hello" or frame.get("version") != 3:
                return
            # Limit unauthenticated public work, including abandoned challenges.
            if len(self.pending) >= 5 or rid in self.pending:
                return
            sid = secrets.token_hex(16)
            inbox = asyncio.Queue(maxsize=2)
            self.pending[rid] = sid, inbox
            task = self.loop.create_task(self._exchange(rid, sid, inbox))
            self.requests.add(task)
            task.add_done_callback(self.requests.discard)
        elif rid in self.pending:
            sid, inbox = self.pending[rid]
            if topic == PREFIX + "h/" + sid and frame.get("sid") == sid and not inbox.full():
                inbox.put_nowait(frame)

    def send(self, rid, sid, kind, **body):
        result = self.client.publish(PREFIX + "p/" + rid,
            encode(dict(type=kind, rid=rid, sid=sid, **body)).encode(), qos=0, retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError("Signaling connection closed")

    async def _exchange(self, rid, sid, inbox):
        topic = PREFIX + "h/" + sid
        try:
            pairing = self.link.token is None
            auth = await self.link.challenge(rid, sid)
            if self.closed or pairing != (self.link.token is None):
                return
            # Subscribe before publishing on this same ordered broker connection.
            self.client.subscribe(topic)
            self.send(rid, sid, "challenge", challenge=auth.challenge())
            proof = await asyncio.wait_for(inbox.get(), 15)
            if proof.get("type") != "proof":
                return
            response = await self.link.prove(auth, proof.get("proof"), pairing)
            self.send(rid, sid, "verified", response=response)
            offer = await asyncio.wait_for(inbox.get(), 25)
            if offer.get("type") != "offer":
                return
            sdp = auth.open("offer", offer.get("box"))

            async def connected(reader, writer):
                await self.link.connected(reader, writer, rtc_pairing=pairing)

            if self.closed or pairing != (self.link.token is None):
                return
            answer_sdp, session = await answer(sdp, connected)
            self.sessions.add(session)
            self.loop.create_task(self._forget(session))
            self.send(rid, sid, "answer", box=auth.seal("answer", answer_sdp))
        except (ValueError, OSError, RuntimeFault):
            # A public message cannot force a denial on a different peer.
            return
        finally:
            self.pending.pop(rid, None)
            if not self.closed:
                self.client.unsubscribe(topic)

    async def _forget(self, session):
        await session.closed.wait()
        self.sessions.discard(session)

    def close(self):
        self.closed = True
        self.client.disconnect()
        for task in self.requests:
            task.cancel()

    async def wait_closed(self):
        with suppress(asyncio.CancelledError):
            await asyncio.gather(*self.requests, return_exceptions=True)
        await asyncio.gather(*(s.close() for s in self.sessions), asyncio.to_thread(self.client.loop_stop))
