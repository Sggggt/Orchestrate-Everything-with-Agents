"""Native session settings and callbacks on the program computer."""

import asyncio
from collections import Counter
import json
import re
import secrets

from oea.contracts.errors import RuntimeFault, require
from oea.peer.server import fingerprint
from oea.peer.provider_work import DISCOVERY
from oea.plugins.providers import catalog
from oea.storage.persistence import encode


def policy(response):
    require(type(response.get("write")) is bool and type(response.get("confirm")) is bool,
            "PROVIDER_UNSUPPORTED", "Missing native permission or review mode")
    return {"write": response["write"], "confirm": response["confirm"]}


def bind_names(tools, binding):
    """Preserve registered names even if a sibling service disappears after a restart."""
    aliases = binding.setdefault("tool_aliases", {})
    counts = Counter(item["upstream_name"] for item in tools if "id" in item)
    qualified = set(binding.get("qualified_tools", ()))
    qualified.update(name for name, count in counts.items() if count > 1)
    owners = binding.setdefault("web_owners", {})
    reserved = {item["name"] for item in tools} | set(aliases.values())
    taken = set(aliases.values())
    used = set()
    for tool in tools:
        if "id" not in tool:
            continue
        upstream, service = tool["upstream_name"], tool["service"]
        if upstream in {"web_search", "web_fetch", "web_extract", "WebSearch", "WebFetch",
                        "search_web", "read_url_content"} and owners.setdefault(upstream, service) != service:
            qualified.add(upstream)
        if upstream in qualified:
            tool["qualified"] = True
        name = tool["name"]
        if tool["id"] in aliases:
            name = aliases[tool["id"]]
        elif name in taken or name in used or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
            action = re.sub(r"[^A-Za-z0-9_-]", "_", upstream) or "tool"
            prefix = service[:max(20, 62 - len(action))]
            base = prefix + "__" + action[:62 - len(prefix)]
            name = base
            suffix = 1
            while name in used or name in reserved:
                suffix += 1
                tag = "_" + str(suffix)
                name = base[:64 - len(tag)] + tag
            aliases[tool["id"]] = name
        require(name not in used, "PROVIDER_UNSUPPORTED", "Project tool name conflict")
        used.add(name)
        tool["name"] = name
    binding["qualified_tools"] = sorted(qualified)


async def reset_writer(worker):
    """Retire only the idle process and its private MCP route. Keep the per-thread lock."""
    projections = worker.authority
    require(not worker.active_turns and not worker.work_turn and not worker.pending_writes,
            "PROVIDER_BUSY", "Wait for the current turn")
    projections.routes.pop(worker.projection, None)
    worker.signed_out = asyncio.Event()
    try:
        for task in worker.callbacks:
            task.cancel()
        if worker.callbacks:
            await asyncio.gather(*worker.callbacks, return_exceptions=True)
        await worker.rpc.close(timeout=5)
    finally:
        worker.signed_out = None
    require(not worker.closed and projections.workers.get(worker.worker) is worker,
            "PROVIDER_DISCONNECTED", "Conversation changed")
    worker.rpc = None
    worker.projection = secrets.token_hex(24)
    projections.routes[worker.projection] = worker, worker.project


async def attach(worker, binding, *, restoring=False, revision=None):
    """No native operation, including resume and automatic discovery, precedes this handshake."""
    builds = catalog.workspace_build(worker.registration)
    offered = binding["build"]
    compatible = offered == builds if not restoring else catalog.accepts_build(builds, offered)
    require(builds and compatible and binding["revision"] == worker.registration.adapter_revision,
            "PROVIDER_UNSUPPORTED", "The client or adapter changed")
    previous = worker.workspace
    worker.workspace = binding
    env = binding["environment"]
    if restoring and not revision and not binding.get("catalog_revision"):
        # An older saved binding may predate workspace edits. Probe only on its first restoration.
        description = await work_call(worker.authority, worker, None, {"action": "describe"})
        binding["catalog_revision"] = description.get("catalog_revision")
    if restoring and (revision or binding.get("catalog_revision")):
        snapshot = await work_call(worker.authority, worker, None,
                                   {"action": "catalog", "declarations": True, "snapshot": True})
        require(not revision or snapshot["catalog_revision"] == revision,
                "REVISION_CONFLICT", "Project grants changed before submission")
        binding["catalog_revision"] = snapshot["catalog_revision"]
        tools = snapshot["tools"]
        env.pop("required_skills", None)
        if snapshot["required_skills"]:
            env["required_skills"] = snapshot["required_skills"]
        env["project_catalog"] = bool(tools)
    elif env.get("project_catalog"):
        # Resolve the pinned selections again on resume. Public declarations
        # live in this worker only, never in the saved native session binding.
        tools = await work_call(worker.authority, worker, None, {"action": "catalog", "declarations": True})
    else:
        tools = []
    if "catalog_revision" in env:
        binding["catalog_revision"] = env.pop("catalog_revision")
    if tools:
        bind_names(tools, binding)
        env = dict(env, tools=[*env["tools"], *tools])
    if (restoring and worker.provider in {"deepseek-harness", "hermes"} and not env["commands"]
            and env["network"] == "allow" and not any(t.get("id") for t in tools)):
        env = dict(env, network="deny")
    if previous:
        if previous.get("reload"):
            updated = await worker.call("workspace_reload", worker.thread_id, environment=env)
            if updated.get("reloaded") is True:
                worker.workspace = dict(binding, environment=env)
                return "live"
        await reset_writer(worker)
    result = await worker.call("bind_workspace", environment=env)
    require(catalog.accepts_build(offered, result.get("build")),
            "PROVIDER_UNSUPPORTED", "A verified native client is required")
    routes = result.get("routes")
    require(isinstance(routes, dict) and set(routes) == {"files", "commands", "network", "tools", "instructions",
            "background", "children"} and all(v in ("project", "disabled", "unsupported") for v in routes.values()),
            "PROVIDER_UNSUPPORTED", "The adapter did not account for all work paths")
    unsupported = [key for key, value in routes.items() if value == "unsupported"]
    require(not unsupported, "PROVIDER_UNSUPPORTED", "Unverified work paths", routes=unsupported)
    profile = worker.registration.spec.workspace
    require(all(routes[key] == "disabled" for key in profile.disabled),
            "PROVIDER_UNSUPPORTED", "The native program did not disable the declared work paths")
    required = {"files", "instructions", "tools"}
    if "children" in worker.registration.spec.capabilities and "children" not in profile.disabled:
        required.add("children")
    for field in ("commands", "network"):
        if env[field] is True or env[field] == "allow":
            required.add(field)
    require(all(routes[field] == "project" for field in required), "PROVIDER_UNSUPPORTED",
            "The adapter cannot use all selected project capabilities")
    # Only a native client that reports a stable identity can pin one. Tool
    # and thread checks apply equally to clients without an account concept.
    identity = result.get("account")
    require(identity is None or isinstance(identity, str) and bool(identity),
            "PROVIDER_UNSUPPORTED", "Invalid native account identity")
    account = fingerprint(identity) if identity else None
    require(not restoring or binding.get("account") == account,
            "LOGIN_CHANGED", "The native session owner changed")
    # A stdio bridge is a separate process. Keep its public names identical
    # to the tool catalog the adapter supplied to the native client.
    preferred = result.get("preferred_tools", [])
    require(isinstance(preferred, list) and all(isinstance(name, str) for name in preferred),
            "PROVIDER_UNSUPPORTED", "Invalid project tool names")
    binding.update(build=result["build"], account=account, routes=routes, preferred_tools=preferred,
                   reload=result.get("reload") is True)
    if not restoring:
        binding["policy"] = policy(result)
    worker.workspace = dict(binding, environment=env)
    return "resumed" if restoring else "created"


def options(response, allowed):
    values = {}
    for field in response["options"]:
        name = field["id"]
        require(isinstance(name, str) and name and name not in values and
                field["effect"] in {"immediate", "next_turn", "restart"} and
                type(field["editable"]) is bool and type(field["inherited"]) is bool,
                "PROVIDER_ERROR", "Invalid native setting")
        choices = [{"id": c["id"], "name": c["name"]} for c in field["choices"]]
        require(field["value"] in [c["id"] for c in choices] and
                all(isinstance(c["id"], str) and isinstance(c["name"], str) for c in choices),
                "PROVIDER_ERROR", "Invalid native option")
        values[name] = dict(id=name, name=field["name"], value=field["value"], inherited=field["inherited"],
                            choices=choices, effect=field["effect"], editable=allowed and field["editable"])
    return {"options": list(values.values()), "policy": policy(response)}


async def read_settings(projections, worker, check):
    raw = await worker.call("workspace_controls", worker.thread_id)
    def save(db):
        row = check(db)
        result = options(raw, projections.settings_allowed(db, row["provider"]))
        binding = json.loads(row["workspace_json"])
        revision = fingerprint(result)
        if revision != binding.get("settings_hash"):
            binding.update(settings_hash=revision, settings_revision=binding.get("settings_revision", 0) + 1,
                           policy=result["policy"])
            db.execute("UPDATE hosted_provider_projections SET workspace_json=? WHERE dir_token=?",
                       (encode(binding), worker.worker))
        return dict(result, revision=binding["settings_revision"])
    return await projections.store.call(save, transaction=True)


async def configure(projections, worker, check, params, owner, key):
    from oea.peer.server import receipt, record
    current = await read_settings(projections, worker, check)
    fields = {item["id"]: item for item in current["options"] if item["editable"]}
    changes = params.get("changes")
    def begin(db):
        row = check(db)
        require(projections.settings_allowed(db, row["provider"]), "PERMISSION_DENIED", "Settings unavailable")
        previous = receipt(db, owner, "provider.configure", key, params)
        if previous:
            return previous
        require(type(params.get("expected_revision")) is int and params["expected_revision"] == current["revision"],
                "REVISION_CONFLICT", "Native settings changed")
        require(isinstance(changes, dict) and changes and changes.keys() <= fields.keys(),
                "PERMISSION_DENIED", "This setting is unavailable")
        for name, value in changes.items():
            require(value is None or value in [c["id"] for c in fields[name]["choices"]],
                    "INVALID_REQUEST", "Choose an available value")
        require(not worker.active_turns and not worker.work_turn, "PROVIDER_BUSY", "Wait for the current turn")
        record(db, owner, "provider.configure", key, params, None)
    previous = await projections.store.call(begin, transaction=True)
    if previous:
        return previous
    await worker.call("workspace_configure", worker.thread_id, changes=changes)
    result = await read_settings(projections, worker, check)
    observed = {item["id"]: item for item in result["options"]}
    for name, value in changes.items():
        item = observed.get(name)
        require(item and (item["inherited"] if value is None else item["value"] == value),
                "REVISION_CONFLICT", "The native client did not confirm this setting")
    await projections.store.call(lambda db: projections.finish(db, owner, "provider.configure", key, result))
    return result


async def work_call(projections, worker, turn, params):
    """Fix the route and turn outside plugin parameters. Never expose the control API."""
    action = params["action"]
    require(action in DISCOVERY or turn and action in {"invoke", "result", "pull", "image"},
            "PERMISSION_DENIED", "Unknown workspace action")
    token, owner = worker.worker, worker.project
    async def request(method, arguments):
        require(not worker.closed and worker.work_turn == turn, "PERMISSION_DENIED", "Turn ended")
        opening = worker.preparation
        if opening:
            require(action in DISCOVERY, "PERMISSION_DENIED", "Read-only preparation")
            await projections.store.call(lambda db: projections.registration(db, owner, worker.provider))
            arguments = dict(arguments, opening=opening)
        else:
            row = await projections.store.call(lambda db: projections.hosted(db, owner, token))
            require(row["thread_id"] == worker.thread_id and worker.registration is projections.host.providers.registry.get(row["provider"]),
                    "LOGIN_CHANGED", "Conversation changed")
            arguments = {k: v for k, v in arguments.items() if k != "opening"}
        conn = projections.service.connections.get(owner)
        require(conn, "PEER_OFFLINE", "Project computer offline")
        scope = dict(arguments, dir_token=token, turn_id=turn or worker.preparing_turn)
        try:
            return await conn.call("provider.work_" + method, scope)
        except RuntimeFault as error:
            if method != "invoke" or error.code not in {"PEER_OFFLINE", "UNCERTAIN"}:
                raise
            # A lost response is not permission to execute the operation again.
            # Only ask for the exact receipt while this connection is still live.
            require(projections.service.connections.get(owner) is conn and worker.work_turn == turn,
                    "UNCERTAIN", "Check the original work result")
            return await conn.call("provider.work_receipt", scope)
    args = {k: v for k, v in params.items() if k != "action"}
    result = await request(action, args)
    if action == "invoke" and "awaiting_approval" in result:
        while True:
            answer = await request("wait", {"approval_id": result["awaiting_approval"]})
            if answer["status"] != "pending":
                break
        require(answer["status"] == "approved", "PERMISSION_DENIED", "Action declined")
        result = await request("invoke", args)
    if action == "invoke" and "chunk" in result:
        parts = [result["chunk"]]
        while result["next_offset"] is not None:
            result = await request("result", {"action_id": args["action_id"], "offset": result["next_offset"]})
            parts.append(result["chunk"])
        return json.loads("".join(parts))
    return result


async def images(projections, worker, key, identities):
    from oea.plugins.providers.workspace import project_image

    require("images" in worker.registration.spec.capabilities and isinstance(identities, list) and
            len(identities) <= 4, "PROVIDER_UNSUPPORTED", "Image input unavailable")

    async def fetch(action, **params):
        return await work_call(projections, worker, key, dict(action=action, **params))

    return [await project_image(fetch, identity) for identity in identities]
