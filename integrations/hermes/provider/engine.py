"""Per-session Hermes CLI extension. Runs only inside the installed Hermes Python runtime."""

from concurrent.futures import Future, ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import uuid


DELEGATE = "delegate"


def native_route(profile):
    """Resolve the active model with Hermes' own config and provider registry.

    Scope only the lookup to the owner's profile. Never start its plugins,
    commands or memory providers, or serialize the resolved client options.
    """
    from hermes_constants import set_hermes_home_override, reset_hermes_home_override
    from hermes_cli.runtime_provider import resolve_runtime_provider, _get_model_config
    from hermes_cli.models import cached_provider_model_ids
    from gateway.run import _runtime_agent_kwargs

    token = set_hermes_home_override(profile)
    try:
        config = _get_model_config()
        model = os.getenv("HERMES_MODEL") or config.get("default")
        if not model:
            raise ValueError("Choose a model in Hermes")
        # A previously supported, explicitly configured endpoint remains a
        # native custom route. A missing key must not select a different route.
        custom = bool(os.getenv("OPENAI_BASE_URL") and os.getenv("HERMES_MODEL")
                      and not os.getenv("HERMES_INFERENCE_PROVIDER") and not Path(profile, "config.yaml").exists())
        runtime = resolve_runtime_provider(requested="custom" if custom else None, target_model=model,
                                           explicit_base_url=os.getenv("OPENAI_BASE_URL") if custom else None)
        if runtime.get("command") or runtime.get("api_mode") == "codex_app_server" or runtime.get("auth_error"):
            raise ValueError("Hermes requires a model route without a second local agent")
        options = _runtime_agent_kwargs(runtime)
        provider = options["provider"]
        # Use the profile's model declarations and Hermes' own provider
        # picker. A private gateway need not implement a listing endpoint.
        metadata = config.get("models") or {}
        if isinstance(metadata, list):
            metadata = {entry: {} for entry in metadata if isinstance(entry, str)}
        if not isinstance(metadata, dict):
            metadata = {}
        catalog = [] if provider == "custom" else cached_provider_model_ids(
            options.get("requested_provider") or provider, non_blocking=True)
        models = list(dict.fromkeys([model, *metadata, *catalog]))
    finally:
        reset_hermes_home_override(token)
    identity = hashlib.sha256(json.dumps([profile, options.get("requested_provider"), provider,
                                          options.get("base_url"), runtime.get("account_id")]).encode()).hexdigest()
    info = {"model": model, "models": models, "identity": identity, "efforts": {}, "vision": []}
    for name, item in metadata.items():
        if not isinstance(item, dict):
            continue
        if item.get("supports_reasoning") is False:
            info["efforts"][name] = []
        elif isinstance(item.get("reasoning_efforts"), list):
            info["efforts"][name] = item["reasoning_efforts"]
        if item.get("supports_vision") or "image" in (item.get("input_modalities") or []):
            info["vision"].append(name)
    return options, info


def reasoning_options(agent, catalog):
    """Use Hermes' picker and the active Chat Completions profile's wire mapping."""
    from agent.reasoning_effort import clamp_chat_reasoning, offered_effort_levels
    from agent.reasoning_params import unset_reasoning_default
    from hermes_constants import parse_reasoning_effort
    from providers import get_provider_profile

    profile = get_provider_profile(agent.provider)
    default = unset_reasoning_default(agent)
    if not profile or default is None:
        return None, {}

    def wire_effort(config):
        _, wire = profile.build_api_kwargs_extras(
            model=agent.model, base_url=agent.base_url,
            reasoning_config=clamp_chat_reasoning(config, agent.model, agent.base_url))
        return wire.get("reasoning_effort")

    declared = catalog.get(agent.model)
    levels = offered_effort_levels(agent.provider, agent.model, agent.base_url, agent.api_mode)
    choices = {}
    for level in levels:
        if declared is not None and level not in declared:
            continue
        config = parse_reasoning_effort(level)
        # Some native picker levels are aliases or are folded into another
        # level by the selected model's transport.
        if config and wire_effort(config) == level:
            choices[level] = config
    initial = wire_effort(default)
    return (initial, choices) if initial in choices else (None, {})


def project_prompt(agent, context):
    """Keep the Hermes identity and instructions, excluding the runtime machine's volatile profile."""
    from agent.system_prompt import build_system_prompt_parts

    parts = build_system_prompt_parts(agent, system_message=context)
    agent._cached_system_prompt_static = parts["stable"]
    return "\n\n".join((parts["stable"], parts["context"]))


def check_calls(message, allowed, web=None):
    if any(call.function.name not in allowed for call in message.tool_calls):
        raise ValueError("Unbound Hermes tool")
    if web:
        from tools.registry import registry
        for call in message.tool_calls:
            name = call.function.name
            if name in web and registry.get_entry(name).handler is not web[name]:
                raise ValueError("Hermes web tool binding changed")


def lifecycle(engine):
    """Use the native lifecycle for construction, ownership, interruption and settlement."""
    from agent.subagent_lifecycle import SubagentLifecycleService
    from agent.subagents.progress import _build_child_system_prompt

    class ProjectLifecycle(SubagentLifecycleService):
        def _run(self, record, goal, parent):
            # This pinned SDK constructs a plain AIAgent for each child. Bind
            # only that instance before Hermes starts its conversation thread.
            child, handle = record.agent, record.handle
            run, execute = child.run_conversation, child._execute_tool_calls

            def bounded_calls(assistant_message, *args, **kwargs):
                check_calls(assistant_message, engine.work_names, engine.web)
                return execute(assistant_message, *args, **kwargs)

            def child_turn(*args, **kwargs):
                if not engine.permits_child(parent, child, handle):
                    raise ValueError("Unverified child session")
                child.skip_background_review = True
                child._execute_tool_calls = bounded_calls
                child._build_system_prompt = lambda system_message=None: project_prompt(child, engine.settings["context"])
                child.ephemeral_system_prompt = _build_child_system_prompt(
                    workspace_path=None, role="leaf", max_spawn_depth=1, child_depth=1)
                with engine.lock:
                    if engine.cancelled or not engine.running:
                        raise RuntimeError("Parent turn ended")
                    engine.children[child.session_id] = handle
                engine.child_update(handle.subagent_id, "running")
                try:
                    result = run(*args, **kwargs)
                    engine.usage(child, result)
                    return result
                finally:
                    with engine.lock:
                        engine.children.pop(child.session_id, None)

            child.run_conversation = child_turn
            return super()._run(record, goal, parent)

    return ProjectLifecycle(lambda: engine.agent)


def user_content(blocks):
    """Use the multimodal content type accepted by Hermes run_conversation."""
    parts = []
    for block in blocks:
        if block["type"] == "text":
            parts.append({"type": "text", "text": block["text"]})
        elif block["type"] == "image" and block["mimeType"].startswith("image/"):
            url = f"data:{block['mimeType']};base64,{block['data']}"
            parts.append({"type": "image_url", "image_url": {"url": url}})
        else:
            raise ValueError("Unsupported content type")
    return parts[0]["text"] if len(parts) == 1 and parts[0]["type"] == "text" else parts


def register(ctx):
    ctx.register_cli_command("oea-project", "Run the bound project session", lambda parser: None,
                             lambda options: serve(ctx))


class Engine:
    """Translate a private ACP session to the native AIAgent and SessionDB APIs."""

    def __init__(self, context):
        self.context = context
        self.output = sys.stdout.buffer
        sys.stdout = sys.stderr
        self.lock = threading.Lock()
        self.pending = {}
        self.children = {}
        self.agent = self.db = self.session = self.group = None
        self.running = self.cancelled = False

    def send(self, **packet):
        data = (json.dumps(packet, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        with self.lock:
            self.output.write(data)
            self.output.flush()

    def update(self, kind, text):
        if text:
            self.send(method="session/update", params={"sessionId": self.session, "update": {
                "sessionUpdate": kind, "content": {"type": "text", "text": text}}})

    def invoke(self, name, arguments, session):
        from approval.context import current_tool_call_id

        call = current_tool_call_id()
        with self.lock:
            if session != self.agent.session_id:
                if session not in self.children or name == "reply_to_group" or not call:
                    raise RuntimeError("Child action unavailable")
                call = hashlib.sha256(json.dumps([session, call]).encode()).hexdigest()
            if not self.running or self.cancelled or not call or call in self.pending:
                raise RuntimeError("No active project action")
            self.pending[call] = future = Future()
        try:
            self.send(id=call, method="workspace", params={"sessionId": self.session, "name": name,
                                                         "arguments": arguments})
            return json.dumps(future.result(), ensure_ascii=False)
        finally:
            with self.lock:
                self.pending.pop(call, None)

    def bind(self, params):
        from importlib.metadata import version
        from hermes_state import SessionDB
        from tools.registry import registry
        from tools.toolsets import create_custom_toolset

        build = version("hermes-agent")
        if self.db is not None or build != params["build"]:
            raise ValueError("Incompatible Hermes version")
        self.route, capabilities = native_route(params.pop("profile"))
        self.settings = {**params, **capabilities}
        self.permissions = ["workspace-write", "read-only"] if params["write"] else ["read-only"]
        self.reviews = ["ask", "never"] if params["write"] or params["commands"] else ["ask"]
        self.db = SessionDB(Path(params["state"]) / "state.db")
        self.record = Path(params["state"]) / "selection.json"
        self.tools = []
        self.web = {}
        for item in params["tools"]:
            name = item["name"]
            existing = registry.get_entry(name)
            handler = self.handler(name)
            schema = {"name": name, "description": item["description"], "parameters": item["inputSchema"]}
            if name in params["web"]:
                if (name not in {"web_search", "web_extract"} or not existing or existing.toolset != "web"
                        or existing.handler.__module__ != "tools.web_tools"):
                    raise ValueError("Unexpected native web tool")
                self.context.register_tool(name=name, toolset="oea_project", schema=schema, handler=handler,
                                           override=True)
                if registry.get_entry(name).handler is not handler:
                    raise ValueError("Project web tool unavailable")
                self.web[name] = handler
            else:
                if name in {DELEGATE, "memory", "web_search", "web_extract"} or existing:
                    raise ValueError("Ambiguous project tool")
                registry.register(name=name, toolset="oea_group" if name == "reply_to_group" else "oea_project",
                                  schema=schema, handler=handler)
            self.tools.append(name)
        self.work_names = frozenset(self.tools) - {"reply_to_group"}
        create_custom_toolset("oea_project", "Project tools", sorted(self.work_names))
        self.lifecycle = lifecycle(self)
        registry.register(name=DELEGATE, toolset="oea_foreground",
                          schema={"name": DELEGATE, "description": "Ask one child agent to work in this project and wait for its reply.",
                                  "parameters": {"type": "object", "properties": {"goal": {"type": "string", "minLength": 1}},
                                                 "required": ["goal"], "additionalProperties": False}},
                          handler=self.delegate)
        return {"build": build, "tools": self.tools, "delegation": "foreground",
                "model": capabilities["model"], "identity": capabilities["identity"]}

    def handler(self, name):
        def execute(args, session_id=None):
            return self.invoke(name, args, session_id)
        return execute

    def permits_child(self, parent, child, handle):
        return (parent is self.agent and handle.parent_session_id == parent.session_id
                and child._delegate_parent_ref() is parent and handle.depth == 1 and handle.role == "leaf"
                and child.session_id and child.session_id not in (self.session, self.group)
                and child.valid_tool_names == self.work_names and child.skip_context_files
                and child._memory_manager is None and child._memory_store is None
                and child.model == parent.model and child.provider == parent.provider
                and child.api_mode == parent.api_mode and child.base_url == parent.base_url
                and child.api_key == parent.api_key)

    def usage(self, agent, result):
        self.send(method="usage", params={"sessionId": self.session, "model": agent.model,
                  "turn": result.get("turn_id"), "input": result.get("prompt_tokens"),
                  "output": result.get("completion_tokens")})

    def child_update(self, identity, status, answer=None):
        state = {"state": "running"} if status == "running" else {"state": "idle", "stopReason": status}
        self.send(method="session/update", params={"sessionId": self.session, "update": {
            "sessionUpdate": "subagent_update", "sessionId": identity, "title": "Hermes", "state": state}})
        if answer:
            self.send(method="session/update", params={"sessionId": identity, "update": {
                "sessionUpdate": "session_message", "senderSessionId": identity, "recipientSessionId": self.session,
                "messageId": identity, "content": {"type": "text", "text": answer}}})

    def replay_child(self, content, parent):
        # Only a native delegation's result and a matching stored parent chain
        # can restore a public summary. Never project the child's private log.
        from agent.subagents.sessions import stored_child_session

        if not isinstance(content, str):
            return
        try:
            receipt = json.loads(content)
        except ValueError:
            return
        if not isinstance(receipt, dict) or receipt.get("status") not in {"end_turn", "error", "cancelled"}:
            return
        identity = receipt.get("subagent_id")
        if isinstance(identity, str) and stored_child_session(self.db._store, identity, [parent]):
            self.child_update(identity, receipt["status"], receipt.get("summary"))

    def delegate(self, args, session_id=None):
        from agent.subagent_lifecycle import SubagentLaunchRequest, SubagentState
        from approval.context import current_tool_call_id

        call = current_tool_call_id()
        if (not self.running or self.cancelled or session_id != self.agent.session_id or not call or set(args) != {"goal"}
                or not isinstance(args["goal"], str) or not args["goal"].strip()):
            raise ValueError("Invalid delegation")
        handle = self.lifecycle.launch(SubagentLaunchRequest(
            goal=args["goal"], parent_session_id=session_id, role="leaf",
            allowed_toolsets=("oea_project",), correlation_id=call))
        self.lifecycle.wait(handle)
        result = self.lifecycle.result(handle)
        status = {SubagentState.SUCCEEDED: "end_turn", SubagentState.CANCELLED: "cancelled",
                  SubagentState.INTERRUPTED: "cancelled"}.get(result.terminal_state, "error")
        answer = result.summary if status == "end_turn" else None
        self.child_update(handle.subagent_id, status, answer)
        return json.dumps({"subagent_id": handle.subagent_id, "status": status, "summary": answer}, ensure_ascii=False)

    def build_agent(self, model, mention):
        from run_agent import AIAgent

        # A group mention uses a separate native history. It has a reply tool
        # instead of access to private memory or the private turn transcript.
        if mention and self.group is None:
            self.group = uuid.uuid4().hex
            self.db.create_session(self.group, source="sdk")
        allowed = self.work_names | {DELEGATE, "reply_to_group" if mention else "memory"}
        toolsets = ["oea_project", "oea_foreground", "oea_group" if mention else "memory"]
        vision = self.settings["vision"]

        web = self.web

        class ProjectAgent(AIAgent):
            def _model_supports_vision(self):
                return self.model in vision or super()._model_supports_vision()

            def _build_system_prompt(self, system_message=None):
                return project_prompt(self, system_message)

            def _execute_tool_calls(self, assistant_message, *args, **kwargs):
                check_calls(assistant_message, allowed, web)
                return super()._execute_tool_calls(assistant_message, *args, **kwargs)

        if model not in self.settings["models"] or not allowed:
            raise ValueError("No eligible native model or tools")
        candidate = ProjectAgent(
            **self.route, model=model, platform="sdk", session_db=self.db,
            session_id=self.group if mention else self.session, enabled_toolsets=toolsets, skip_context_files=True,
            skip_memory=True, skip_background_review=True, quiet_mode=True,
        )
        # In Hermes this flag disables external memory providers. Explicit
        # selection of the memory tool retains its built-in MemoryStore.
        if (candidate.valid_tool_names != allowed or candidate.model != model or candidate._user_profile_enabled
                or candidate._memory_manager is not None or (candidate._memory_store is None) != mention):
            candidate.close()
            raise ValueError("Hermes tools, memory scope or model changed")
        if not mention:
            # Resume reuses the original cached system prompt. Use the native
            # per-agent suffix for the current, threat-filtered memory snapshot.
            candidate.ephemeral_system_prompt = candidate._memory_store.format_for_system_prompt("memory")
        return candidate

    def open_agent(self, values, mention=False, *, changing_effort=False):
        model = values.get("model", self.settings["model"])
        if (values.get("permission", self.permissions[0]) not in self.permissions
                or values.get("review", self.reviews[0]) not in self.reviews):
            raise ValueError("Project authorization changed")
        replace = not self.agent or self.agent.model != model or self.mention != mention
        candidate = self.build_agent(model, mention) if replace else self.agent
        try:
            default, choices = (reasoning_options(candidate, self.settings["efforts"]) if replace else
                                (self.default_effort, self.efforts))
            effort = values.get("reasoning_effort")
            if changing_effort and (len(choices) < 2 or effort is not None and effort not in choices):
                raise ValueError("Reasoning level unavailable for this model")
            # A model that lacks this level uses its native default. Keep
            # the explicit choice for a later switch back to a compatible one.
            config = choices.get(effort)
            saved = {"session": self.session, "group": self.group, "model": model, "values": values}
            temp = self.record.with_suffix(".tmp")
            temp.write_text(json.dumps(saved), encoding="utf-8")
            temp.replace(self.record)
        except Exception:
            if replace:
                candidate.close()
            raise
        if replace and self.agent:
            self.agent.close()
        candidate.reasoning_config = dict(config) if config else None
        self.default_effort, self.efforts = default, choices
        self.agent, self.values, self.mention = candidate, values, mention

    def options(self):
        fields = []

        def field(key, name, value, choices, inherited):
            fields.append({"id": key, "type": "select", "name": name, "currentValue": value,
                           "inherited": inherited, "options": [{"value": v, "name": v} for v in choices]})

        field("model", "Model", self.agent.model, self.settings["models"], "model" not in self.values)
        if self.efforts and not getattr(self.agent, "_reasoning_effort_rejected", False):
            # Hermes can narrow supported levels after a model rejection.
            levels = getattr(self.agent, "_reasoning_effort_levels", None)
            choices = [v for v in self.efforts if (not levels or v in levels)
                       and (v != "none" or not getattr(self.agent, "_reasoning_disable_rejected", False))]
            current = self.agent.reasoning_config
            effort = self.default_effort if current is None else next(
                (level for level, config in self.efforts.items() if current == config), None)
            if effort in choices and len(choices) > 1:
                field("reasoning_effort", "Reasoning effort", effort, choices, current is None)
        for key, label, choices in (("permission", "Workspace permissions", self.permissions),
                                    ("review", "Review", self.reviews)):
            field(key, label, self.values.get(key, choices[0]), choices, key not in self.values)
        return {"sessionId": self.session, "configOptions": fields}

    def configure(self, changes):
        fields = {field["id"]: field for field in self.options()["configOptions"]}
        values = dict(self.values)
        for key, value in changes.items():
            choices = [row["value"] for row in fields[key]["options"]]
            if len(choices) < 2 or value is not None and value not in choices:
                raise ValueError("Unsupported session option")
            if value is None:
                values.pop(key, None)
            else:
                values[key] = value
        self.open_agent(values, self.mention, changing_effort="reasoning_effort" in changes)
        return self.options()

    def turn(self, request, blocks, mention):
        try:
            if self.mention != mention:
                self.open_agent(self.values, mention)
            history = self.db.get_messages_as_conversation(self.agent.session_id)
            content = user_content(blocks)
            # Hermes otherwise sends images to a separate description model.
            if not self.agent._model_supports_vision() and any(
                isinstance(value, list) and any(part.get("type") == "image_url" for part in value)
                for value in [content, *(message.get("content") for message in history)]
            ):
                raise ValueError("The selected model does not support image input")
            result = self.agent.run_conversation(
                content, conversation_history=history,
                system_message=self.settings["context"])
            if result.get("interrupted"):
                reply = {"stopReason": "cancelled"}
            elif result.get("failed") or not result.get("completed") or result.get("session_id") != self.agent.session_id:
                reply = {"stopReason": "refusal"}
            else:
                self.update("agent_message_chunk", result["final_response"])
                reply = {"stopReason": "end_turn"}
            self.usage(self.agent, result)
        except Exception:
            # Never send native traceback, credentials or model payload over the wire.
            self.running = False
            self.send(id=request, error={"code": -32603, "message": "Native turn failed"})
        else:
            self.running = False
            self.send(id=request, result=reply)

    def cancel(self):
        if self.running:
            self.cancelled = True
            with self.lock:
                active = tuple(self.children.values())
                for pending in self.pending.values():
                    if not pending.done():
                        pending.cancel()
            for handle in active:
                self.lifecycle.cancel(handle, reason="Parent turn interrupted")
            self.agent.interrupt()

    def request(self, method, params):
        if self.running:
            raise RuntimeError("Active conversation")
        if method == "version":
            from importlib.metadata import version
            import run_agent
            return {"build": version("hermes-agent"), "source": run_agent.__file__}
        if method == "bind":
            return self.bind(params)
        if method == "session/new" and self.session is None:
            self.session = uuid.uuid4().hex
            self.db.create_session(self.session, source="sdk")
            self.open_agent({})
            return self.options()
        if method == "session/load" and self.session is None:
            saved = json.loads(self.record.read_bytes())
            if params["sessionId"] != saved["session"] or not self.db.get_session(saved["session"]):
                raise ValueError("Wrong conversation")
            self.session = saved["session"]
            self.group = saved.get("group")
            if self.group and (self.group == self.session or not self.db.get_session(self.group)):
                raise ValueError("Wrong group session")
            self.open_agent(saved.get("values", {"model": saved["model"]}))
            self.replay_history()
            return self.options()
        if self.agent and self.session == params.get("sessionId"):
            if method == "session/options":
                return self.options()
            if method == "session/configure":
                return self.configure(params["changes"])
            if method == "session/set_config_option" and params.get("configId") == "model":
                return self.configure({"model": params["value"]})
        raise ValueError("Unsupported operation")

    def replay_history(self):
        from session_rules.turns import project_compaction_message_for_display

        # Hermes archives replaced turns in place. Its display projection
        # restores those turns without exposing the model's summary carrier.
        # The next model call still reads only the active conversation.
        rows = []
        for parent in filter(None, (self.session, self.group)):
            delegates = set()
            for item in self.db.get_messages(parent, include_compacted=True):
                if item.get("role") == "assistant":
                    delegates.update(call["id"] for call in item.get("tool_calls") or []
                                     if call.get("function", {}).get("name") == DELEGATE)
                elif item.get("role") == "tool" and item.get("tool_call_id") in delegates:
                    self.replay_child(item.get("content"), parent)
                if item.get("role") in ("user", "assistant") and item.get("display_kind") != "hidden":
                    # SessionDB retains the native marker. Do not apply the
                    # SDK's text-only fallback to a user's quoted summary.
                    shown = project_compaction_message_for_display(item) if item.get("_compressed_summary") else item
                    if shown and isinstance(shown.get("content"), str):
                        rows.append(shown)
        for item in sorted(rows, key=lambda row: row.get("timestamp") or 0):
            self.update("user_message_chunk" if item["role"] == "user" else "agent_message_chunk", item["content"])


def serve(context):
    runtime = Engine(context)
    try:
        with ThreadPoolExecutor(max_workers=1) as turns:
            try:
                for line in sys.stdin.buffer:
                    message = json.loads(line)
                    method, params = message.get("method"), message.get("params", {})
                    if not method:
                        with runtime.lock:
                            future = runtime.pending.get(message.get("id"))
                            if future and not future.done():
                                future.set_result(message["result"])
                    elif method == "session/cancel" and params.get("sessionId") == runtime.session:
                        runtime.cancel()
                    elif (method == "session/prompt" and runtime.agent and not runtime.running
                          and params.get("sessionId") == runtime.session):
                        runtime.running, runtime.cancelled = True, False
                        turns.submit(runtime.turn, message["id"], params["prompt"], params.get("mention") is True)
                    else:
                        try:
                            result = runtime.request(method, params)
                        except Exception:
                            runtime.send(id=message["id"], error={"code": -32603, "message": "Native session unavailable"})
                        else:
                            runtime.send(id=message["id"], result=result)
            finally:
                runtime.cancel()
    finally:
        if runtime.agent:
            runtime.agent.close()
        if runtime.db:
            runtime.db.close()
