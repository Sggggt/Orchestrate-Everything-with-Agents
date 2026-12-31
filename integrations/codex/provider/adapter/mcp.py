"""One authenticated loopback transport for the projection's selected MCP services."""

from contextlib import AsyncExitStack, asynccontextmanager
import json
import secrets
import socket

from oea.contracts.errors import RuntimeFault, require


class ProjectMCP:
    def __init__(self, executor):
        self.client, self.project = executor.client, executor.project
        self.services = {}
        for name, item in self.project.tools.items():
            if name not in executor.direct:
                self.services.setdefault(item["service"], {})[item["upstream_name"]] = name
        self.server = None

    async def invoke(self, tools, name, arguments, meta):
        turn = meta.get("x-codex-turn-metadata")
        thread_id, call_id = meta.get("threadId"), meta.get("callId")
        require(name in tools and isinstance(thread_id, str) and isinstance(call_id, str) and call_id
                and isinstance(turn, dict) and turn.get("thread_id") == thread_id
                and isinstance(turn.get("turn_id"), str) and turn["turn_id"] and not self.client.closed,
                "PERMISSION_DENIED", "Unidentified project tool call")
        thread = self.client.threads.get(thread_id)
        if thread:
            active = thread.running and not thread.stopping and thread.turn == turn["turn_id"]
        else:
            active = await self.client.delegation.allows(thread_id, turn["turn_id"])
        require(active, "PERMISSION_DENIED", "Inactive project tool call")
        identity = json.dumps([thread_id, turn["turn_id"], call_id])
        return await self.project.mcp(tools[name], arguments, identity)

    def endpoint(self, service, tools):
        from mcp import types
        from mcp.server.lowlevel import Server
        from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

        api = Server(service)
        declarations = []
        for upstream, name in tools.items():
            item = self.project.tools[name]
            declarations.append(types.Tool(name=upstream, description=item["description"],
                                           inputSchema=item["input_schema"]))

        @api.list_tools()
        async def list_tools():
            return declarations

        @api.call_tool(validate_input=False)
        async def call_tool(name, arguments):
            meta = api.request_context.meta
            try:
                result = await self.invoke(tools, name, arguments, meta.model_dump(by_alias=True) if meta else {})
            except RuntimeFault as exc:
                result = {"isError": True, "content": [{"type": "text", "text": exc.safe_message}]}
            return types.CallToolResult.model_validate(result)

        return StreamableHTTPSessionManager(api, stateless=True, json_response=True)

    async def open(self, settings, env):
        if not self.services:
            return
        import uvicorn
        from starlette.applications import Starlette
        from starlette.requests import Request
        from starlette.responses import Response
        from starlette.routing import Mount

        routes = {"/" + service: self.endpoint(service, tools) for service, tools in self.services.items()}
        token = secrets.token_urlsafe(32)
        key = "PROJECT_MCP_" + secrets.token_hex(12).upper()

        @asynccontextmanager
        async def lifespan(app):
            async with AsyncExitStack() as stack:
                for endpoint in routes.values():
                    await stack.enter_async_context(endpoint.run())
                yield

        async def dispatch(scope, receive, send):
            request = Request(scope, receive)
            headers = request.headers
            endpoint = routes.get(scope["path"])
            if (not endpoint or headers.getlist("host") != [address] or "origin" in headers
                    or len(headers.getlist("authorization")) != 1 or not secrets.compare_digest(
                        headers["authorization"].encode("latin-1"), ("Bearer " + token).encode())):
                return await Response(status_code=403)(scope, receive, send)
            if request.method != "POST":
                return await Response(status_code=405)(scope, receive, send)
            await endpoint.handle_request(scope, receive, send)

        app = Starlette(routes=[Mount("/", app=dispatch)], lifespan=lifespan)
        config = uvicorn.Config(app, interface="asgi3", ws="none", lifespan="on", proxy_headers=False,
                                access_log=False, log_config=None, server_header=False, date_header=False,
                                timeout_graceful_shutdown=1)
        config.load()
        server = uvicorn.Server(config)
        server.lifespan = config.lifespan_class(config)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", 0))
            address = f"127.0.0.1:{listener.getsockname()[1]}"
            await server.startup(sockets=[listener])
            require(server.started, "PROVIDER_UNSUPPORTED", "Project MCP transport unavailable")
        except BaseException:
            listener.close()
            raise
        self.server = server
        env[key] = token
        # Every call is authorized and, when required, approved once by the project Host.
        settings["mcp_servers"] = {
            service: {"url": f"http://{address}/{service}", "required": True,
                      "bearer_token_env_var": key, "default_tools_approval_mode": "approve"}
            for service in self.services
        }

    async def close(self):
        if self.server:
            server, self.server = self.server, None
            await server.shutdown()
