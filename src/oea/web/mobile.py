"""Scoped, opt-in Android pairing. The management HTTP server remains local."""

import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import socket
from contextlib import suppress
from typing import Annotated, Literal

import iroh
from cryptography.fernet import InvalidToken
from pydantic import Field

from oea.contracts.configuration import Configuration
from oea.contracts.errors import RuntimeFault, require
from oea.security.secrets import atomic_write, dpapi
from oea.storage.persistence import encode, rows
from oea.web.mobile_auth import ServerAuth
from oea.web.mobile_iroh import ALPN, IO_TIMEOUT, Listen, PathUpdates, _IrohStream, bind, invitation


PROTOCOL = 4
PAIR_ATTEMPTS = 5
PAIR_SECONDS = 300
LOGGER = logging.getLogger(__name__)


class PairOptions(Listen):
    remember: bool = False
    project_ids: list[Annotated[str, Field(min_length=1, max_length=256)]] | None = Field(None, min_length=1)


class PairStore:
    """Encrypted local pairing, deliberately outside the model/tool secret namespace."""

    def __init__(self, host):
        self.path = host.root / "mobile-pair.enc"
        self.cipher = host.vault.fernet

    def save(self, link):
        addresses = link.server.bound_sockets()
        # A direct-only client has no discovery service to look up a new port.
        address = next((s for s in addresses if not s.startswith("[")), addresses[0])
        data = encode({"spec": link.spec.model_dump(), "id": link.id, "projects": link.projects,
                       "endpoint": link.server.secret_key().to_bytes().hex(), "address": address,
                       "token": link.token.hex(), "phone": link.paired_endpoint_id}).encode()
        atomic_write(self.path, self.cipher.encrypt(data) if self.cipher else dpapi(data))

    def load(self):
        data = self.path.read_bytes()
        return json.loads(self.cipher.decrypt(data) if self.cipher else dpapi(data, decrypt=True))


class Hello(Configuration):
    type: Literal["hello"]
    version: Literal[4]
    rid: str = Field(pattern="^[0-9a-f]{32}$")


class Request(Configuration):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    op: str = Field(pattern=r"^[a-z][a-z_.]{0,47}$")
    args: dict = Field(default_factory=dict)


def qr_matrix(invitation):
    import qrcode
    qr = qrcode.QRCode(border=4)
    qr.add_data(invitation)
    return ["".join("1" if cell else "0" for cell in row) for row in qr.get_matrix()]


def write(writer, frame):
    writer.write((encode(frame) + "\n").encode())


class Link:
    """One pairing owns its provider sessions even while the phone is offline."""

    def __init__(self, host, spec):
        self.host, self.spec = host, spec
        self.projects = None
        self.id = secrets.token_hex(12)
        self.provider_epoch = secrets.token_hex(12)
        self.name = socket.gethostname() or "OEA"
        self.token = self.code = self.active = self.server = None
        self.providers = self.paired_endpoint_id = None
        self.matrix = self.invitation = None
        self.attempts = self.proving = 0
        self.expiry = self.timeout = None
        self.workers = set()
        self.changed = asyncio.Event()
        self.closing = None

    def notify(self):
        self.changed.set()
        self.changed = asyncio.Event()

    async def start(self, saved=None):
        if saved:
            self.id, self.projects = saved["id"], saved["projects"]
            self.token, self.paired_endpoint_id = bytes.fromhex(saved["token"]), saved["phone"]
            endpoint = await bind(self.spec, bytes.fromhex(saved["endpoint"]), saved["address"])
        else:
            if self.spec.project_ids is not None:
                records = await self.host.store.call(lambda db: rows(db,
                    "SELECT id,created_at FROM projects WHERE id IN (SELECT value FROM json_each(?))",
                    (encode(self.spec.project_ids),)))
                self.projects = {row["id"]: row["created_at"] for row in records}
                require(len(self.projects) == len(self.spec.project_ids), "INVALID_PROJECT", "Refresh the project list")
            self.code = f"{secrets.randbelow(1_000_000):06d}"
            endpoint = await bind(self.spec)
            try:
                self.invitation = invitation(self.spec, endpoint.addr(), self.code)
                self.matrix = qr_matrix(self.invitation)
            except Exception:
                await endpoint.close()
                raise
        self.server = endpoint
        loop = asyncio.get_running_loop()
        # UniFFI path notifications originate on Rust threads. Bind only for this link's lifetime.
        PathUpdates.bind_loop(loop)
        if not saved:
            self.expiry = loop.time() + PAIR_SECONDS
            self.timeout = loop.call_at(self.expiry, self.revoke)
        self.listener = asyncio.create_task(self._listen(endpoint))

    async def _listen(self, endpoint):
        while self.server is endpoint:
            incoming = await endpoint.accept_next()
            if incoming is None or self.server is not endpoint:
                return
            if len(self.workers) >= PAIR_ATTEMPTS + int(self.active is not None):
                await incoming.refuse()
                continue
            worker = asyncio.create_task(self.connected(incoming))
            self.workers.add(worker)
            worker.add_done_callback(self.workers.discard)

    def state(self):
        if self.active and not self.active.is_closing():
            with suppress(iroh.IrohError):
                for path in self.active.connection.paths():
                    if path.is_selected:
                        return "online-relay" if path.is_relay else "online-direct"
            return "online"
        return "pairing" if self.code else "offline"

    def status(self):
        state = self.state()
        result = {"id": self.id, "host": self.name, "relay_mode": self.spec.relay_mode, "version": PROTOCOL,
                  "remember": self.spec.remember, "project_ids": self.spec.project_ids,
                  "state": state, "paired": self.token is not None, "online": state.startswith("online")}
        if self.code:
            result.update(code=self.code, matrix=self.matrix, invitation=self.invitation)
        return result

    def authorized_phase(self, pairing):
        return self.server is not None and (self.token is None) == pairing and (
            not pairing or asyncio.get_running_loop().time() < self.expiry)

    async def authenticate(self, stream, pairing, phone_id):
        hello = Hello.model_validate_json(await stream.readline())
        rid, sid = hello.rid, secrets.token_hex(16)
        if not self.authorized_phase(pairing):
            raise ValueError("Inactive pairing")
        auth = await asyncio.to_thread(ServerAuth, self.code, self.token, rid, sid, str(self.server.id()), phone_id)
        write(stream, {"type": "challenge", "rid": rid, "sid": sid, "challenge": auth.challenge()})
        await stream.drain()
        frame = json.loads(await stream.readline())
        if (not isinstance(frame, dict) or frame.get("type") != "proof"
                or frame.get("sid") != sid or frame.get("rid") != rid or not self.authorized_phase(pairing)):
            raise ValueError("Unexpected proof")
        if pairing:
            # Reserve an attempt before yielding, including when several handshakes race.
            if self.attempts + self.proving >= PAIR_ATTEMPTS:
                raise ValueError("Pairing attempts exhausted")
            self.proving += 1
        try:
            digest = await self._verify(stream, auth, rid, sid, frame, pairing)
        finally:
            if pairing:
                self.proving -= 1
                self.attempts += 1
        if pairing:
            self.token, self.paired_endpoint_id = digest, phone_id
            self.code = self.matrix = self.invitation = None
            self.timeout.cancel()
            if self.spec.remember:
                try:
                    PairStore(self.host).save(self)
                except (OSError, RuntimeFault) as error:
                    self.revoke()
                    raise ValueError("Could not remember phone") from error
        elif not hmac.compare_digest(self.token, digest):
            raise ValueError("Invalid device")

    async def _verify(self, stream, auth, rid, sid, frame, pairing):
        response = await asyncio.to_thread(auth.accept, frame.get("proof"))
        if not self.authorized_phase(pairing):
            raise ValueError("Expired authorization")
        write(stream, {"type": "verified", "rid": rid, "sid": sid, "response": response})
        await stream.drain()
        frame = json.loads(await stream.readline())
        if not isinstance(frame, dict) or frame.get("version") != PROTOCOL:
            raise ValueError("Expected device authentication")
        token = auth.open_device(frame.get("box"))
        if not re.fullmatch("[0-9a-f]{64}", token) or not self.authorized_phase(pairing):
            raise ValueError("Invalid device credential")
        return hashlib.sha256(token.encode()).digest()

    def revoke(self, reply=None, *, shutdown=False):
        if self.server is None:
            return
        if self.timeout:
            self.timeout.cancel()
        if self.spec.remember and not shutdown:
            PairStore(self.host).path.unlink(missing_ok=True)
        endpoint, stream = self.server, self.active
        self.server = self.code = self.token = self.matrix = self.active = None
        self.invitation = self.paired_endpoint_id = None
        self.notify()
        self.closing = asyncio.create_task(self._finish(endpoint, stream, reply, shutdown and self.spec.remember))

    async def _finish(self, endpoint, stream, reply, retained):
        try:
            if stream and not stream.is_closing():
                with suppress(OSError):
                    if not retained:
                        write(stream, reply or {"type": "revoked"})
                    await stream.finish()
            await endpoint.close()
            await self.listener
            if self.providers:
                self.providers.output = None
            await asyncio.gather(*list(self.workers))
            if self.providers:
                await self.providers.detach()
                self.providers = None
        finally:
            iroh.iroh_ffi.uniffi_set_event_loop(None)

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
            if self.projects is not None and request.op not in {"projects", "models"} and not (
                request.op == "watch" and not request.args
            ):
                project_id = request.args.get("project_id")
                require(isinstance(project_id, str) and project_id in self.projects,
                        "PERMISSION_DENIED", "此项目未授权给当前手机。")
                project = await self.host.projects.get(project_id)
                require(project["created_at"] == self.projects[project_id] and self.active is writer,
                        "PERMISSION_DENIED", "项目已更换，请重新配对。")
            if request.op.startswith("provider."):
                if self.providers is None:
                    self.providers = self.host.providers
                    self.providers.output = self.emit
                result = self.host.redact(await self.providers.call(request.op, request.args, limited=self.projects is not None))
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

        workspace = Workspace(self.host, "mobile_" + self.id, event, active, projects=self.projects)
        pending = set()
        try:
            write(writer, {"type": "ready", "version": PROTOCOL, "host": self.name, "chat_controls": True, "image_upload": True,
                           "provider_epoch": self.provider_epoch})
            await writer.drain()
            while active():
                line = await asyncio.wait_for(reader.readline(), timeout=IO_TIMEOUT)
                if not line or not active():
                    return
                if line.strip() == b'{"ping":1}':
                    write(writer, {"type": "pong"})
                    await writer.drain()
                    continue
                request = Request.model_validate_json(line)
                if request.op == "disconnect" and not request.args:
                    self.revoke({"type": "result", "id": request.id, "result": {"stopped": True}})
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

    async def connected(self, incoming):
        connection = stream = watcher = None
        try:
            async with asyncio.timeout(20):
                accepting = await incoming.accept()
                connection = await accepting.connect()
                phone_id = str(connection.remote_id())
                pairing = self.token is None
                if (connection.alpn() != ALPN or not self.authorized_phase(pairing)
                        or not pairing and self.paired_endpoint_id != phone_id):
                    return
                stream = _IrohStream(connection, await connection.accept_bi())
                await self.authenticate(stream, pairing, phone_id)
            if self.active:
                self.active.close()
            self.active = stream
            watcher = connection.watch_paths(PathUpdates(self.notify))
            self.notify()
            await self.serve(stream, stream)
        except (ValueError, RecursionError):
            if stream and not stream.is_closing() and self.server:
                with suppress(OSError):
                    write(stream, {"type": "denied"})
                    await stream.finish()
        except (OSError, iroh.IrohError):
            pass
        finally:
            if self.active is stream and stream is not None:
                self.active = None
                self.notify()
            if self.server and connection:
                connection.close(0, b"")
            if self.token is None and self.attempts >= PAIR_ATTEMPTS:
                self.revoke()
            if watcher:
                await watcher.stop()


class MobileAccess:
    def __init__(self, host):
        self.host, self.link = host, None
        self.lock = asyncio.Lock()
        self.restore_error = False

    async def restore(self):
        async with self.lock:
            store = PairStore(self.host)
            if self.link or not store.path.exists():
                return
            try:
                saved = store.load()
                link = Link(self.host, PairOptions.model_validate(saved["spec"]))
                await link.start(saved)
            except (InvalidToken, OSError, ValueError, RuntimeFault) as error:
                LOGGER.warning("Could not restore mobile pairing (%s)", getattr(error, "code", type(error).__name__))
                self.restore_error = True
                return
            self.link, self.restore_error = link, False

    async def start(self, spec):
        async with self.lock:
            require(not self.link or not self.link.server, "MOBILE_ACTIVE", "Stop the current link first")
            if self.link and self.link.closing:
                await asyncio.shield(self.link.closing)
            require(not self.restore_error, "PAIRING_UNAVAILABLE", "Retry or revoke the saved pairing first")
            link = Link(self.host, spec if isinstance(spec, PairOptions) else PairOptions(**spec.model_dump()))
            await link.start()
            self.link = link
            return link.status()

    async def stop(self, identity=None, *, shutdown=False):
        async with self.lock:
            link = self.link
            if link:
                require(identity in (None, link.id), "LINK_CHANGED", "Refresh the active link")
                link.revoke(shutdown=shutdown)
                await asyncio.shield(link.closing)
                self.link = None
            elif self.restore_error and identity == "saved":
                PairStore(self.host).path.unlink(missing_ok=True)
                self.restore_error = False
