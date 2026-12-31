"""Direct typed operations shared by SDK, HTTP, and MCP."""

import inspect
from contextvars import ContextVar
from typing import Any, get_type_hints

from pydantic import ConfigDict, ValidationError, create_model

from oea.contracts.errors import RuntimeFault, require
from oea.contracts.schema_validation import parameter_errors

provider_thread = ContextVar("oea_provider_thread", default=None)
operation_context = ContextVar("oea_operation_context", default=None)


class OperationRegistry:
    def __init__(self, *, authorize=None, native_caller=None):
        self.native_caller = native_caller
        self.authorize = authorize
        self.handlers = {}
        self.signatures = {}
        self.parameters = {}
        self.read_only = {}

    def register(self, name, handler, *, read_only=False):
        if name in self.handlers:
            raise ValueError(f"Operation already registered: {name}")
        self.handlers[name] = handler
        self.read_only[name] = read_only
        self.signatures[name] = inspect.signature(handler)
        hints = get_type_hints(handler, include_extras=True)
        fields = {parameter.name: (hints.get(parameter.name, Any), ... if parameter.default is inspect.Parameter.empty else parameter.default)
                  for parameter in self.signatures[name].parameters.values()}
        self.parameters[name] = create_model(name.replace(".", "_") + "Parameters", __config__=ConfigDict(extra="forbid"), **fields)

    async def call(self, name, params=None, *, correlation_id=None, causation_id=None, consumer_id=None, agent_name=None, user_initiated=False, connection_id=None, provider_thread_id=None, origin_peer_id=None):
        if origin_peer_id:
            require(name in {"agents.list", "instances.list", "instances.history", "instances.message",
                             "sessions.list", "members.list", "runs.submit", "runs.get", "runs.cancel",
                             "inputs.reply", "messages.send", "artifacts.begin_upload", "projects.list",
                             "models.list", "sessions.set_archived"}, "PERMISSION_DENIED", "Operation unavailable")
        handler = self.handlers.get(name)
        if handler is None:
            raise RuntimeFault("METHOD_NOT_FOUND", "Operation is not available", operation=name)
        params = params if params is not None else {}
        try:
            parsed = self.parameters[name].model_validate(params)
        except ValidationError as error:
            fields = parameter_errors(error)
            raise RuntimeFault("INVALID_REQUEST", "Parameters do not match the operation contract", operation=name,
                               origin="local", stage="operation.validate",
                               details={"fields": [item["path"] for item in fields], "errors": fields}) from None
        params = {field: getattr(parsed, field) for field in type(parsed).model_fields}
        if self.authorize is not None:
            await self.authorize(name, params)
        if agent_name is not None:
            require(isinstance(agent_name, str) and 0 < len(agent_name.strip()) <= 80 and all(character.isprintable() for character in agent_name),
                    "INVALID_REQUEST", "Use a bounded external Agent display name")
            agent_name = agent_name.strip()
        if self.native_caller and provider_thread_id and not user_initiated:
            caller = await self.native_caller(name, agent_name, provider_thread_id)
            if caller:
                consumer_id, connection_id = caller["consumer_id"], caller["connection_id"]
        native = provider_thread.set(provider_thread_id if not user_initiated else None)
        origin = {"origin_peer_id": origin_peer_id} if origin_peer_id else {}
        token = operation_context.set({**origin, "operation": name, "correlation_id": correlation_id, "causation_id": causation_id, "consumer_id": consumer_id, "agent_name": agent_name, "user_initiated": user_initiated, "connection_id": connection_id})
        try:
            return await handler(**params)
        finally:
            operation_context.reset(token)
            provider_thread.reset(native)

    def describe(self, name):
        if name not in self.handlers:
            raise RuntimeFault("METHOD_NOT_FOUND", "Operation is not available", operation=name)
        return {"name": name, "description": inspect.getdoc(self.handlers[name]) or "",
                "read_only": self.read_only[name],
                "parameters_schema": self.parameters[name].model_json_schema(),
                "parameters": [{"name": p.name, "required": p.default is inspect.Parameter.empty}
                               for p in self.signatures[name].parameters.values()]}

    def guide(self, area, action=None):
        if action:
            return self.describe(area + "." + action)
        available = sorted({name.split(".", 1)[0] for name in self.handlers})
        if not area:
            return {"areas": available}
        if area not in available:
            raise RuntimeFault("METHOD_NOT_FOUND", "Capability area is not available")
        return {"area": area, "actions": [{"action": name.split(".", 1)[1], "read_only": self.read_only[name],
            "description": (inspect.getdoc(handler) or "").split("\n", 1)[0]}
            for name, handler in self.handlers.items() if name.startswith(area + ".")]}
