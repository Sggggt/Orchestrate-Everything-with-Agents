"""Two compact control tools connected to an existing OEA host."""

from contextlib import asynccontextmanager
import os

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from oea.interfaces.client import PlatformClient
from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode
from oea.plugins.providers.catalog import metadata_id


def conversation_id(providers, name, meta):
    """Read only a plugin-declared thread field from the native client's tool metadata."""
    if name and meta:
        for spec in providers:
            if name.casefold() in (spec["id"], spec["name"].casefold()):
                fields = meta.model_dump(by_alias=True) if hasattr(meta, "model_dump") else meta
                return metadata_id(spec, fields)
    return None


def create_server(data_dir=None, *, client_factory=None):
    @asynccontextmanager
    async def lifespan(server):
        client = client_factory() if client_factory else PlatformClient.from_data_dir(data_dir)
        async with client:
            yield {"client": client}

    server = FastMCP("oea", instructions="Use one stable consumer_id per conversation. Discover one area/action, then call its shared operation. Read large result references with results.read; do not repeat a write to recover output.",
                     lifespan=lifespan, log_level="WARNING")

    async def call(context, consumer_id, operation, params, *, mention_summary=False):
        try:
            require(0 < len(consumer_id) <= 128, "INVALID_REQUEST", "Use one stable conversation consumer identity")
            client = context.request_context.lifespan_context["client"]
            initialized = context.session.client_params
            name = os.environ.get("OEA_CLIENT_PRODUCT") or (initialized.clientInfo.name if initialized else None)
            tid = conversation_id(getattr(client, "agent_providers", ()), name, getattr(context.request_context, "meta", None))
            route = os.environ.get("OEA_PROJECTED_PROVIDER")
            if route:
                return await client.call("peers.projected_mcp", {"route": route, "operation": operation, "params": params},
                                         consumer_id=consumer_id, agent_name=name, provider_thread_id=tid)
            return await client.call(operation, params, compact=True, consumer_id=consumer_id, agent_name=name,
                                     mention_summary=mention_summary,
                                     **({"provider_thread_id": tid} if tid else {}))
        except RuntimeFault as error:
            raise ToolError(encode({"error": error.as_dict()})) from None

    @server.tool(name="platform_guide", description="Discover one OEA capability area or one exact action schema. Keep the same consumer_id throughout this conversation; independent conversations use distinct IDs.")
    async def platform_guide(consumer_id: str, area: str = "", action: str | None = None, ctx: Context = None) -> dict:
        return await call(ctx, consumer_id, "host.guide", {"area": area, "action": action})

    @server.tool(name="platform_call", description="Call one operation from its discovered schema. Results and errors share SDK/HTTP semantics. Read a result_ref with results.read and JSON Pointer instead of replaying a write.")
    async def platform_call(consumer_id: str, operation: str, params: dict | None = None, ctx: Context = None) -> dict:
        result = await call(ctx, consumer_id, operation, params or {}, mention_summary=True)
        return result if isinstance(result, dict) else {"value": result}

    return server


def run_server(data_dir=None):
    create_server(data_dir).run(transport="stdio")
