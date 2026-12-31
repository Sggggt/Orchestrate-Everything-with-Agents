"""Session-scoped MCP launch and business forms for installed provider adapters."""

import os
from pathlib import Path
import sys


def mcp_server(provider_id, *, workspace=False):
    """ACP stdio declaration. Never put the Host's management credential into the CLI environment."""
    return {"name": "project" if workspace else "oea_chat", "command": sys.executable,
            "args": ["-I", "-B", str(Path(__file__).resolve()), provider_id] + (["--workspace"] if workspace else []),
            "env": [{"name": key, "value": os.environ[key]}
                    for key in ("OEA_PROJECTED_PROVIDER", "OEA_PROJECTED_DATA_DIR")]}


def business_form(request, params):
    """Only session-level ACP form elicitation can carry a projected business question."""
    from oea.plugins.providers.prompts import Prompt
    if (params.get("mode") != "form" or not params.get("message")
            or set(params) - {"sessionId", "mode", "message", "requestedSchema"}):
        return None
    schema = params["requestedSchema"]
    if schema.get("type") != "object" or not schema.get("properties"):
        return None
    questions = []
    for name, field in schema["properties"].items():
        if (field.get("type") not in {"string", "number", "integer", "boolean"}
                or set(field) - {"type", "title", "description", "enum", "oneOf", "minimum", "maximum",
                                 "minLength", "maxLength", "default"}
                or not isinstance(name, str) or not name):
            return None
        options = field.get("enum") or (["true", "false"] if field["type"] == "boolean" else [])
        choices = [{"id": value, "name": value} for value in options]
        if "oneOf" in field:
            choices = [{"id": v["const"], "name": v.get("title") or v["const"]} for v in field["oneOf"]]
        if any(not isinstance(c["id"], str) or not isinstance(c["name"], str) for c in choices):
            return None
        questions.append({"id": name, "label": field.get("title") or field.get("description") or name,
                          "required": name in schema.get("required", ()), "choices": choices, "secret": False})
    return Prompt(request, params["message"], {"action": "accept"}, {"action": "decline"},
                  questions=questions, properties=schema["properties"], business_input=True)


async def elicitation(client, thread, request, params):
    """Handle an ACP business form separately from every permission decision."""
    from oea.plugins.providers.cli import identity
    from oea.storage.persistence import encode
    if client.projected and thread and thread.running and not thread.stopping:
        try:
            form = business_form(request, params)
            if form and len(encode(form.view(""))) <= 65536:
                thread.pending[identity()] = form
                thread.state = "waiting"
                await thread.changed()
                return
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    await client.rpc.write({"id": request, "result": {"action": "decline"}})


async def serve_workspace(product, adapter=None):
    """An optional client-side translator sees only the bound workspace tools."""
    from mcp import types
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server
    from oea.interfaces.client import PlatformClient
    from oea.contracts.errors import RuntimeFault

    server = Server("project")
    route = os.environ["OEA_PROJECTED_PROVIDER"]
    async with PlatformClient.from_data_dir(os.environ["OEA_PROJECTED_DATA_DIR"]) as client:
        async def request(operation, **params):
            return await client.call("peers.projected_workspace", {
                "route": route, "operation": operation, "params": params}, agent_name=product)

        @server.list_tools()
        async def list_tools():
            reply = await request("workspace.list")
            tools = reply["tools"]
            if adapter is not None:
                tools = adapter.declarations(tools)
            return [types.Tool(**item) for item in tools]

        async def call(name, arguments, identity):
            return await request("workspace.call", name=name, arguments=arguments, identity=identity)

        @server.call_tool(validate_input=False)
        async def call_tool(name, arguments):
            try:
                identity = server.request_context.request_id
                if adapter is None:
                    result = await call(name, arguments, identity)
                else:
                    result = await adapter.call(name, arguments, identity, call)
                return types.CallToolResult.model_validate(result)
            except RuntimeFault as error:
                return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=error.code)])

        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[2:] not in ([], ["--workspace"]) or not os.environ.get("OEA_PROJECTED_PROVIDER"):
        raise SystemExit("A projected conversation is required")
    # Isolated Python resolves only this installation, never code in the shared work directory.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    os.environ["OEA_CLIENT_PRODUCT"] = sys.argv[1]
    if sys.argv[2:]:
        import asyncio
        asyncio.run(serve_workspace(sys.argv[1]))
    else:
        from oea.interfaces.mcp import create_server
        create_server(os.environ["OEA_PROJECTED_DATA_DIR"]).run(transport="stdio")
