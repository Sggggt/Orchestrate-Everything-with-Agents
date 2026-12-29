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
from pydantic import Field

from oea.contracts.configuration import Configuration
from oea.contracts.errors import RuntimeFault, require
from oea.peer.store import allowed_projects, device, project, remember, retire, visible
from oea.storage.persistence import encode
from oea.web.mobile_auth import ServerAuth
from oea.web.mobile_iroh import ALPN, IO_TIMEOUT, Listen, PathUpdates, _IrohStream


PROTOCOL = 4
PAIR_ATTEMPTS = 5
PAIR_SECONDS = 300
LOGGER = logging.getLogger(__name__)


class PairOptions(Listen):
    remember: bool = False
    role: Literal["owner", "peer"] = "owner"
    project_ids: list[Annotated[str, Field(min_length=1, max_length=256)]] | None = Field(None, min_length=1)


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
        self.host.peers.notify(phones=False)
        self.changed.set()
        self.changed = asyncio.Event()

    @classmethod
    def restored(cls, host, row):
        projects = allowed_projects(row)
        spec = PairOptions(relay_mode=row["relay_mode"], relay_urls=json.loads(row["relay_urls_json"]),
                           remember=bool(row["remember"]), role=row["role"], project_ids=list(projects) if projects else None)
        link = cls(host, spec)
        link.projects, link.token = projects, row["inbound_token_digest"]
        link.paired_endpoint_id = row["peer_id"]
        link.server = host.peers.network.endpoint
        link.id = json.loads(row["last_ticket_json"] or "{}").get("link_id", link.id)
        return link

    def expire(self):
        self.revoke(shutdown=True)

    async def refresh_access(self):
        if self.spec.role == "peer":
            self.projects = await self.host.store.call(lambda db: {
                row["id"]: row["created_at"] for row in visible(db, device(db, self.paired_endpoint_id))})
            if self.active and getattr(self, "workspace", None):
                self.workspace.projects = self.projects
                subscription = self.workspace.subscription
                if subscription and subscription.project_id not in self.projects:
                    await self.workspace.call("watch", {})
                await self.emit({"kind": "peer_changed"})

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
            digest = await self._verify(stream, auth, rid, sid, frame, pairing, phone_id)
        finally:
            if pairing:
                self.proving -= 1
                self.attempts += 1
        if pairing:
            self.token, self.paired_endpoint_id = digest, phone_id
            self.code = self.matrix = self.invitation = None
            self.timeout.cancel()
            await self.host.store.call(lambda db: remember(
                db, phone_id, "mobile", self.spec.role, self.label, digest, self.spec.model_dump(),
                ticket={"link_id": self.id}, projects=self.projects if self.spec.role == "owner" else None,
                persistent=self.spec.remember), transaction=True)
            self.host.peers.mobile[phone_id] = self
        elif not hmac.compare_digest(self.token, digest):
            raise ValueError("Invalid device")

    async def _verify(self, stream, auth, rid, sid, frame, pairing, phone_id):
        response = await asyncio.to_thread(auth.accept, frame.get("proof"))
        if not self.authorized_phase(pairing):
            raise ValueError("Expired authorization")
        if pairing:
            self.label = await self.host.peers.approval(self.offer, phone_id, "Android", "mobile")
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
        stream = self.active
        self.server = self.code = self.token = self.matrix = self.active = None
        self.invitation = self.paired_endpoint_id = None
        self.notify()
        self.closing = asyncio.create_task(self._finish(stream, reply, shutdown))

    async def _finish(self, stream, reply, retained):
        if stream and not stream.is_closing():
            with suppress(OSError):
                if not retained:
                    write(stream, reply or {"type": "revoked"})
                await stream.finish()
        if self.providers:
            self.providers.output = None
            await self.providers.detach()
            self.providers = None

    async def scoped(self, request, workspace):
        op, args = request.op, request.args
        peer_id = self.paired_endpoint_id
        peers = self.host.peers
        owner = self.spec.role == "owner"
        if op in {"usage.summary", "usage.settings", "usage.configure"} and owner and self.projects is None:
            return self.host.redact(await self.host.registry.call(op, args, user_initiated=True))
        if op in {"peers.hosted_providers", "peers.provider_decide"}:
            require(owner and self.projects is None and peer_id, "PERMISSION_DENIED", "Device unavailable")
            if op == "peers.hosted_providers":
                require(not args, "INVALID_REQUEST", "Invalid parameters")
                result = await peers.projections.list_for_owner(peer_id)
            else:
                require(set(args) == {"dir_token", "request_id", "allow"} and type(args["allow"]) is bool
                        and all(isinstance(args[k], str) and args[k] for k in ("dir_token", "request_id")),
                        "INVALID_REQUEST", "Invalid decision")
                result = await peers.projections.decide_for_owner(peer_id, **args)
            return self.host.redact(result)
        if op.startswith("inbox."):
            require(owner and peer_id, "PERMISSION_DENIED", "Inbox unavailable")
            if op == "inbox.list":
                require(set(args) <= {"before", "limit", "cursor", "status", "kind", "binding"},
                        "INVALID_REQUEST", "Invalid inbox query")
                return await peers.inbox.page(peer_id, **args)
            if op == "inbox.revoke":
                require(self.projects is None, "PERMISSION_DENIED", "Approval unavailable")
                require(isinstance(args.get("request_id"), str) and type(args.get("expected_revision")) is int,
                        "INVALID_REQUEST", "Invalid grant")
                return await peers.workspace.revoke_for_owner(peer_id, args["request_id"], args["expected_revision"])
            if op in {"inbox.resolve", "inbox.read"}:
                approve = args.get("approve") if op == "inbox.resolve" else None
                require(op == "inbox.read" or type(approve) is bool, "INVALID_REQUEST", "Invalid decision")
                always = args.get("always", False)
                require(type(always) is bool, "INVALID_REQUEST", "Invalid decision")
                return await peers.inbox.decide(peer_id, args["request_id"], approve, always=always,
                                                duration=args.get("duration"), approve_ids=args.get("approve_ids"))
            raise RuntimeFault("PERMISSION_DENIED", "Inbox unavailable")
        if op in {"peers.catalog", "peers.request", "peers.provider_action"}:
            require(owner and self.projects is None, "PERMISSION_DENIED", "Device unavailable")
            if op == "peers.provider_action":
                require(args.get("action") in {"history", "send", "stop", "answer", "children", "child_history", "join", "leave"},
                        "PERMISSION_DENIED", "Action unavailable")
            return await self.host.registry.call(op, args, user_initiated=True)
        if self.projects is not None and op not in {"projects", "models"} and not (op == "watch" and not args):
            pid = args.get("project_id")
            require(isinstance(pid, str) and pid in self.projects, "PERMISSION_DENIED", "项目未授权给当前手机。")
            row = await self.host.store.call(lambda db: project(db, device(db, peer_id), pid))
            require(row["created_at"] == self.projects[pid], "PERMISSION_DENIED", "项目已更换。")
        if op == "usage.summary" and owner and self.projects is not None:
            return self.host.redact(await self.host.registry.call(op, args, user_initiated=True))
        if op == "messages.open_target":
            target = await peers.chat.resolve(None if owner else peer_id, args["project_id"], args["session_id"], args["message_id"])
            if self.projects is not None and target["kind"] == "projected":
                return {"kind": "contact", "name": target["name"]}
            return target
        if not owner:
            if op in {"group.join", "group.leave"}:
                return await peers.chat.change(args["project_id"], args["session_id"], peer_id, op == "group.join")
            if op.startswith("shared."):
                return await self.shared(request, peer_id)
            if op in {"agent.archive", "agent.update"}:
                changes = dict(args)
                revision = changes.pop("revision")
                if op == "agent.archive":
                    operation = "agents.set_archived"
                    params = dict(changes, expected_revision=revision)
                else:
                    operation = "agents.save"
                    changes["id"] = changes.pop("agent_id")
                    params = {"definition": changes, "expected_revision": revision}
                return await peers.server.dispatch(peer_id, operation, params, request.id)
            require(op in {"projects", "sessions", "session.create", "instance.create", "agents", "instances", "members", "chat", "watch", "history",
                           "image.read", "image.upload", "run.send", "run.cancel", "input.reply", "chat.send"},
                    "PERMISSION_DENIED", "Operation unavailable")
        if op.startswith("provider."):
            if self.providers is None:
                self.providers = self.host.providers
                self.providers.output = self.emit
            return self.host.redact(await self.providers.call(op, args, limited=self.projects is not None))
        return await workspace.call(op, args)

    async def shared(self, request, peer_id):
        peers = self.host.peers
        action = request.op.removeprefix("shared.")
        args = request.args.copy()
        pid, sid = args["project_id"], args["session_id"]
        require(action in {"providers", "new", "send", "history", "answer", "stop", "children", "child_history", "join", "leave"},
                "PERMISSION_DENIED", "Operation unavailable")
        def read(db):
            peers.projections.group(db, peer_id, pid, sid, write=action not in {"providers", "history", "children", "child_history"})
            if action == "providers":
                return list(db.execute("""SELECT provider AS provider_id,dir_token,provider AS display_name
                     FROM hosted_provider_projections WHERE owner_peer_id=? AND local_project_id=?
                     AND remote_session_id=? AND state='active'""", (peer_id, pid, sid)))
            if action != "new":
                hosted = peers.projections.hosted(db, peer_id, args["dir_token"], action)
                require(hosted["local_project_id"] == pid and hosted["remote_session_id"] == sid,
                        "NOT_FOUND", "Conversation unavailable")
        conversations = await self.host.store.call(read)
        if action == "providers":
            items = (await peers.directory(peer_id))["providers"]
            allowed = {item["provider_id"] for item in items}
            return {"items": items, "conversations": [r for r in conversations if r["provider_id"] in allowed]}
        if action != "new":
            del args["project_id"], args["session_id"]
        return await peers.projections.dispatch(peer_id, "provider." + action, args, request.id)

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
            result = await self.scoped(request, workspace)
            frame = {"type": "result", "id": request.id, "result": result}
        except RuntimeFault as error:
            frame = {"type": "error", "id": request.id, "code": error.code,
                     "message": self.host.redact(error.safe_message)}
        except (KeyError, TypeError, ValueError):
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
        if self.spec.role == "peer":
            workspace.peer_id = self.paired_endpoint_id
            workspace.consumer_id = "peer_" + self.paired_endpoint_id
        self.workspace = workspace
        pending = set()
        try:
            write(writer, {"type": "ready", "version": PROTOCOL, "host": self.name, "chat_controls": True, "image_upload": True,
                           "provider_epoch": self.provider_epoch, "usage_center": self.spec.role == "owner", "can_manage_inbox": self.spec.role == "owner",
                           "can_approve_provider": self.spec.role == "owner" and self.projects is None,
                           "can_manage_sessions": self.spec.role == "owner",
                           "can_grant_workspace": self.spec.role == "owner" and self.projects is None,
                           "can_use_shared_tools": self.spec.role == "peer",
                           "can_manage_providers": self.spec.role == "owner", "can_select_models": self.spec.role == "owner",
                           "can_proxy_peers": self.spec.role == "owner" and self.projects is None})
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
                    phone_id = self.paired_endpoint_id
                    await self.host.store.call(lambda db: retire(db, phone_id, "revoked"), transaction=True)
                    self.host.peers.mobile.pop(phone_id, None)
                    self.revoke({"type": "result", "id": request.id, "result": {"stopped": True}})
                    await self.closing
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
            if self.workspace is workspace:
                self.workspace = None

    async def connected(self, connection):
        stream = watcher = None
        try:
            async with asyncio.timeout(PAIR_SECONDS + 10 if not self.token else 20):
                phone_id = str(connection.remote_id())
                pairing = self.token is None
                if (connection.alpn() != ALPN or not self.authorized_phase(pairing)
                        or not pairing and self.paired_endpoint_id != phone_id):
                    return
                stream = _IrohStream(connection, await connection.accept_bi())
                await self.authenticate(stream, pairing, phone_id)
            await self.refresh_access()
            if self.active:
                self.active.close()
            self.active = stream
            watcher = connection.watch_paths(PathUpdates(self.notify))
            self.notify()
            await self.serve(stream, stream)
        except (ValueError, RecursionError, RuntimeFault):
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
                self.host.peers.clear_offer(self.offer)
            if watcher:
                await watcher.stop()


class MobileAccess:
    """Protocol 4 browser controls share the host device manager."""

    def __init__(self, host):
        self.peers = host.peers
        self.restore_error = False
        self.current = None

    @property
    def link(self):
        return self.current if self.current and self.current.server else (
            self.peers.inviting_mobile or next(iter(self.peers.mobile.values()), None))

    async def restore(self):
        if not self.peers.network and not self.peers.paused:
            await self.peers.open()

    async def start(self, spec):
        await self.peers.invite(kind="mobile", **spec.model_dump())
        self.current = self.peers.inviting_mobile
        return self.current.status()

    async def stop(self, identity=None, *, shutdown=False):
        if shutdown:
            return
        link = self.link
        if link:
            require(identity in (None, link.id), "LINK_CHANGED", "Refresh the active link")
            if link.paired_endpoint_id:
                await self.peers.update(link.paired_endpoint_id, "revoke")
            else:
                await self.peers.cancel()
