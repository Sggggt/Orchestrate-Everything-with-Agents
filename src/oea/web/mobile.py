"""Host-wide, opt-in Android pairing. The management HTTP server remains local."""

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import secrets
import socket
import ssl
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field

from oea.contracts.configuration import Configuration
from oea.contracts.errors import RuntimeFault, require
from oea.security.files import atomic_write
from oea.storage.persistence import encode


PROTOCOL = 2
LOGGER = logging.getLogger(__name__)


class Listen(Configuration):
    ip: str = Field(max_length=45)
    port: int = Field(strict=True, ge=1, le=65535)


class Hello(Configuration):
    version: Literal[2]
    pair: str | None = Field(None, pattern="^[0-9a-f]{24}$")
    token: str = Field(pattern="^[0-9a-f]{64}$")


class Request(Configuration):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    op: str = Field(pattern=r"^[a-z][a-z_.]{0,47}$")
    args: dict = Field(default_factory=dict)


def local_ips():
    with suppress(socket.gaierror):
        addresses = socket.getaddrinfo(socket.gethostname(), None, type=socket.SOCK_STREAM)
        return sorted({str(ip) for *_, addr in addresses if (ip := ipaddress.ip_address(addr[0]))
                       and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast)})
    return []


def endpoint(ip):
    # Android Emulator forwards this special address to the computer's IPv4 loopback.
    return "10.0.2.2" if str(ip) == "127.0.0.1" else str(ip)


def identity(root, ip, port):
    import qrcode
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "OEA Mobile")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().issuer_name(subject).subject_name(subject)
            .serial_number(x509.random_serial_number()).public_key(key.public_key())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]), critical=False)
            .sign(key, hashes.SHA256()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    with TemporaryDirectory(dir=root) as tmp:
        pem = Path(tmp) / "mobile.pem"
        atomic_write(pem, cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        ctx.load_cert_chain(pem)
    # 128-bit certificate pin checked before the phone sends the 96-bit one-time secret.
    code = cert.fingerprint(hashes.SHA256())[:16].hex() + secrets.token_hex(12)
    qr = qrcode.QRCode(border=4)
    qr.add_data(f"OEA{PROTOCOL}|{endpoint(ip)}|{port}|{code}")
    matrix = ["".join("1" if cell else "0" for cell in row) for row in qr.get_matrix()]
    return ctx, code, matrix


def write(writer, frame):
    writer.write((encode(frame) + "\n").encode())


class Link:
    """One pairing owns its provider sessions even while the phone is offline."""

    def __init__(self, host, spec):
        self.host, self.spec = host, spec
        self.id = secrets.token_hex(12)
        self.name = socket.gethostname() or "OEA"
        self.token = self.code = self.active = self.server = None
        self.providers = None
        self.workers = {}
        self.changed = asyncio.Event()
        self.closing = None

    def notify(self):
        self.changed.set()
        self.changed = asyncio.Event()

    async def start(self):
        try:
            ip = ipaddress.ip_address(self.spec.ip)
        except ValueError:
            raise RuntimeFault("INVALID_IP", "Enter a local IP address") from None
        require(not (ip.is_unspecified or ip.is_multicast or ip.is_link_local or "%" in str(ip)
                     or getattr(ip, "ipv4_mapped", None)),
                "INVALID_IP", "Select one reachable network interface")
        ctx, self.code, self.matrix = await asyncio.to_thread(identity, self.host.root, ip, self.spec.port)
        self.ip = str(ip)
        try:
            self.server = await asyncio.start_server(self.connected, self.ip, self.spec.port, ssl=ctx,
                limit=512 * 1024, ssl_handshake_timeout=8, ssl_shutdown_timeout=2)
        except OSError:
            raise RuntimeFault("BIND_FAILED", "Address or port unavailable on this computer") from None
        self.timeout = asyncio.get_running_loop().call_later(300, self.revoke)

    def status(self):
        result = {"id": self.id, "host": self.name, "version": PROTOCOL, "ip": self.ip, "address": endpoint(self.ip), "port": self.spec.port,
                  "paired": self.token is not None, "online": self.active is not None}
        if self.code:
            result.update(code=self.code, matrix=self.matrix)
        return result

    def revoke(self):
        if self.server is None:
            return
        self.timeout.cancel()
        self.server.close()
        if self.active and not self.active.is_closing():
            with suppress(OSError):
                write(self.active, {"type": "revoked"})
        self.server = self.code = self.token = self.matrix = self.active = None
        for writer in self.workers.values():
            writer.close()
        self.notify()
        self.closing = asyncio.create_task(self._finish())

    async def _finish(self):
        # Revoke the CLI connections while outstanding RPCs are still waiting for replies.
        closing = list(self.workers)
        if self.providers:
            closing.append(self.providers.close())
        if closing:
            await asyncio.gather(*closing)
        self.providers = None

    async def emit(self, event):
        writer = self.active
        if writer and not writer.is_closing():
            with suppress(OSError):
                write(writer, {"type": "event", **self.host.redact(event)})
                await writer.drain()

    async def dispatch(self, request, workspace, writer):
        if self.active is not writer:
            return
        try:
            if request.op.startswith("provider."):
                if self.providers is None:
                    from oea.web.mobile_providers import Providers
                    self.providers = Providers(self.host, self.emit)
                result = self.host.redact(await self.providers.call(request.op, request.args))
            else:
                result = await workspace.call(request.op, request.args)
            frame = {"type": "result", "id": request.id, "result": result}
        except RuntimeFault as error:
            frame = {"type": "error", "id": request.id, "code": error.code,
                     "message": self.host.redact(error.safe_message)}
        except ValueError:
            frame = {"type": "error", "id": request.id, "code": "INVALID_REQUEST", "message": "Invalid parameters"}
        except Exception as error:
            # Isolate independent requests. Never include credentials, arguments or transport data in logs.
            LOGGER.error("Mobile operation %s failed (%s)", request.op, type(error).__name__)
            frame = {"type": "error", "id": request.id, "code": "INTERNAL_ERROR", "message": "Operation failed"}
        if self.active is writer:
            with suppress(OSError):
                write(writer, frame)
                await writer.drain()

    async def serve(self, reader, writer):
        from oea.web.mobile_workspace import Workspace

        def active():
            return self.active is writer and not writer.is_closing()

        async def event(data):
            if active():
                await self.emit(data)

        workspace = Workspace(self.host, "mobile_" + self.id, event, active)
        pending = set()
        try:
            write(writer, {"type": "ready", "version": PROTOCOL, "host": self.name})
            while active():
                line = await asyncio.wait_for(reader.readline(), timeout=90)
                if not line or not active():
                    return
                if line.strip() == b'{"ping":1}':
                    write(writer, {"type": "pong"})
                    await writer.drain()
                    continue
                request = Request.model_validate_json(line)
                if request.op == "disconnect" and not request.args:
                    write(writer, {"type": "result", "id": request.id, "result": {"stopped": True}})
                    self.active = None
                    self.revoke()
                    return
                if request.op == "watch":
                    # Preserve selection order. Other reads and writes may complete independently.
                    await self.dispatch(request, workspace, writer)
                else:
                    task = asyncio.create_task(self.dispatch(request, workspace, writer))
                    pending.add(task)
                    task.add_done_callback(pending.discard)
        finally:
            if self.active is writer:
                self.active = None
                self.notify()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            await workspace.close()

    async def connected(self, reader, writer):
        task = asyncio.current_task()
        self.workers[task] = writer
        try:
            hello = Hello.model_validate_json(await asyncio.wait_for(reader.readline(), timeout=10))
            if self.server is None:
                return
            digest = hashlib.sha256(hello.token.encode()).digest()
            if self.code and hello.pair and hmac.compare_digest(self.code[32:], hello.pair):
                self.token, self.code, self.matrix = digest, None, None
                self.timeout.cancel()
            elif hello.pair or not self.token or not hmac.compare_digest(self.token, digest):
                write(writer, {"type": "denied"})
                await writer.drain()
                return
            if self.active:
                self.active.close()
            self.active = writer
            self.notify()
            await self.serve(reader, writer)
        except ValueError:
            if not writer.is_closing():
                write(writer, {"type": "error", "code": "INVALID_REQUEST"})
        except (OSError, asyncio.TimeoutError):
            pass
        finally:
            if self.active is writer:
                self.active = None
                self.notify()
            writer.close()
            self.workers.pop(task)


class MobileAccess:
    def __init__(self, host):
        self.host, self.link = host, None
        self.lock = asyncio.Lock()

    async def start(self, spec):
        async with self.lock:
            require(not self.link or not self.link.server, "MOBILE_ACTIVE", "Stop the current link first")
            if self.link and self.link.closing:
                await asyncio.shield(self.link.closing)
            link = Link(self.host, spec)
            await link.start()
            self.link = link
            return link.status()

    async def stop(self, identity=None):
        async with self.lock:
            link = self.link
            if link:
                require(identity in (None, link.id), "LINK_CHANGED", "Refresh the active link")
                link.revoke()
                await asyncio.shield(link.closing)
                self.link = None
