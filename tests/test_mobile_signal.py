"""The public broker transports only the handshake and authenticated boxes."""

import asyncio
import hashlib
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

from oea.runtime.host import Host
from oea.web import mobile_rtc, mobile_signal
from oea.web.mobile import Listen, MobileAccess
from oea.web.mobile_auth import route
from test_mobile_auth import ClientAuth


class Broker:
    """Expose only MQTT publish/subscribe semantics. No internet or real credentials."""

    def __init__(self):
        self.out = asyncio.Queue()
        self.topics = set()

    def subscribe(self, topic):
        self.topics.add(topic)
        return 0, 1

    def unsubscribe(self, topic):
        self.topics.discard(topic)

    def publish(self, topic, data, qos, retain):
        assert qos == 0 and not retain
        self.out.put_nowait((topic, json.loads(data)))
        return SimpleNamespace(rc=0)

    def disconnect(self):
        self.topics.clear()

    def loop_stop(self):
        pass


class SignalTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        host = await self.enterAsyncContext(Host(Path(tmp) / "state"))
        await host.projects.create("Sample", project_id="p")
        self.access = MobileAccess(host)
        self.addAsyncCleanup(self.access.stop)
        self.broker = Broker()
        self.enterContext(patch("aioice.ice.get_host_addresses", return_value=["127.0.0.1"]))
        self.enterContext(patch.object(mobile_signal.mqtt, "Client", return_value=self.broker, create=True))
        self.broker.tls_set_context = lambda ctx: None
        self.broker.reconnect_delay_set = lambda **kwargs: None
        self.broker.connect_async = lambda *args, **kwargs: None

        def start():
            ok = SimpleNamespace(is_failure=False)
            self.broker.on_connect(None, None, None, ok, None)
            self.broker.on_subscribe(None, None, 1, [ok], None)

        self.broker.loop_start = start
        self.info = await self.access.start(Listen(mode="rtc"))
        self.signal = self.access.link.rendezvous
        self.token = secrets.token_hex(32)
        self.enterContext(patch.object(mobile_signal, "answer",
                                      lambda sdp, accept: mobile_rtc.answer(sdp, accept, stun=False)))

    async def signal_frame(self, kind):
        topic, frame = await asyncio.wait_for(self.broker.out.get(), 5)
        self.assertEqual(topic, mobile_signal.PREFIX + "p/" + self.rid)
        self.assertEqual((frame["type"], frame["rid"]), (kind, self.rid))
        return frame

    def post(self, topic, **frame):
        self.signal.receive(topic, json.dumps(dict(rid=self.rid, **frame)).encode())

    async def connect(self, pin, resume=False):
        self.rid = secrets.token_hex(16)
        key = hashlib.sha256(self.token.encode()).digest()
        address = mobile_signal.PREFIX + "r/" + route(key) if resume else mobile_signal.DISCOVER
        self.assertIn(address, self.broker.topics)
        self.post(address, type="hello", version=3)
        challenge = await self.signal_frame("challenge")
        sid = challenge["sid"]
        topic = mobile_signal.PREFIX + "h/" + sid
        auth = ClientAuth(pin, self.token, self.rid, sid, "rtc")
        self.post(topic, type="proof", sid=sid, proof=auth.prove(challenge["challenge"]))
        verified = await self.signal_frame("verified")
        auth.verify(verified["response"])
        client = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.addAsyncCleanup(mobile_rtc.close_peer, client)
        channel = client.createDataChannel("oea")
        opened, self.frames = asyncio.Event(), asyncio.Queue()
        channel.on("open", opened.set)
        channel.on("message", self.frames.put_nowait)
        await client.setLocalDescription(await client.createOffer())
        self.post(topic, type="offer", sid=sid, box=auth.seal("offer", client.localDescription.sdp))
        answer = await self.signal_frame("answer")
        self.assertEqual(set(answer), {"type", "rid", "sid", "box"})
        await client.setRemoteDescription(RTCSessionDescription(auth.open("answer", answer["box"]), "answer"))
        await asyncio.wait_for(opened.wait(), 5)
        channel.send((json.dumps({"version": 3, "token": self.token}) + "\n").encode())
        self.assertEqual((await self.read())["type"], "ready")
        return channel

    async def read(self):
        return json.loads(await asyncio.wait_for(self.frames.get(), 5))

    async def test_one_time_pin_then_reconnect_and_revoke(self):
        self.assertNotIn("ip", self.info)
        channel = await self.connect(self.info["code"])
        self.assertNotIn("code", self.access.link.status())
        self.assertNotIn(mobile_signal.DISCOVER, self.broker.topics)
        channel.send((json.dumps({"id": secrets.token_hex(16), "op": "projects", "args": {}}) + "\n").encode())
        self.assertEqual((await self.read())["result"]["items"][0]["name"], "Sample")
        self.assertTrue(self.broker.out.empty())
        channel.close()
        await self.connect(None, resume=True)
        await self.access.stop()
        self.assertEqual((await self.read())["type"], "revoked")
        self.assertFalse(self.broker.topics)

    async def test_wrong_proof_never_causes_ice_and_expires_invitation(self):
        for _ in range(5):
            self.rid = secrets.token_hex(16)
            self.post(mobile_signal.DISCOVER, type="hello", version=3)
            data = await self.signal_frame("challenge")
            self.post(mobile_signal.PREFIX+"h/"+data["sid"], type="proof", sid=data["sid"],
                      proof={"M1": secrets.token_hex(32), "A": secrets.token_hex(384)})
            async with asyncio.timeout(3):
                while self.rid in self.signal.pending:
                    await asyncio.sleep(.01)
        self.assertTrue(self.broker.out.empty())
        self.assertIsNone(self.access.link.server)
        self.assertFalse(self.signal.sessions)
