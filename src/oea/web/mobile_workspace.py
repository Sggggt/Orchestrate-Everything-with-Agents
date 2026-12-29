"""Narrow, user-initiated operations for a paired phone on the local Host."""

import asyncio
import base64
import hashlib
import json
from datetime import datetime
from typing import Annotated

from pydantic import Field, ValidationError

from oea.contracts.configuration import Configuration, MODEL_IMAGE_MAX_BYTES
from oea.contracts.domain import MessageSpec
from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, now_ms, one, rows
from oea.web.mobile_workspace_events import Subscription
from oea.web.mobile_activity import activities, summary


Identity = Annotated[str, Field(min_length=1, max_length=256)]
Key = Annotated[str, Field(pattern="^[0-9a-f]{32}$")]
Recipients = Annotated[list[Identity], Field(max_length=256)]
Text = Annotated[str, Field(min_length=1, max_length=65536)]
PAGE_SIZE = 40
HISTORY_PAGE_SIZE = 100
# Leave room for the envelope, UTF-8 and metadata. Never split a single turn.
PAGE_CHARACTERS = 240_000


def _peer_page_bytes():
    # The desktop stream's byte limit also includes UTF-8, receipts and the response envelope.
    from oea.web.mobile_iroh import REQUEST_LIMIT
    return REQUEST_LIMIT - 1024


class Page(Configuration):
    cursor: int | None = Field(None, ge=0, lt=2**63)


class ProjectPage(Page):
    project_id: Identity


class AgentPage(ProjectPage):
    archived: bool = False


class ArchiveAgent(Configuration):
    project_id: Identity
    agent_id: Identity
    revision: int = Field(gt=0)
    archived: bool


class Session(Configuration):
    project_id: Identity
    session_id: Identity


class ArchiveSession(Session):
    archived: bool


class SessionPage(Session, Page):
    pass


class Watch(Session):
    instance_id: Identity | None = None
    group: bool = False


class Instance(Session):
    instance_id: Identity


class History(Instance, Page):
    pass


class InstanceModel(Instance):
    revision: int = Field(ge=0)
    model_ref: Identity | None


class NewSession(Configuration):
    project_id: Identity
    name: str = Field(min_length=1, max_length=80)
    key: Key


class NewInstance(Session):
    agent_id: Identity
    name: Identity | None = None
    key: Key


class AgentChanges(Configuration):
    project_id: Identity
    agent_id: Identity
    revision: int = Field(gt=0)
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=640)
    enabled: bool | None = None
    model_ref: Identity | None = None


class Message(Session):
    image_ids: list[Identity] = Field(default_factory=list, max_length=4)
    text: str = Field(max_length=65536)
    key: Key
    mentions: Recipients = Field(default_factory=list)
    agent_mentions: Recipients = Field(default_factory=list)
    external_mentions: Recipients = Field(default_factory=list)
    notify_only: bool = False
    reply_to: Identity | None = None


class ImageRead(Session):
    image_id: Identity
    thumbnail: bool = False


class ImageChunk(Session):
    key: Key
    offset: int = Field(ge=0, le=MODEL_IMAGE_MAX_BYTES)
    data: str = Field(min_length=4, max_length=320 * 1024)
    final: bool


class Submit(Instance):
    image_ids: list[Identity] = Field(default_factory=list, max_length=4)
    text: str = Field(max_length=65536)
    key: Key


class Cancel(Instance):
    run_id: Identity


class Reply(Cancel):
    request_id: Identity
    text: Text
    key: Key


REQUESTS = {
    "projects": Page, "models": Page, "agents": AgentPage, "sessions": ProjectPage,
    "session.archive": ArchiveSession, "agent.archive": ArchiveAgent,
    "session.create": NewSession, "agent.update": AgentChanges, "instances": SessionPage,
    "instance.create": NewInstance, "members": SessionPage, "chat": SessionPage,
    "image.read": ImageRead, "image.upload": ImageChunk, "chat.send": Message, "history": History, "run.send": Submit, "run.cancel": Cancel,
    "input.reply": Reply, "watch": Watch, "instance.model": InstanceModel,
}


def fields(value, *names):
    return {key: value[key] for key in names}


def session_view(session):
    return fields(session, "id", "name") | {"archived": bool(session["archived"])}


def agent_view(row):
    definition = row["definition"]
    model = row["model_summary"]["main"]
    return fields(definition, "id", "name", "description", "enabled", "model_ref") | {
        "model_name": model["name"] if model else None, "revision": row["revision"]}


_WAKE_COUNTS = {"WAKE_PENDING": "wake_pending", "WAKE_EXTERNAL": "wake_external",
                "WAKE_UNCONFIRMED": "wake_unconfirmed"}


def _receipt_view(row):
    counts = dict.fromkeys(_WAKE_COUNTS.values(), 0)
    issues = []
    for issue in row["issues"]:
        field = _WAKE_COUNTS.get(issue["reason"])
        if field:
            counts[field] += 1
        detail = fields(issue, "field", "reason")
        if issue["field"] in {"mentions", "external_mentions", "agent_mentions"}:
            detail["target"] = issue["target"]
        if issue.get("code"):
            detail["code"] = issue["code"]
        issues.append(detail)
    deliveries = [{key: item[key] for key in (
        "kind", "instance_id", "member_id", "instance_name", "name", "registration_no", "status",
        "delivered_at", "read_at", "run_id", "work_accepted", "run_state", "run_error_code")
        if item.get(key) is not None} for item in row["deliveries"]]
    queued = sum(item.get("status") == "queued_offline" for item in deliveries)
    return dict(counts, delivered=len(deliveries) - queued, queued_offline=queued,
                read=sum(item.get("read_at") is not None for item in deliveries),
                notify_only=row.get("notify_only", False), deliveries=deliveries, issues=issues)


def message_view(row):
    source = row["source"]
    name = source.get("name") or "Agent"
    if source.get("registration_no"):
        name += f" #{source['registration_no']}"
    return fields(row, "id", "position", "reply_to") | {
        "source_kind": source["kind"],
        **{k: source[k] for k in ("instance_id", "agent_id", "member_id", "registration_no") if source.get(k)},
        **({"provider": source["product"]} if source.get("product") else {}),
        **({"product": source["product"]} if source["kind"] == "external" and source.get("product") else {}),
        **({"image_ids": source["image_ids"]} if source.get("image_ids") else {}),
        **({"peer_id": source["peer_id"], "member_id": source["member_id"]} if source.get("peer_id") else {}),
        "name": name, "user": source["kind"] in {"user", "remote_user"}, "text": row["content"],
        "time": row["created_at"], **_receipt_view(row)}


def issue_text(issue):
    if issue["field"] == "reply_to":
        return "引用的消息不在当前群聊中，已保留正文。"
    if issue["reason"] == "WORK_NOT_ACCEPTED":
        return "通知已送达，未能启动任务。"
    target = {"mentions": "实例", "agent_mentions": "Manager", "external_mentions": "外部成员"}[issue["field"]]
    return f"{target}当前不可用，通知未送达。"


class Workspace:
    def __init__(self, host, consumer_id, emit, active, *, projects=None):
        self.host, self.consumer_id = host, consumer_id
        self.projects = projects
        self.peer_id = None
        self.emit, self.active = emit, active
        self.closed = False
        self.subscription = None
        self.watch_lock = asyncio.Lock()
        self.image = None

    def _authorize(self):
        require(not self.closed and self.active(), "PERMISSION_DENIED", "手机连接已撤销。")

    async def _operation(self, operation, **params):
        self._authorize()
        return await self.host.registry.call(operation, params, consumer_id=self.consumer_id, user_initiated=True, origin_peer_id=self.peer_id)

    def _session(self, db, request, *, write=False):
        self._authorize()
        session = self.host.members.scope(db, request.session_id, request.project_id)
        if self.peer_id:
            from oea.peer.store import device, project, require_host_session
            project(db, device(db, self.peer_id), request.project_id)
            require_host_session(db, request.session_id)
        require(session["archived"] != 2, "SESSION_DELETED", "会话已删除。")
        require(not write or not session["archived"], "SESSION_ARCHIVED", "归档会话仅供查看。")
        return session

    def _board(self, db, request, *, write=False):
        session = self._session(db, request, write=write)
        if self.peer_id:
            self.host.peers.chat.member(db, self.peer_id, request.session_id)
        # Match the desktop composer, never a project board or private inbox.
        board = one(db, "SELECT id FROM boards WHERE project_id=? AND session_id=? "
                    "AND scope='session' ORDER BY rowid LIMIT 1", (request.project_id, request.session_id))
        require(board, "NOT_FOUND", "此会话没有公共群聊。")
        return board["id"], session

    def _instance(self, db, request, *, write=False):
        self._session(db, request, write=write)
        instance = one(db, """SELECT i.id,i.project_id,i.session_id,i.agent_id,i.name,i.role,i.purpose,
            i.active_run_id,i.created_at,i.model_ref,i.model_revision
            FROM instances i JOIN agent_definitions a ON a.id=i.agent_id
            WHERE i.project_id=? AND i.session_id=? AND i.id=? AND i.removed_at IS NULL AND i.purpose='work'
            AND i.workflow_run_id IS NULL AND json_extract(a.config_json,'$.archived_enabled') IS NULL""",
            (request.project_id, request.session_id, request.instance_id))
        require(instance, "PERMISSION_DENIED", "对话不属于当前会话或已移除。")
        if self.peer_id:
            agent = self.host.definitions.get(instance["agent_id"])
            require(agent and not agent.remote_workspace, "NOT_FOUND", "Conversation unavailable")
        return instance

    async def _platform_runs(self, identities):
        # A migrated, mixed instance may have old workflow turns. Check just
        # the run identities on this page, never the instance's whole history.
        if not identities:
            return set()
        saved = await self.host.store.call(lambda db: rows(db, """SELECT id FROM runs
            WHERE id IN (SELECT value FROM json_each(?)) AND workflow_run_id IS NULL
            AND root_workflow_run_id IS NULL""", (encode(list(identities)),)))
        return {row["id"] for row in saved}

    async def call(self, op, args):
        self._authorize()
        schema = REQUESTS.get(op)
        require(schema, "METHOD_NOT_FOUND", "手机端不支持此操作。")
        if op == "watch" and args == {}:
            return await self._watch(None)
        try:
            request = schema.model_validate(args, strict=True)
        except ValidationError:
            raise RuntimeFault("INVALID_REQUEST", "操作参数无效，请检查输入。") from None
        if isinstance(request, (Message, Submit, Reply)):
            require(request.text.strip() or (isinstance(request, (Message, Submit)) and request.image_ids), "INVALID_REQUEST", "请输入消息正文。")
        if self.peer_id and (op in {"members", "chat", "chat.send"} or op == "watch" and request.group):
            await self.host.peers.chat.change(request.project_id, request.session_id, self.peer_id, first_access=True)
        result = await self._dispatch(op, request)
        self._authorize()
        return self.host.redact(result)

    async def _dispatch(self, op, request):
        if op == "watch":
            return await self._watch(request)
        if op == "chat":
            return await self._chat(request)
        if op == "history":
            return await self._history(request)
        if op == "members":
            return await self._members(request)
        if isinstance(request, Page):
            return await self._directory(op, request)
        if op in {"session.create", "instance.create"}:
            return await self._create(op, request)
        if op == "session.archive":
            return session_view(await self._operation("sessions.set_archived", **request.model_dump()))
        if op == "agent.archive":
            if self.projects is not None:
                current = await self._operation("agents.get", agent_id=request.agent_id)
                require(current["definition"]["project_id"] == request.project_id,
                        "PERMISSION_DENIED", "限定项目的配对不能归档或恢复全局 Agent。")
            return await self._operation("agents.set_archived", project_id=request.project_id,
                                         agent_id=request.agent_id, expected_revision=request.revision,
                                         archived=request.archived)
        if op == "agent.update":
            return await self._update(request)
        if op == "instance.model":
            await self.host.store.call(lambda db: self._instance(db, request, write=True))
            row = await self._operation("instances.set_model", project_id=request.project_id,
                                        instance_id=request.instance_id, model_ref=request.model_ref,
                                        expected_revision=request.revision)
            return self._model(row)
        if op == "image.read":
            def read(db):
                self._session(db, request)
                return self.host.artifacts.uploaded_images(
                    db, request.project_id, request.session_id, [request.image_id])[0]
            record = await self.host.store.call(read)
            def encode_image():
                data = self.host.artifacts.read_image(record)
                if request.thumbnail:
                    from io import BytesIO
                    from PIL import Image, ImageOps
                    with Image.open(BytesIO(data)) as image:
                        image.thumbnail((256, 256))
                        target = BytesIO()
                        ImageOps.exif_transpose(image).convert("RGBA").save(target, format="PNG")
                        data = target.getvalue()
                return base64.b64encode(data).decode("ascii")
            return {"data": await asyncio.to_thread(encode_image)}
        if op == "image.upload":
            return await self._upload(request)
        if op == "chat.send":
            return await self._send(request)
        if op == "run.send":
            await self.host.store.call(lambda db: self._instance(db, request, write=True))
            run = await self._operation("runs.submit", spec={"instance_id": request.instance_id,
                "input": request.text or "[图片]", "image_ids": request.image_ids, "idempotency_key": self._key(request)})
            return {"id": run.id, "state": run.state}
        return await self._control(request)

    async def _upload(self, request):
        # A single bounded, connection-local buffer. Never persist partial images.
        from oea.workspace.media import image_bytes
        key = request.project_id, request.session_id, request.key
        if not request.offset:
            await self.host.store.call(lambda db: self._session(db, request, write=True))
            self.image = key, bytearray()
        require(self.image and self.image[0] == key and request.offset == len(self.image[1]),
                "INVALID_REQUEST", "图片分块已过期，请重新选择图片。")
        raw = self.image[1]
        try:
            chunk = base64.b64decode(request.data, validate=True)
        except ValueError:
            raise RuntimeFault("IMAGE_INVALID", "图片分块格式无效。") from None
        require(len(raw) + len(chunk) <= MODEL_IMAGE_MAX_BYTES, "IMAGE_TOO_LARGE", "单张图片不能超过 5 MiB。")
        raw.extend(chunk)
        if not request.final:
            return {"offset": len(raw)}
        self.image = None
        mime, digest = await asyncio.to_thread(image_bytes, raw)
        await self.host.store.call(lambda db: self._session(db, request, write=True))
        receipt = await self._operation("artifacts.begin_upload", project_id=request.project_id,
            session_id=request.session_id, name=f"image-{digest[:12]}.{mime.split('/')[1]}",
            bytes=len(raw), sha256=digest, idempotency_key=self._key(request))
        if receipt["state"] != "completed":
            async def chunks():
                yield bytes(raw)
            self._authorize()
            receipt = await self.host.artifacts.write_upload(receipt["id"], request.project_id, chunks(),
                                                              consumer_id=self.consumer_id)
        return {"id": receipt["id"], "offset": len(raw)}

    def _key(self, request):
        return f"mobile:{self.consumer_id}:{request.key}"

    async def _directory(self, op, request):
        params = {"cursor": request.cursor or 0, "limit": PAGE_SIZE}
        if op == "projects" and self.projects is not None:
            items = await self.host.store.call(lambda db: rows(db,
                """SELECT p.id,p.name,p.rowid AS position FROM projects p JOIN json_each(?) s
                   ON p.id=s.key AND p.created_at=s.value WHERE p.rowid>? ORDER BY p.rowid LIMIT ?""",
                (encode(self.projects), params["cursor"], PAGE_SIZE + 1)))
            return {"items": [fields(row, "id", "name") for row in items[:PAGE_SIZE]],
                    "cursor": items[PAGE_SIZE - 1]["position"] if len(items) > PAGE_SIZE else None}
        if op == "agents":
            params["archived"] = request.archived
        if op == "instances":
            await self.host.store.call(lambda db: self._session(db, request))
            params["session_id"] = request.session_id
        elif op in {"agents", "sessions"}:
            params["project_id"] = request.project_id
        page = await self._operation(op + ".list", **params)
        if self.peer_id and op == "sessions":
            hidden = await self.host.store.call(lambda db: {row["session_id"] for row in rows(db,
                """SELECT i.session_id FROM remote_agent_rooms r JOIN instances i ON i.id=r.instance_id
                   WHERE i.project_id=? AND i.session_id IN (SELECT value FROM json_each(?))""",
                (request.project_id, encode([r["id"] for r in page["items"]])))})
            page["items"] = [row for row in page["items"] if row["id"] not in hidden]
        if op == "instances":
            visible = await self._platform_runs({row["active_run_id"] for row in page["items"] if row["active_run_id"]})
        items = []
        remaining = _peer_page_bytes() if self.peer_id and op == "agents" else None
        for row in page["items"]:
            if op == "agents":
                if self.peer_id and row["definition"].get("remote_workspace"):
                    continue
                item = agent_view(row)
                if self.peer_id and row["definition"]["project_id"] == request.project_id:
                    item["instructions"] = {"system": row["definition"].get("instructions", {}).get("system", "")}
                if request.archived:
                    item["archived"] = True
                if row["definition"]["project_id"] is None:
                    item["global_agent"] = True
                    item["read_only"] = self.projects is not None
                if remaining is not None:
                    remaining -= len(encode(item).encode()) + 1
                    if items and remaining < 0:
                        page["cursor"] = previous
                        break
                    previous = row["position"]
            elif op == "sessions":
                item = session_view(row)
            elif op == "instances":
                if self.peer_id and (agent := self.host.definitions.get(row["agent_id"])) and agent.remote_workspace:
                    continue
                item = fields(row, "id", "name", "agent_id", "role")
                if row["active_run_id"] in visible:
                    item["active_run_id"] = row["active_run_id"]
                item["model_ref"] = (row["model_summary"] or {}).get("id")
                item["model_name"] = (row["model_summary"] or {}).get("name")
            else:
                item = fields(row, "id", "name")
            items.append(item)
        return {"items": items, "cursor": page["cursor"]}

    async def _create(self, op, request):
        # Use the catalog's intent store and create in the same transaction.
        # Even an unnamed instance must have one identity across reconnects.
        owner = (request.project_id, self.consumer_id, f"mobile:{op}:{request.key}")
        fingerprint = hashlib.sha256(encode(request).encode()).hexdigest()

        def accept(db):
            self._authorize()
            if self.peer_id:
                from oea.peer.store import device, project
                project(db, device(db, self.peer_id), request.project_id)
            if isinstance(request, NewInstance):
                self._session(db, request, write=True)
                if self.peer_id:
                    agent = self.host.definitions.get(request.agent_id)
                    require(agent and not agent.remote_workspace, "NOT_FOUND", "Agent unavailable")
            prior = one(db, "SELECT input_hash,result_json FROM plugin_intents "
                        "WHERE project_id=? AND consumer_id=? AND idempotency_key=?", owner)
            if prior:
                require(prior["input_hash"] == fingerprint, "IDEMPOTENCY_CONFLICT", "同一请求的参数已改变。")
                return json.loads(prior["result_json"])
            if isinstance(request, NewSession):
                saved = self.host.sessions._create(db, request.project_id, request.name)
                result = fields(saved, "id", "name")
            else:
                name = request.name or f"对话 · {datetime.now():%Y-%m-%d %H:%M} · {request.key[:8]}"
                saved = self.host.instances._create(db, request.session_id, request.agent_id, name=name)
                result = fields(saved, "id", "name", "agent_id")
            db.execute("INSERT INTO plugin_intents VALUES(?,?,?,?,?,?)", (*owner, fingerprint, encode(result), now_ms()))
            return result

        result = await self.host.store.call(accept, transaction=True)
        self.host.notify()
        return result

    async def _update(self, request):
        changes = request.model_dump(exclude_unset=True, exclude={"project_id", "agent_id", "revision"})
        require(changes and all(v is not None or k == "model_ref" for k, v in changes.items()),
                "INVALID_REQUEST", "请选择要修改的设置。")
        if "name" in changes:
            changes["name"] = changes["name"].strip()
            require(changes["name"], "INVALID_REQUEST", "请输入 Agent 名称。")
        saved = await self._operation("agents.get", agent_id=request.agent_id)
        definition = saved["definition"]
        require(definition["project_id"] in {None, request.project_id} and not definition["removed"],
                "PERMISSION_DENIED", "当前项目中没有此 Agent。")
        if definition["project_id"] is None:
            require(self.projects is None, "PERMISSION_DENIED", "限定项目的配对不能修改全局 Agent。")
            await self._operation("projects.get", project_id=request.project_id)
        require(saved["revision"] == request.revision, "REVISION_CONFLICT", "设置已改变，请刷新后再修改。")
        if changes.get("model_ref"):
            changes["model_ref"] = self.host.model_profiles.lookup(changes["model_ref"])["id"]
        updated = await self._operation("agents.save", definition=definition | changes, expected_revision=request.revision)
        return agent_view(updated)

    async def _members(self, request):
        session = await self.host.store.call(lambda db: self._session(db, request))
        shared = {}
        if self.peer_id:
            member = await self.host.store.call(lambda db: self.host.peers.chat.member(db, self.peer_id, request.session_id))
            shared["self_id"] = member["id"]
        # Even cursors continue the instance directory. Odd cursors continue
        # the external member directory without loading either list in full.
        position, external = divmod(request.cursor or 0, 2)
        items = []
        if not external:
            page = await self._operation("instances.list", session_id=request.session_id, cursor=position, limit=PAGE_SIZE)
            for row in page["items"]:
                definition = self.host.definitions.get(row["agent_id"])
                if not definition or self.peer_id and definition.remote_workspace:
                    continue
                manager = row["role"] == "manager"
                if manager and (session["mode"] != "collaborative" or not definition.manager):
                    continue
                items.append({"kind": "manager" if manager else "instance",
                    "id": row["agent_id"] if manager else row["id"],
                    "name": definition.name if manager else f"{definition.name} · {row['name']}",
                    "available": definition.enabled and not session["archived"]})
            if page["cursor"] is not None:
                return {**shared, "items": items, "cursor": page["cursor"] * 2}
            position = 0
        page = await self._operation("members.list", project_id=request.project_id, session_id=request.session_id,
                                     cursor=position, limit=PAGE_SIZE)
        for row in page["items"]:
            if row.get("peer_id"):
                items.append(dict(row, available=row["logged_in"] and not session["archived"]))
                continue
            items.append({"kind": "external", "id": row["id"], "name": f"{row['name']} #{row['registration_no']}",
                          "provider": row.get("provider"),
                          "available": row["can_notify"] and row["logged_in"] and not session["archived"]})
        return {**shared, "items": items, "cursor": page["cursor"] * 2 + 1 if page["cursor"] is not None else None}

    async def _chat(self, request):
        def read(db):
            board_id, _ = self._board(db, request)
            return self.host.messages.page(db, board_id, project_id=request.project_id,
                                           before=request.cursor or None, order="desc", limit=HISTORY_PAGE_SIZE)
        page = await self.host.store.call(read, transaction="read")
        items, size = [], 0
        remaining = _peer_page_bytes() if self.peer_id else None
        for row in page["items"]:
            if row["root_workflow_run_id"]:
                continue
            item = message_view(row)
            size += len(row["content"])
            if remaining is not None:
                remaining -= len(encode(item).encode()) + 1
            if items and (size > PAGE_CHARACTERS or remaining is not None and remaining < 0):
                page["cursor"] = items[-1]["position"]
                break
            items.append(item)
        return {"items": items[::-1], "cursor": page["cursor"]}

    async def _send(self, request):
        board_id, _ = await self.host.store.call(lambda db: self._board(db, request, write=True))
        spec = MessageSpec(board_id=board_id, content=request.text or "[图片]", image_ids=request.image_ids, idempotency_key=self._key(request),
            mentions=request.mentions, agent_mentions=request.agent_mentions, external_mentions=request.external_mentions,
            reply_to=request.reply_to, notify_only=request.notify_only)
        if self.peer_id:
            receipt = await self.host.peers.chat.send_as(self.peer_id, None, spec)
        else:
            receipt = await self.host.messages.send_public(spec, lambda db: self._session(db, request, write=True))
        projected = _receipt_view(receipt)
        # Keep the short send notices understood by existing mobile clients.
        projected["receipt_issues"] = projected.pop("issues")
        if self.peer_id:
            projected["diagnostics"] = [issue["reason"] for issue in receipt["issues"]]
        return {"id": receipt["id"], **projected,
                "issues": [issue_text(issue) for issue in receipt["issues"] if issue["reason"] not in _WAKE_COUNTS]}

    def _current_run(self, db, instance):
        active = instance["active_run_id"]
        query = """SELECT id,state,error_json,wait_json,cancel_requested_at FROM runs
            WHERE instance_id=? AND workflow_run_id IS NULL AND root_workflow_run_id IS NULL"""
        run = (one(db, query + " AND id=?", (instance["id"], active)) if active else
               one(db, query + " ORDER BY rowid DESC LIMIT 1", (instance["id"],)))
        if not run:
            return None
        result = fields(run, "id", "state")
        if run["error_json"]:
            error = json.loads(run["error_json"])
            result["error"] = error.get("safe_message") or error.get("code") or "任务未完成。"
        if run["state"] == "waiting" and not run["cancel_requested_at"]:
            wait = json.loads(run["wait_json"] or "{}")
            question = one(db, "SELECT id,prompt FROM input_requests WHERE id=? AND run_id=? "
                           "AND mode='human' AND state='pending'", (wait.get("request_id"), run["id"]))
            if question:
                result.update(request_id=question["id"], prompt=question["prompt"])
        return result

    def _model(self, instance):
        summary = instance["model_summary"] or {}
        window = None
        if summary:
            profile = self.host.model_profiles.lookup(summary["id"], available=False)
            window = json.loads(profile["config_json"]).get("context_window_tokens")
        return {"model_ref": instance["model_ref"], "model_name": summary.get("name"),
                "revision": instance["model_revision"], "editable": instance["role"] == "main",
                "window": window}

    async def _history(self, request):
        def snapshot(db):
            instance = self._instance(db, request)
            return instance, self._current_run(db, instance)
        instance, run = await self.host.store.call(snapshot)
        scope = {"project_id": request.project_id, "instance_id": request.instance_id}
        page = await self._operation("instances.history", **scope, before=request.cursor or None,
                                     limit=HISTORY_PAGE_SIZE, message_page=True, include_usage=not self.peer_id and not request.cursor)
        visible = await self._platform_runs({row["run_id"] for row in page["items"]})
        result = {"run": run, "cursor": page["cursor"]}
        if not request.cursor:
            result.update(model=self._model(self.host.instances.view(instance)), context_usage=page["context_usage"])
            if not self.peer_id and "usage_summary" in page:
                result["usage_summary"] = page["usage_summary"]
        size = 0
        if not request.cursor and run and run["state"] == "running":
            stream = self.host.models.streams.read(run["id"], None, None, None)
            if stream and all(entry["action_id"] != stream["action_id"] for entry in page["items"]):
                result.update(live=stream["text"], sequence=stream["sequence"], attempt_id=stream["attempt_id"])
                size = len(stream["text"])
        items = []
        included = set()
        since = None
        remaining = _peer_page_bytes() - len(encode(result).encode()) if self.peer_id else None
        for row in page["items"]:
            source = row["source"] or {}
            if row["run_id"] not in visible or source.get("kind") == "architecture":
                continue
            size += row["characters"] or 0
            if items and size > PAGE_CHARACTERS:
                result["cursor"] = position
                break
            if not row["characters"]:
                position, since = row["position"], row["created_at"]
                included.add(row["run_id"])
                continue
            parts, offset = [row["text"]], row["next_offset"]
            while offset is not None:
                piece = await self._operation("instances.message", **scope, entry_id=row["id"], offset=offset)
                parts.append(piece["text"])
                offset = piece["next_offset"]
            role, text = row["role"], "".join(parts)
            if role == "user" and source.get("kind") != "user":
                role, text = "system", f"{source.get('name') or '协作输入'}\n{text}"
            item = {"id": row["id"], "role": role, "text": text, "time": row["created_at"],
                    **({"image_ids": source["image_ids"]} if source.get("image_ids") else {})}
            if remaining is not None:
                remaining -= len(encode(item).encode()) + 1
                if items and remaining < 0:
                    result["cursor"] = position
                    break
            position, since = row["position"], row["created_at"]
            included.add(row["run_id"])
            items.append(item)
        items.reverse()
        if included:
            def read(db):
                bound = one(db, "SELECT created_at FROM conversation WHERE position=? AND instance_id=?",
                            (request.cursor, request.instance_id)) if request.cursor else None
                return activities(db, self.host, included, since=since, before=bound["created_at"] if bound else None)
            items.extend(await self.host.store.call(read))
            items.sort(key=lambda item: item["time"])
        if result.get("attempt_id"):
            parts = self.host.models.public_summaries.get(stream["attempt_id"])
            if parts:
                items.append(summary(stream["action_id"], "".join(parts), "running", len(parts)))
        return result | {"items": items}

    async def _control(self, request):
        def check(db):
            self._instance(db, request, write=True)
            run = one(db, "SELECT state FROM runs WHERE id=? AND instance_id=? AND workflow_run_id IS NULL "
                      "AND root_workflow_run_id IS NULL", (request.run_id, request.instance_id))
            require(run, "PERMISSION_DENIED", "任务不属于当前对话。")
            if isinstance(request, Reply):
                question = one(db, "SELECT 1 FROM input_requests WHERE id=? AND project_id=? AND session_id=? "
                    "AND instance_id=? AND run_id=? AND workflow_run_id IS NULL AND mode='human'",
                    (request.request_id, request.project_id, request.session_id, request.instance_id, request.run_id))
                require(question, "PERMISSION_DENIED", "当前任务没有向你提出此问题。")
            return run["state"]
        state = await self.host.store.call(check)
        if isinstance(request, Reply):
            await self._operation("inputs.reply", request_id=request.request_id, input=request.text,
                                  project_id=request.project_id, idempotency_key=self._key(request))
            run = await self._operation("runs.get", run_id=request.run_id)
        elif state in {"completed", "failed", "cancelled"}:
            return {"id": request.run_id, "state": state}
        else:
            run = await self._operation("runs.cancel", run_id=request.run_id)
        return fields(run, "id", "state")

    async def _watch(self, request):
        async with self.watch_lock:
            if request:
                def snapshot(db):
                    if not self.peer_id or request.group and not request.instance_id:
                        board, session = self._board(db, request)
                    else:
                        board, session = None, self._session(db, request)
                    run = self._current_run(db, self._instance(db, request)) if request.instance_id else None
                    cursor = one(db, "SELECT COALESCE(MAX(position),0) AS pos FROM events")["pos"]
                    return session_view(session), (board, run, cursor)
                session, initial = await self.host.store.call(snapshot, transaction="read")
            if self.subscription:
                await self.subscription.close()
                self.subscription = None
            if request:
                self._authorize()
                self.subscription = Subscription(self.host, self.emit, self.active, request, *initial,
                                                 message_view=message_view)
                return {"session": session}
        return {}

    async def close(self):
        self.closed = True
        self.image = None
        await self._watch(None)
