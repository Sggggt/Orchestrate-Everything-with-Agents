"""Thin HTTP adapter for local desktop workbench helpers."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import Field, ValidationError
from pydantic_core import from_json

from oea.contracts.configuration import Configuration, PROTOCOL_VERSION
from oea.contracts.errors import RuntimeFault, require
from oea.interfaces.clients import install_integration
from oea.plugins.providers.catalog import CLIENTS
from oea.mcp import clients as mcp_clients
from oea.web.desktop import pick_local_path, reveal_local_path


def _envelope(result):
    return {"protocol_version": PROTOCOL_VERSION, "result": result}


async def _json_body(request: Request, model, *, max_bytes: int = 1024 * 1024):
    require(request.headers.get("content-type", "").startswith("application/json"), "INVALID_REQUEST", "Send application/json")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        require(len(raw) <= max_bytes, "PAYLOAD_TOO_LARGE", "Request body is too large")
    try:
        return model.model_validate(from_json(raw, allow_inf_nan=False))
    except (ValidationError, ValueError):
        raise RuntimeFault("INVALID_REQUEST", "Parameters do not match this workbench helper") from None


class ConversationRequest(Configuration):
    op: str
    args: dict


class PickRequest(Configuration):
    mode: str = Field(pattern=r"^(file|folder|save)$")
    category: str = Field(default="general", min_length=1, max_length=64)
    title: str = Field(default="", max_length=120)
    initial_dir: str | None = Field(default=None, max_length=1024)
    filters: list[tuple[str, str]] = Field(default_factory=list, max_length=12)
    default_name: str = Field(default="", max_length=200)


class PathRequest(Configuration):
    path: str = Field(min_length=1, max_length=2048)


class PluginInspectRequest(Configuration):
    source: str = Field(min_length=1, max_length=2048)
    fetch: bool = False


class CatalogInspectRequest(Configuration):
    source: str = Field(min_length=1, max_length=2048)


class ExportZipRequest(Configuration):
    path: str = Field(min_length=1, max_length=2048)
    save_to: str | None = Field(default=None, max_length=2048)


class ClientCandidatesRequest(Configuration):
    config_path: str = Field(min_length=1, max_length=2048)
    format: str = Field(default="auto", pattern=mcp_clients.IMPORT_FORMAT)
    cursor: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


class ImportClientRequest(Configuration):
    config_path: str = Field(min_length=1, max_length=2048)
    format: str = Field(default="auto", pattern=mcp_clients.IMPORT_FORMAT)
    server_names: list[str] = Field(min_length=1, max_length=32)


class ClientInstallRequest(Configuration):
    client: str = Field(min_length=1, max_length=54)
    replace: bool = False


class FetchModelsRequest(Configuration):
    protocol: str = Field(default="openai", pattern=r"^(openai|anthropic)$")
    base_url: str = Field(min_length=1, max_length=1024)
    api_key: str | None = Field(default=None, max_length=16384)
    model_ref: str | None = Field(default=None, max_length=128)


class WriteAppConfigRequest(Configuration):
    target_path: str = Field(min_length=1, max_length=2048)
    config: dict


def router():
    api = APIRouter(prefix="/api/ui")
    pick_lock = asyncio.Lock()

    @api.post("/conversation")
    async def conversation(request: Request):
        command = await _json_body(request, ConversationRequest)
        host = request.app.state.host
        return _envelope(host.redact(await host.providers.call(command.op, command.args, desktop=True)))

    @api.get("/conversation/logo/{provider}")
    async def conversation_logo(request: Request, provider: str, revision: int):
        data = await request.app.state.host.providers.logo(provider, revision)
        return Response(data, media_type="image/png")

    @api.get("/conversation/events")
    async def conversation_events(request: Request, project_id: str, session_id: str, provider: str, thread_id: str):
        from oea.collaboration.providers import Selection
        providers = request.app.state.host.providers
        spec = Selection(project_id=project_id, session_id=session_id, provider=provider, thread_id=thread_id)
        route = await providers.host.store.call(lambda db: providers.lookup(db, spec, thread_id))
        key = project_id, provider, thread_id

        async def changes():
            signal = asyncio.Event()
            listeners = providers.listeners.setdefault(key, set())
            listeners.add(signal)
            login = providers.login_listeners.setdefault(route["member_id"], set())
            login.add(signal)
            try:
                signal.set()
                while not providers.closed:
                    await signal.wait()
                    signal.clear()
                    yield "data: changed\n\n"
                    await asyncio.sleep(0.25)
            finally:
                login.remove(signal)
                if not login:
                    providers.login_listeners.pop(route["member_id"], None)
                listeners.remove(signal)
                if not listeners:
                    providers.listeners.pop(key, None)
        return StreamingResponse(changes(), media_type="text/event-stream")

    @api.get("/peer-events")
    async def peer_events(request: Request):
        host = request.app.state.host
        async def changes():
            while not host.closing:
                signal = host.peers.changed
                yield "data: changed\n\n"
                await signal.wait()
        return StreamingResponse(changes(), media_type="text/event-stream")

    @api.get("/mobile/clients")
    async def local_clients(request: Request):
        page = await asyncio.to_thread(request.app.state.host.providers.available, True)
        return _envelope([item["name"] for item in page["items"] if item["available"]])

    @api.get("/mobile")
    async def mobile_status(request: Request):
        link = request.app.state.mobile.link
        if link and link.server:
            return _envelope(link.status())
        if request.app.state.mobile.restore_error:
            return _envelope({"restore_error": True})
        return _envelope({})

    @api.post("/mobile/restore")
    async def mobile_restore(request: Request):
        await request.app.state.mobile.restore()
        return await mobile_status(request)

    @api.post("/mobile")
    async def mobile_start(request: Request):
        from oea.web.mobile import PairOptions
        spec = await _json_body(request, PairOptions, max_bytes=65536)
        return _envelope(await request.app.state.mobile.start(spec))

    @api.delete("/mobile/{identity}")
    async def mobile_stop(request: Request, identity: str):
        await request.app.state.mobile.stop(identity)
        return _envelope({"stopped": True})

    @api.get("/mobile/{identity}/events")
    async def mobile_events(request: Request, identity: str):
        link = request.app.state.mobile.link
        async def states():
            while link and link.id == identity and link.server:
                changed = link.changed
                yield f"data: {link.state()}\n\n"
                await changed.wait()
            yield "data: closed\n\n"
        return StreamingResponse(states(), media_type="text/event-stream")

    def _picker_dirs(request: Request) -> dict[str, str]:
        store = getattr(request.app.state, "picker_dirs", None)
        if store is None:
            store = {}
            request.app.state.picker_dirs = store
        return store

    @api.post("/pick")
    async def pick(request: Request):
        params = await _json_body(request, PickRequest)
        dirs = _picker_dirs(request)
        initial = params.initial_dir or dirs.get(params.category)
        async with pick_lock:
            chosen = await asyncio.to_thread(
                pick_local_path,
                params.mode,
                title=params.title,
                initial_dir=initial,
                filters=params.filters,
                default_name=params.default_name,
            )
        if chosen is None:
            return _envelope({"cancelled": True, "path": None})
        remembered = Path(chosen)
        dirs[params.category] = str(remembered if params.mode == "folder" else remembered.parent)
        return _envelope({"cancelled": False, "path": chosen, "directory": dirs[params.category]})

    @api.post("/reveal")
    async def reveal(request: Request):
        params = await _json_body(request, PathRequest)
        opened = await asyncio.to_thread(reveal_local_path, params.path)
        return _envelope({"opened": True, "path": opened})

    @api.get("/clients")
    async def client_integrations():
        return _envelope({"items": [{"id": key, "name": value.name} for key, value in CLIENTS.items()]})

    @api.post("/clients/install")
    async def install_client(request: Request):
        params = await _json_body(request, ClientInstallRequest)
        require(params.client in CLIENTS, "INVALID_REQUEST", "Unknown client integration")
        result = await asyncio.to_thread(install_integration, params.client,
                                         data_dir=request.app.state.host.root, replace=params.replace)
        return _envelope(result)

    @api.post("/plugins/upload")
    async def upload_plugin_zip(request: Request, filename: str = "plugin.zip"):
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            require(len(data) <= 50 * 1024 * 1024, "PAYLOAD_TOO_LARGE", "Plugin ZIP exceeds 50 MiB")
        return _envelope(await request.app.state.host.plugins.stage_zip_upload(filename, bytes(data)))

    @api.post("/plugins/inspect")
    async def inspect_plugin(request: Request):
        params = await _json_body(request, PluginInspectRequest)
        return _envelope(await request.app.state.host.plugins.inspect_source(params.source, fetch=params.fetch))

    @api.post("/plugins/inspect-catalog")
    async def inspect_catalog(request: Request):
        params = await _json_body(request, CatalogInspectRequest)
        return _envelope(await request.app.state.host.plugins.inspect_catalog(params.source))

    @api.post("/plugins/export-zip")
    async def export_plugin_zip(request: Request):
        params = await _json_body(request, ExportZipRequest)
        result = await request.app.state.host.plugins.export_zip(params.path, save_to=params.save_to)
        if params.save_to:
            return _envelope(result)
        return Response(
            result["bytes"],
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{result["filename"]}"'},
        )

    @api.get("/mcp/detect-clients")
    async def detect_clients():
        return _envelope({"items": await asyncio.to_thread(mcp_clients.detect_clients)})

    @api.post("/mcp/client-candidates")
    async def client_candidates(request: Request):
        params = await _json_body(request, ClientCandidatesRequest)
        return _envelope(await mcp_clients.client_candidates(
            request.app.state.host, Path(params.config_path), format=params.format, cursor=params.cursor, limit=params.limit,
        ))

    @api.post("/mcp/import-client")
    async def import_client(request: Request):
        params = await _json_body(request, ImportClientRequest)
        return _envelope(await mcp_clients.import_client(
            request.app.state.host, Path(params.config_path), tuple(params.server_names), format=params.format,
        ))

    @api.post("/mcp/inspect-local")
    async def inspect_local_mcp(request: Request):
        params = await _json_body(request, PathRequest)
        return _envelope(await mcp_clients.inspect_local(request.app.state.host, Path(params.path)))

    @api.post("/skills/inspect-local")
    async def inspect_local_skill(request: Request):
        params = await _json_body(request, PathRequest)
        return _envelope(await request.app.state.host.skills.inspect_local(Path(params.path)))

    @api.post("/models/fetch")
    async def fetch_models(request: Request):
        params = await _json_body(request, FetchModelsRequest)
        return _envelope(await request.app.state.host.model_profiles.fetch_remote_models(
            params.protocol, params.base_url, api_key=params.api_key, model_ref=params.model_ref,
        ))

    @api.get("/applications/{app_id}/status")
    async def application_status(app_id: str, request: Request):
        return _envelope(await request.app.state.host.applications.onboarding_status(app_id, base_url=str(request.base_url)))

    @api.post("/applications/write-config")
    async def write_application_config(request: Request):
        params = await _json_body(request, WriteAppConfigRequest)
        return _envelope(await request.app.state.host.applications.write_connection_config(params.target_path, params.config))

    return api
