"""Exercise real ICE, DTLS, SCTP and data channels without a public network."""

import asyncio
import unittest
from unittest.mock import patch

from aioice.ice import StunProtocol
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

from oea.web import mobile_rtc


class MobileRtcTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("aioice.ice.get_host_addresses", return_value=["127.0.0.1"]))
        self.peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.addAsyncCleanup(mobile_rtc.close_peer, self.peer)
        self.opened = asyncio.Event()
        self.output = asyncio.Queue()
        self.served = asyncio.Event()
        self.received = asyncio.Queue()

    async def offer(self, **options):
        self.channel = self.peer.createDataChannel("oea", **options)
        self.channel.on("open", self.opened.set)
        self.channel.on("message", self.output.put_nowait)
        await self.peer.setLocalDescription(await self.peer.createOffer())
        return self.peer.localDescription.sdp

    async def handle(self, reader, writer):
        self.writer = writer
        self.served.set()
        while line := await reader.readline():
            self.received.put_nowait(line)

    async def connect(self, **options):
        offer = await self.offer(**options)
        answer, self.session = await mobile_rtc.answer(offer, self.handle, stun=False)
        self.addAsyncCleanup(self.session.close)
        self.assertIn("a=end-of-candidates", answer)
        self.assertNotIn("typ relay", answer)
        await self.peer.setRemoteDescription(RTCSessionDescription(sdp=answer, type="answer"))
        if not options:
            await asyncio.wait_for(self.opened.wait(), 5)
            await asyncio.wait_for(self.served.wait(), 5)

    async def test_jsonl_order_backpressure_and_final_frame(self):
        await self.connect()
        request = ("测" * 30000 + "\n").encode()
        for offset in range(0, len(request), 16384):
            self.channel.send(request[offset:offset + 16384])
        self.assertEqual(await asyncio.wait_for(self.received.get(), 5), request)

        snapshot = ("文" * 700000 + "\n").encode()
        event = b'{"type":"event"}\n'
        revoked = b'{"type":"revoked"}\n'
        received = bytearray()

        async def receive_until(frame):
            while not received.endswith(frame):
                chunk = await self.output.get()
                self.assertLessEqual(len(chunk), 16384)
                received.extend(chunk)

        self.writer.write(snapshot)
        self.writer.write(event)
        # drain() is backpressure, not a delivery receipt. Check delivery at
        # the other end before starting the separate revocation deadline.
        async with asyncio.timeout(20):
            await self.writer.drain()
            await receive_until(event)
        self.assertEqual(received, snapshot + event)
        self.writer.write(revoked)
        self.writer.close()
        self.assertTrue(self.writer.is_closing())
        async with asyncio.timeout(5):
            await receive_until(revoked)
            await self.session.closed.wait()
        self.assertEqual(received, snapshot + event + revoked)

    async def test_disconnect_does_not_dispatch_partial_request(self):
        await self.connect()
        self.channel.send(b'{"incomplete":true}')
        self.channel.close()
        await asyncio.wait_for(self.session.closed.wait(), 5)
        self.assertTrue(self.received.empty())
        with self.assertRaises(ConnectionError):
            self.writer.write(b"late\n")

    async def test_close_with_udp_writes_in_flight_releases_both_sockets(self):
        await self.connect()
        sockets = []
        close = StunProtocol.close

        async def during_send(protocol):
            # Reproduce a send and a close in the same event-loop turn.
            sock = protocol.transport.get_extra_info("socket")
            sockets.append(sock)
            protocol.transport.sendto(b"pending", sock.getsockname())
            await close(protocol)

        with patch.object(StunProtocol, "close", during_send):
            self.writer.close()
            async with asyncio.timeout(5):
                await self.session.closed.wait()
                await mobile_rtc.close_peer(self.peer)
        self.assertEqual([sock.fileno() for sock in sockets], [-1, -1])

    async def test_oversized_request_terminates_connection(self):
        await self.connect()
        for _ in range(32):
            self.channel.send(b"x" * 16384)
        self.channel.send(b"x\n")
        await asyncio.wait_for(self.session.closed.wait(), 10)
        self.assertTrue(self.received.empty())

    async def test_unreliable_channel_never_reaches_handler(self):
        await self.connect(maxRetransmits=0)
        await asyncio.wait_for(self.session.closed.wait(), 5)
        self.assertFalse(self.served.is_set())

    async def test_reject_relay_or_media_before_connecting(self):
        offer = await self.offer()
        for invalid in (offer.replace("typ host", "typ relay"), offer + "m=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"):
            with self.assertRaises(ValueError):
                await mobile_rtc.answer(invalid, self.handle, stun=False)
        self.assertFalse(self.served.is_set())

    async def test_abandoned_offer_releases_peer(self):
        offer = await self.offer()
        with patch.object(mobile_rtc, "OPEN_TIMEOUT", 0.2):
            _, session = await mobile_rtc.answer(offer, self.handle, stun=False)
        self.addAsyncCleanup(session.close)
        await asyncio.wait_for(session.closed.wait(), 3)
        self.assertEqual(session.peer.connectionState, "closed")
        self.assertFalse(self.served.is_set())
