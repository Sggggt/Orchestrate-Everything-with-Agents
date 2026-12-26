"""Endpoint configuration and bounded streams shared by desktop and mobile links."""

import asyncio
import base64
import ipaddress
import json
import re
from collections import deque
from contextlib import suppress
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlsplit

import iroh
from pydantic import Field, model_validator

from oea.contracts.configuration import Configuration
from oea.contracts.errors import RuntimeFault, require


ALPN = b"oea/mobile/4"
REQUEST_LIMIT = 512 * 1024
BUFFER_LIMIT = 32 * 1024 * 1024
IO_TIMEOUT = 45
_FAKE_IP = ipaddress.ip_network("198.18.0.0/15")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _usable_ip(ip):
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return not (ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast or ip in _FAKE_IP)


def _relay_origin(url: str):
    if len(url) > 256 or not re.fullmatch(r"(?i:https)://(?:\[[0-9a-fA-F:.]+]|[a-zA-Z0-9.-]+)(?::[0-9]{1,5})?/?", url):
        raise ValueError("Expected an HTTPS relay origin")
    parts = urlsplit(url)
    host = parts.hostname
    if not host or parts.port == 0:
        raise ValueError("Invalid relay address")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # A URL parser can interpret shortened, octal or hexadecimal numbers as IPv4.
        host = host.removesuffix(".")
        labels = host.split(".")
        if (len(host) > 253 or host == "localhost" or host.endswith(".localhost")
                or re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", labels[-1])
                or not all(_LABEL.fullmatch(label) for label in labels)):
            raise ValueError("Invalid relay hostname") from None
    else:
        if not _usable_ip(address):
            raise ValueError("Invalid relay address")
        host = str(getattr(address, "ipv4_mapped", None) or address)
    return host, parts.port or 443


class Listen(Configuration):
    relay_mode: Literal["default", "custom", "disabled"] = "default"
    relay_urls: list[str] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def check_relays(self):
        if (self.relay_mode == "custom") != bool(self.relay_urls):
            raise ValueError("Only custom mode accepts one to three relay URLs")
        if len({_relay_origin(url) for url in self.relay_urls}) != len(self.relay_urls):
            raise ValueError("Relay URLs must have distinct origins")
        return self

    def options(self, secret=None, address=None):
        if self.relay_mode == "default":
            preset, relay = iroh.preset_n0(), iroh.RelayMode.default_mode()
        else:
            preset = iroh.preset_minimal()
            relay = iroh.RelayMode.custom_from_urls(self.relay_urls) if self.relay_urls else iroh.RelayMode.disabled()
        return iroh.EndpointOptions(preset=preset, relay_mode=relay, alpns=[ALPN], bind_addr=address,
                                    secret_key=secret or iroh.SecretKey.generate().to_bytes())


def direct_addresses(addresses):
    for address in addresses:
        host, port = address.rsplit(":", 1)
        if "%" in host or port == "0":
            continue
        ip = ipaddress.ip_address(host.strip("[]"))
        if _usable_ip(ip):
            yield address


def invitation(spec: Listen, addr, code: str) -> str:
    direct = list(direct_addresses(addr.direct_addresses()))
    if spec.relay_mode == "disabled":
        require(direct, "NO_DIRECT_ADDRESS", "No usable direct network address. Connect to a network or enable relays.")
    else:
        require(addr.relay_url(), "RELAY_UNAVAILABLE", "No relay is available")
    ticket = iroh.EndpointTicket.from_addr(iroh.EndpointAddr(addr.id(), addr.relay_url(), direct))
    payload = json.dumps({"ticket": str(ticket), "relay_mode": spec.relay_mode,
                          "relay_urls": spec.relay_urls}, separators=(",", ":")).encode()
    value = "OEA4|" + base64.urlsafe_b64encode(payload).decode().rstrip("=") + "|" + code
    require(len(value) <= 2048, "INVITATION_TOO_LONG", "Shorten the relay list or use shorter URLs")
    return value


async def bind(spec: Listen, secret=None, address=None):
    try:
        endpoint = await iroh.Endpoint.bind(spec.options(secret, address))
    except iroh.IrohError:
        raise RuntimeFault("BIND_FAILED", "Could not start the mobile endpoint") from None
    # Restoring an existing endpoint must not make local Host startup or
    # reading the last snapshot depend on the availability of a relay.
    if spec.relay_mode != "disabled" and address is None:
        try:
            await asyncio.wait_for(endpoint.online(), 15)
        except (TimeoutError, iroh.IrohError, asyncio.CancelledError) as error:
            await endpoint.close()
            if isinstance(error, asyncio.CancelledError):
                raise
            raise RuntimeFault("RELAY_UNAVAILABLE", "Could not connect to a relay") from None
    return endpoint


class _IrohStream:
    """Bound both the unframed input and the total of pending and in-flight writes."""

    def __init__(self, connection, stream):
        self.connection = connection
        self.recv, self.send = stream.recv(), stream.send()
        self.buffer = bytearray()
        self.pending = deque()
        self.queued = 0
        self.writing = asyncio.Lock()
        self.closing = False

    async def readline(self):
        offset = 0
        while not self.closing:
            end = self.buffer.find(b"\n", offset)
            if end > REQUEST_LIMIT or end < 0 and len(self.buffer) > REQUEST_LIMIT:
                self.close()
                raise ConnectionError("Mobile request too large")
            if end >= 0:
                line = bytes(self.buffer[:end + 1])
                del self.buffer[:end + 1]
                return line
            offset = len(self.buffer)
            data = await self.recv.read(min(65536, REQUEST_LIMIT + 1 - offset))
            if not data:
                return b""
            self.buffer.extend(data)
        return b""

    def write(self, data: bytes):
        if self.closing or self.queued + len(data) > BUFFER_LIMIT:
            self.close()
            raise ConnectionError("Mobile stream closed or full")
        self.pending.append(data)
        self.queued += len(data)

    async def drain(self):
        try:
            async with asyncio.timeout(IO_TIMEOUT), self.writing:
                while self.pending and not self.closing:
                    data = self.pending.popleft()
                    await self.send.write_all(data)
                    self.queued -= len(data)
        except (iroh.IrohError, TimeoutError) as error:
            self.close()
            raise ConnectionError("Mobile write failed") from error

    def is_closing(self):
        return self.closing

    async def finish(self):
        # QUIC close discards unacknowledged data. Give the final frame a bounded flush.
        with suppress(TimeoutError, OSError, iroh.IrohError):
            async with asyncio.timeout(2):
                await self.drain()
                await self.send.finish()
                await self.send.stopped()
        self.close()

    def close(self):
        if not self.closing:
            self.closing = True
            self.pending.clear()
            self.connection.close(0, b"")


class PathUpdates(iroh.PathChangeCallback):
    """Forward path changes to the same event used by the workbench status stream."""

    def __init__(self, notify):
        self.notify = notify

    @staticmethod
    def bind_loop(loop):
        # UniFFI 1.2 also calls call_soon from a Rust thread when dropping a callback.
        # Marshal both scheduling methods without changing the application's event loop.
        iroh.iroh_ffi.uniffi_set_event_loop(SimpleNamespace(
            create_task=loop.create_task, create_future=loop.create_future,
            call_soon=loop.call_soon_threadsafe, call_soon_threadsafe=loop.call_soon_threadsafe,
        ))

    async def on_change(self, paths):
        self.notify()
