"""Offline transport boundaries. Test relay selection without contacting public relays."""

import asyncio
import base64
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

import iroh

from oea.contracts.errors import RuntimeFault
from oea.web.mobile_iroh import (
    ALPN, BUFFER_LIMIT, REQUEST_LIMIT, Listen, _IrohStream, bind, direct_addresses, invitation,
)


class InvitationTests(unittest.TestCase):
    def test_relay_presets_and_url_validation(self):
        default = Listen().options()
        self.assertEqual(default.alpns, [ALPN])
        self.assertEqual(default.relay_mode.relay_map().urls(), iroh.RelayMode.default_mode().relay_map().urls())
        self.assertEqual(Listen(relay_mode="disabled").options().relay_mode.relay_map().urls(), [])
        urls = ["https://relay.example.com", "https://[2001:db8::1]:8443/"]
        custom = Listen(relay_mode="custom", relay_urls=urls)
        relays = custom.options().relay_mode.relay_map()
        self.assertEqual(relays.len(), 2)
        self.assertTrue(all(relays.contains(url) for url in urls))
        for bad in ["http://relay.example.com", "https://localhost.", "https://host.localhost",
                    "https://user@relay.example.com", "https://relay.example.com/not-root",
                    "https://relay.example.com?", "https://relay.example.com#fragment", "https://",
                    "https://relay.example.com:0", "https://relay.example.com:65536",
                    "https://127.1", "https://0177.0.0.1", "https://2130706433", "https://0x7f000001",
                    "https://127.0.0.1", "https://[::1]", "https://[::ffff:127.0.0.1]", "https://[::]",
                    "https://169.254.0.1", "https://[fe80::1]", "https://224.0.0.1", "https://[ff02::1]",
                    "https://198.18.0.1", "https://198.19.255.255", "https://[::ffff:198.18.0.1]",
                    "https://0.0.0.0", "https://" + "a." * 124 + "example.com", "https://example.com\n"]:
            with self.subTest(url=bad), self.assertRaises(ValueError):
                Listen(relay_mode="custom", relay_urls=[bad])
        for mode, invalid in [("default", urls), ("disabled", urls), ("custom", []), ("custom", urls * 2)]:
            with self.assertRaises(ValueError):
                Listen(relay_mode=mode, relay_urls=invalid)

    def test_relay_origins_are_distinct_after_normalization(self):
        origin = "https://relay.example.com"
        for duplicate in [origin, origin + "/", origin + ".:443", "https://RELAY.example.com:443/"]:
            with self.subTest(duplicate=duplicate), self.assertRaises(ValueError):
                Listen(relay_mode="custom", relay_urls=[origin, duplicate])
        with self.assertRaises(ValueError):
            Listen(relay_mode="custom", relay_urls=["https://192.0.2.1", "https://[::ffff:192.0.2.1]"])
        spec = Listen(relay_mode="custom", relay_urls=[origin, "HTTPS://RELAY.example.com:8443"])
        self.assertEqual(spec.options().relay_mode.relay_map().len(), 2)

    def test_ticket_filters_virtual_and_non_routable_addresses(self):
        good = ["192.0.2.1:5000", "[2001:db8::1]:5001"]
        bad = ["127.0.0.2:42", "0.0.0.0:42", "169.254.0.1:42", "224.0.0.1:42", "198.18.0.1:42",
               "198.19.255.255:42", "[::1]:42", "[::]:42", "[fe80::1]:42", "[ff02::1]:42",
               "[::ffff:198.18.0.1]:42", "[::ffff:127.0.0.1]:42"]
        self.assertEqual(list(direct_addresses(good + bad)), good)
        identity = iroh.SecretKey.generate().public()
        urls = ["https://relay.example.com"]
        spec = Listen(relay_mode="custom", relay_urls=urls)
        raw = invitation(spec, iroh.EndpointAddr(identity, urls[0], good + bad), "012345")
        self.assertLessEqual(len(raw), 2048)
        prefix, payload, pin = raw.split("|")
        self.assertEqual((prefix, pin), ("OEA4", "012345"))
        self.assertRegex(payload, "^[A-Za-z0-9_-]+$")
        fields = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        addr = iroh.EndpointTicket.from_string(fields.pop("ticket")).endpoint_addr()
        self.assertEqual(fields, spec.model_dump())
        self.assertEqual(addr.id(), identity)
        self.assertTrue(spec.options().relay_mode.relay_map().contains(addr.relay_url()))
        self.assertCountEqual(addr.direct_addresses(), good)
        with self.assertRaises(RuntimeFault) as error:
            invitation(Listen(relay_mode="disabled"), iroh.EndpointAddr(identity, None, bad), pin)
        self.assertEqual(error.exception.code, "NO_DIRECT_ADDRESS")
        huge = [f"[2001:db8::{n:x}]:5000" for n in range(1, 100)]
        with self.assertRaises(RuntimeFault) as error:
            invitation(spec, iroh.EndpointAddr(identity, urls[0], huge), pin)
        self.assertEqual(error.exception.code, "INVITATION_TOO_LONG")


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_unavailable_relay_releases_endpoint(self):
        endpoint = AsyncMock()
        endpoint.online.side_effect = TimeoutError
        with patch.object(iroh.Endpoint, "bind", AsyncMock(return_value=endpoint)):
            with self.assertRaises(RuntimeFault) as error:
                await bind(Listen())
        self.assertEqual(error.exception.code, "RELAY_UNAVAILABLE")
        endpoint.close.assert_awaited_once()

    async def test_fragmented_coalesced_and_truncated_requests(self):
        stream = _IrohStream(Mock(), Mock())
        stream.recv.read = AsyncMock(side_effect=[b'{"a":', b'1}\n{}\n{"b":', b'2}', b''])
        self.assertEqual(await stream.readline(), b'{"a":1}\n')
        self.assertEqual(await stream.readline(), b'{}\n')
        self.assertEqual(await stream.readline(), b"")
        stream = _IrohStream(Mock(), Mock())
        stream.recv.read = AsyncMock(side_effect=lambda limit: b"x" * limit)
        with self.assertRaises(ConnectionError):
            await stream.readline()
        self.assertEqual(len(stream.buffer), REQUEST_LIMIT + 1)
        stream.connection.close.assert_called_once()

    async def test_serialized_order_and_backpressure_count_inflight_data(self):
        stream = _IrohStream(Mock(), Mock())
        entered = asyncio.Event()
        resume = asyncio.Event()
        sent = []

        async def blocked(data):
            entered.set()
            await resume.wait()
            sent.append(data)

        stream.send.write_all = blocked
        stream.write(b"first\n")
        first = asyncio.create_task(stream.drain())
        await asyncio.wait_for(entered.wait(), 1)
        stream.write(b"second\n")
        second = asyncio.create_task(stream.drain())
        resume.set()
        await asyncio.gather(first, second)
        self.assertEqual(sent, [b"first\n", b"second\n"])
        self.assertEqual(stream.queued, 0)
        entered.clear()
        resume.clear()
        stream.write(b"x" * BUFFER_LIMIT)
        draining = asyncio.create_task(stream.drain())
        await asyncio.wait_for(entered.wait(), 1)
        with self.assertRaises(ConnectionError):
            stream.write(b"\n")
        self.assertTrue(stream.is_closing())
        resume.set()
        await draining

    async def test_write_timeout_closes_the_connection(self):
        stream = _IrohStream(Mock(), Mock())
        stream.send.write_all = AsyncMock(side_effect=TimeoutError)
        stream.write(b"{}\n")
        with self.assertRaises(ConnectionError):
            await stream.drain()
        self.assertTrue(stream.is_closing())
