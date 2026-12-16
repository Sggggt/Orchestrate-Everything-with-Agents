"""An authenticated SDP offer opens one direct, reliable JSONL data channel."""

import asyncio
import sys
from collections import deque
from contextlib import suppress

from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription


STUN = "stun:stun.miwifi.com:3478"
CHUNK = 16 * 1024
REQUEST_LIMIT = 512 * 1024
BUFFER_LIMIT = 32 * 1024 * 1024
OPEN_TIMEOUT = 30


def _check_offer(offer):
    # Check the transport before handing candidates or media to the ICE agent.
    lines = offer.splitlines()
    media = [line.split() for line in lines if line.startswith("m=")]
    if (len(media) != 1 or media[0][0] != "m=application"
            or media[0][2:] != ["UDP/DTLS/SCTP", "webrtc-datachannel"]):
        raise ValueError("Expected one WebRTC data channel")
    candidates = [line.split() for line in lines if line.startswith("a=candidate:")]
    if not candidates or any(len(c) < 8 or c[2].lower() != "udp" or c[6] != "typ"
                             or c[7] not in ("host", "srflx") for c in candidates):
        raise ValueError("Expected direct ICE candidates")


async def close_peer(peer: RTCPeerConnection) -> None:
    """Close ICE even if Windows loses the last datagram completion callback."""
    if sys.platform != "win32" or not peer.sctp:
        await peer.close()
        return

    if peer.sctp.state == "connected":
        # Give Proactor a turn to submit the last SCTP write before DTLS
        # sends its close notification and the ICE sockets shut down.
        await peer.sctp.stop()
        await asyncio.sleep(0)

    def abort_udp():
        # Proactor can miss connection_lost when UDP closes during a send.
        # aioice has no public abort API. Only touch this peer's transports
        # if graceful shutdown stalls, then let close() finish normally.
        ice = peer.sctp.transport.transport
        for protocol in ice._connection._protocols:
            protocol.transport.abort()

    fallback = asyncio.get_running_loop().call_later(0.5, abort_udp)
    try:
        await peer.close()
    finally:
        fallback.cancel()


class _Stream:
    """Present ordered binary fragments to the same handler as a TLS stream."""

    def __init__(self, channel, close):
        self.channel = channel
        self.close = close
        self.closing = False
        self.lines = asyncio.Queue(maxsize=64)
        self.partial = bytearray()
        self.pending = deque()
        self.remaining = 0
        self.drained = asyncio.Event()
        self.drained.set()
        self.ended = asyncio.Event()
        channel.on("message", self._message)
        channel.on("bufferedamountlow", self._flush)
        channel.on("close", self._ended)

    def _message(self, data):
        if self.closing:
            return
        if (not isinstance(data, bytes) or not 0 < len(data) <= CHUNK
                or len(self.partial) + len(data) > REQUEST_LIMIT + 1 or self.lines.full()
                or b"\n" in data[:-1]):
            self.close()
            return
        self.partial.extend(data)
        if data.endswith(b"\n"):
            self.lines.put_nowait(bytes(self.partial))
            self.partial.clear()

    async def readline(self):
        return b"" if self.closing else await self.lines.get()

    def is_closing(self):
        return self.closing or self.channel.readyState != "open"

    def write(self, data):
        if self.is_closing() or self.remaining + len(data) > BUFFER_LIMIT:
            self.close()
            raise ConnectionError("Mobile channel closed or full")
        if data:
            self.pending.append(memoryview(data))
            self.remaining += len(data)
            self.drained.clear()
            self._flush()

    def _flush(self):
        # The default bufferedAmountLowThreshold is zero. Refill in bounded
        # batches without interleaving concurrent results and event frames.
        while self.pending and self.channel.readyState == "open" and self.channel.bufferedAmount < 256 * 1024:
            view = self.pending.popleft()
            self.channel.send(bytes(view[:CHUNK]))
            self.remaining -= min(len(view), CHUNK)
            if len(view) > CHUNK:
                self.pending.appendleft(view[CHUNK:])
        if not self.pending and not self.channel.bufferedAmount:
            self.drained.set()

    async def drain(self):
        try:
            await asyncio.wait_for(self.drained.wait(), 55)
        except TimeoutError:
            self.close()
            raise
        if self.is_closing():
            raise ConnectionError("Mobile channel closed")

    def _ended(self):
        self.ended.set()
        self.drained.set()
        self.close()

    async def finish(self):
        self.closing = True
        if self.lines.empty():
            self.lines.put_nowait(b"")
        # drained only means SCTP accepted the bytes. Wait for the stream
        # reset handshake too, allowing one initial SCTP retransmission (3s).
        with suppress(TimeoutError):
            async with asyncio.timeout(4):
                await self.drained.wait()
                self.channel.close()
                await self.ended.wait()
        self.drained.set()


class _Session:
    def __init__(self, peer, connected):
        self.closed = asyncio.Event()
        self.peer = peer
        self.connected = connected
        self.stream = self.closing = self.worker = None
        self.timeout = asyncio.get_running_loop().call_later(OPEN_TIMEOUT, self._stop)
        peer.on("connectionstatechange", self._state)
        peer.on("datachannel", self._channel)

    def _state(self):
        if self.peer.connectionState in ("failed", "closed"):
            self._stop()

    def _channel(self, channel):
        if (self.stream or self.closing or channel.label != "oea" or not channel.ordered
                or channel.maxPacketLifeTime is not None or channel.maxRetransmits is not None):
            self._stop()
            return
        self.timeout.cancel()
        self.stream = _Stream(channel, self._stop)
        self.worker = asyncio.create_task(self._serve())

    async def _serve(self):
        try:
            await self.connected(self.stream, self.stream)
        finally:
            self._stop()

    def _stop(self):
        if self.closing is None:
            self.timeout.cancel()
            if self.stream:
                self.stream.closing = True
            self.closing = asyncio.create_task(self._finish())

    async def _finish(self):
        if self.stream:
            await self.stream.finish()
        await close_peer(self.peer)
        self.closed.set()

    async def close(self):
        self._stop()
        await asyncio.shield(self.closing)


async def answer(offer: str, connected, *, stun: bool = True) -> tuple[str, _Session]:
    """Answer only after the signaling layer has authenticated the complete offer."""
    _check_offer(offer)
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer(STUN)] if stun else []))
    session = _Session(peer, connected)
    try:
        async with asyncio.timeout(12):
            await peer.setRemoteDescription(RTCSessionDescription(sdp=offer, type="offer"))
            await peer.setLocalDescription(await peer.createAnswer())
        return peer.localDescription.sdp, session
    except BaseException:
        await session.close()
        raise
