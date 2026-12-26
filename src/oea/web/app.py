"""Authenticated loopback HTTP, durable events and the buildless workbench."""

import hmac
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from pydantic import Field
from pydantic_core import from_json

from oea import __version__
from oea.catalog.service import need
from oea.contracts.configuration import Configuration, PROTOCOL_VERSION
from oea.contracts.errors import RuntimeFault, require
from oea.runtime.host import Host
from oea.workspace.paths import safe_child
from oea.storage.persistence import encode, one
from oea.security.secrets import atomic_write
from oea.security.browser import BrowserLogins


class Call(Configuration):
    protocol_version: str
    operation: str
    params: dict = Field(default_factory=dict)
    request_id: str
    compact: bool = False
    agent_name: str | None = Field(default=None, min_length=1, max_length=80)
    provider_thread_id: str | None = Field(default=None, min_length=1, max_length=256)


def create_app(state_dir=None, *, host=None, allow_commands=False, client_url=None):
    @asynccontextmanager
    async def lifespan(app):
        backend = host or Host(state_dir, allow_commands=allow_commands)
        if host is None:
            await backend.__aenter__()
        else:
            backend.assert_open()
        try:
            app.state.host = backend
            from oea.web.mobile import MobileAccess
            app.state.mobile = MobileAccess(backend)
            token_path = backend.root / "client-token"
            if not token_path.exists():
                atomic_write(token_path, secrets.token_urlsafe(32).encode("utf-8"))
            app.state.token = token_path.read_text(encoding="utf-8").strip()
            app.state.browser_logins = BrowserLogins()
            if client_url:
                atomic_write(backend.root / "client.json", encode({"url": client_url, "protocol_version": PROTOCOL_VERSION}).encode("utf-8"))
            try:
                await app.state.mobile.restore()
                yield
            finally:
                await app.state.mobile.stop(shutdown=True)
        finally:
            if host is None:
                await backend.aclose()

    app = FastAPI(title="Orchestrate Everything with Agents", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    assets = Path(__file__).with_name("static")
    from oea.web import local_ui, oap
    from oea.contracts.applications import OAP_PREFIX, OAP_VERSION
    app.include_router(oap.router())
    app.include_router(local_ui.router())

    def envelope(*, result=None, error=None, request_id=None):
        return {"protocol_version": PROTOCOL_VERSION, "request_id": request_id, **({"error": error} if error else {"result": result})}

    @app.exception_handler(RuntimeFault)
    async def fault(request, error):
        if request.url.path.startswith(OAP_PREFIX + "/"):
            return oap.failure(request, error)
        return JSONResponse(envelope(error=error.as_dict()), status_code=404 if error.code == "NOT_FOUND" else 403 if error.code == "PERMISSION_DENIED" else 400)

    @app.exception_handler(RequestValidationError)
    async def validation(request, error):
        if request.url.path.startswith(OAP_PREFIX + "/"):
            return oap.failure(request, RuntimeFault("INVALID_REQUEST", "Parameters do not match this OAP operation"))
        from fastapi.exception_handlers import request_validation_exception_handler
        return await request_validation_exception_handler(request, error)

    @app.middleware("http")
    async def security(request, call_next):
        application = request.url.path.startswith(OAP_PREFIX + "/")
        if application:
            request.state.request_id = request.headers.get("X-Request-ID") or oap.new_id("request")
        try:
            local = urlsplit("http://" + request.headers.get("host", "")).hostname in {"127.0.0.1", "localhost", "::1"}
        except ValueError:
            local = False
        origin = request.headers.get("origin")
        if not local or origin and origin.rstrip("/") != str(request.base_url).rstrip("/") or request.headers.get("sec-fetch-site") == "cross-site":
            if application:
                return oap.failure(request, RuntimeFault("PERMISSION_DENIED", "Local same-origin access required"))
            return JSONResponse(envelope(error={"code": "PERMISSION_DENIED", "safe_message": "Local same-origin access required"}), status_code=403)
        if request.url.path.startswith("/api/browser-login") and (request.client is None or request.client.host not in {"127.0.0.1", "::1"}):
            return JSONResponse(envelope(error={"code": "PERMISSION_DENIED", "safe_message": "Local browser login required"}), status_code=403)
        if application:
            try:
                require(request.client is not None and request.client.host in {"127.0.0.1", "::1"}, "PERMISSION_DENIED", "OAP requires a local application backend")
                require(len(request.state.request_id) <= 256, "INVALID_REQUEST", "Use a bounded request identity")
                require(request.headers.get("X-OAP-Version", OAP_VERSION) == OAP_VERSION, "PROTOCOL_MISMATCH", "Use an OAP 1.0 client")
                auth = request.headers.get("authorization", "")
                require(auth.startswith("Bearer "), "PERMISSION_DENIED", "Application bearer authentication required")
                identity = await app.state.host.applications.authenticate(auth[7:], metadata=True)
                request.state.app_id = identity["app_id"]
                request.state.credential_revision = identity["credential_revision"]
            except RuntimeFault as error:
                return oap.failure(request, error)
        elif request.url.path.startswith("/api/") and request.url.path != "/api/browser-login/redeem":
            token = getattr(app.state, "token", "")
            provided = request.headers.get("authorization", "").removeprefix("Bearer ") or request.cookies.get("oea-session-" + str(request.url.port or 80), "")
            if not token or not hmac.compare_digest(token.encode("utf-8"), provided.encode("utf-8")):
                return JSONResponse(envelope(error={"code": "PERMISSION_DENIED", "safe_message": "Local client authentication required"}), status_code=401)
            if request.headers.get("X-OEA-Protocol-Version", PROTOCOL_VERSION) != PROTOCOL_VERSION:
                return JSONResponse(envelope(error={"code": "PROTOCOL_MISMATCH", "safe_message": "Use an OEA protocol-9 client"}), status_code=409)
        response = await call_next(request)
        response.headers.update({"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return response

    @app.get("/")
    async def index(request: Request):
        return FileResponse(assets / "index.html")

    @app.post("/api/browser-login")
    async def browser_login():
        return envelope(result=app.state.browser_logins.issue())

    @app.post("/api/browser-login/redeem")
    async def browser_redeem(request: Request):
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            require(len(body) <= 1024, "INVALID_REQUEST", "Use a bounded browser login ticket")
        try:
            value = from_json(body, allow_inf_nan=False)
        except ValueError:
            raise RuntimeFault("INVALID_REQUEST", "Use the browser login request schema") from None
        require(isinstance(value, dict) and set(value) == {"ticket"}, "INVALID_REQUEST", "Supply only the browser login ticket")
        app.state.browser_logins.redeem(value["ticket"])
        response = JSONResponse(envelope(result={"authenticated": True}))
        response.set_cookie("oea-session-" + str(request.url.port or 80), app.state.token, httponly=True, samesite="strict", path="/")
        return response

    app.mount("/assets", StaticFiles(directory=assets, check_dir=False), name="assets")

    @app.get("/api/protocol")
    async def protocol():
        return {"protocol_version": PROTOCOL_VERSION, "version": __version__, "engine": "langgraph",
                "agent_providers": app.state.host.providers.metadata()}

    @app.post("/api/rpc")
    async def rpc(request: Request):
        require(request.headers.get("content-type", "").startswith("application/json"), "INVALID_REQUEST", "Send application/json")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            require(len(body) <= 2 * 1024 * 1024, "PAYLOAD_TOO_LARGE", "Request exceeds its bounded input size")
        try:
            call = Call.model_validate(from_json(body, allow_inf_nan=False))
        except (ValidationError, ValueError):
            return envelope(error={"code": "INVALID_REQUEST", "safe_message": "Use the versioned operation request schema"})
        try:
            require(call.protocol_version == PROTOCOL_VERSION, "PROTOCOL_MISMATCH", "Use the current operation contract")
            consumer = request.headers.get("X-OEA-Consumer-ID", "browser")
            require(0 < len(consumer) <= 128 and 0 < len(call.request_id) <= 256, "INVALID_REQUEST", "Use bounded request and consumer identities")
            value = await app.state.host.registry.call(call.operation, call.params, correlation_id=call.request_id, consumer_id=consumer,
                agent_name=call.agent_name, provider_thread_id=call.provider_thread_id, user_initiated=not bool(request.headers.get("authorization")), connection_id=request.headers.get("X-OEA-Connection-ID"))
            result = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
            encoded = encode(result)
            if call.compact and call.operation != "results.read" and len(encoded.encode("utf-8")) > app.state.host.results.inline_bytes:
                reference = await app.state.host.results.issue(call.operation, call.params, result, consumer, characters=len(encoded))
                if reference is not None:
                    encoded = encode(reference)
            meta = {"protocol_version": PROTOCOL_VERSION, "request_id": call.request_id}
            if (request.headers.get("authorization") and request.headers.get("X-OEA-Mention-Summary") == "1"
                    and call.operation != "peers.projected_mcp"):
                summary = await app.state.host.members.mentions(
                    consumer, request.headers.get("X-OEA-Connection-ID"), call.agent_name, call.provider_thread_id)
                if summary:
                    meta["unread_mentions"] = summary
            header = encode(meta)
            return Response(header[:-1] + ',"result":' + encoded + '}', media_type="application/json")
        except RuntimeFault as error:
            return envelope(error=app.state.host.redact(error.as_dict()), request_id=call.request_id)

    @app.get("/api/events")
    async def events(request: Request, project_id: str | None = None, session_id: str | None = None, run_id: str | None = None, after: int = 0, global_scope: bool = False):
        backend = app.state.host
        if request.headers.get("last-event-id"):
            try:
                after = max(after, int(request.headers["last-event-id"]))
            except ValueError:
                raise RuntimeFault("INVALID_REQUEST", "Use the original durable event position") from None
        if run_id:
            def scope(db):
                run = need(db, "runs", run_id)
                return need(db, "instances", run["instance_id"])["project_id"]
            owner = await backend.store.call(scope)
            require(project_id in {None, owner}, "PERMISSION_DENIED", "Run belongs to another project")
            project_id = owner
        require(not global_scope or project_id is None and session_id is None and run_id is None, "INVALID_REQUEST", "Global events cannot include a business scope")
        require(project_id is not None or global_scope, "INVALID_REQUEST", "Select an owning project or global scope")
        await backend.events_service.list(project_id, session_id=session_id, run_id=run_id, after=after, limit=1)
        async def frames():
            position = after
            if run_id:
                async for frame in backend.events(run_id):
                    if frame["kind"] != "model.delta":
                        while True:
                            page = await backend.events_service.list(project_id, session_id=session_id, run_id=run_id, after=position)
                            for fact in page["items"]:
                                yield "id: " + str(fact["position"]) + "\ndata: " + encode({"kind": "event", "position": fact["position"], "event": fact}) + "\n\n"
                            position = page["position"]
                            if page["cursor"] is None:
                                break
                    yield "data: " + encode(frame) + "\n\n"
            else:
                async for fact in backend.events_service.stream(project_id, session_id=session_id, after=position):
                    yield "id: " + str(fact["position"]) + "\ndata: " + encode({"kind": "event", "position": fact["position"], "event": fact}) + "\n\n"
        return StreamingResponse(frames(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.put("/api/artifact-uploads/{upload_id}/content")
    async def upload_content(upload_id: str, project_id: str, request: Request):
        await app.state.host.access.guard("artifacts.write_upload", {"upload_id": upload_id})
        result = await app.state.host.artifacts.write_upload(upload_id, project_id, request.stream(),
            consumer_id=request.headers.get("X-OEA-Consumer-ID"))
        return envelope(result=result)

    @app.get("/api/artifacts/{artifact_id}/content")
    async def artifact(artifact_id: str, project_id: str, inline: bool = False):
        backend = app.state.host
        await backend.access.guard("artifacts.download", {"artifact_id": artifact_id})
        record = await backend.store.call(lambda db: one(db, "SELECT * FROM artifacts WHERE id=? AND project_id=?", (artifact_id, project_id)))
        require(record is not None, "NOT_FOUND", "Artifact is not in this project")
        path = safe_child(backend.root / "artifacts", record["id"])
        require(path == Path(record["path"]).resolve(), "ARTIFACT_INVALID", "Artifact escaped its managed directory")
        media = record["media_type"]
        preview = inline and (media in {"image/png", "image/jpeg", "image/webp", "text/plain", "text/markdown", "application/json"})
        return FileResponse(path, filename=record["name"], media_type=media if preview else "application/octet-stream",
                            content_disposition_type="inline" if preview else "attachment")

    @app.get("/api/commands/{command_session_id}/{stream}")
    async def command_output(command_session_id: str, stream: str, run_id: str, project_id: str):
        from oea.artifacts.service import file_io
        await app.state.host.access.guard("runs.command_output", {"run_id": run_id})
        path, record = await app.state.host.runs.command_output(run_id, command_session_id, project_id, stream)
        size = path.stat().st_size
        async def chunks():
            remaining = size
            with path.open("rb") as original:
                while remaining:
                    chunk = await file_io(original.read, min(1024 * 1024, remaining))
                    require(chunk, "COMMAND_OUTPUT_CHANGED", "Retained command output became unavailable")
                    remaining -= len(chunk)
                    yield chunk
        return StreamingResponse(chunks(), media_type="application/octet-stream", headers={
            "Content-Length":str(size), "Content-Disposition":f'attachment; filename="{command_session_id}-{stream}.bin"',
            "X-OEA-Source-State":record["state"], "X-OEA-Snapshot-Bytes":str(size)})

    return app
