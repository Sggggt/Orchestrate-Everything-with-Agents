"""Resolve a conversation's work environment on the project computer only."""

import json
import os
import platform
import time

from oea.contracts.configuration import ProjectWorkspace, Workspace
from oea.contracts.errors import require
from oea.peer.server import check_fields, fingerprint
from oea.storage.persistence import one, rows
from oea.workspace.environment import ExecutionEnvironment, WorkspacePaths
from oea.workspace.service import SCHEMAS, DESCRIPTIONS


GROUPS = ("plugins", "mcp_servers", "skills")
FLAGS = ("write", "commands", "network")
# Only development paths cross into the private command environment. Keep HOME,
# model credentials and the project computer's proxy credentials out of it.
BUILD_PATHS = frozenset("JAVA_HOME JDK_HOME GOROOT GOPATH RUSTUP_HOME CARGO_HOME DOTNET_ROOT "
                        "ANDROID_HOME ANDROID_SDK_ROOT VCINSTALLDIR VSINSTALLDIR VCTOOLSINSTALLDIR "
                        "WINDOWSSDKDIR WINDOWSSDKVERSION INCLUDE LIB LIBPATH PKG_CONFIG_PATH "
                        "LIBRARY_PATH CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH".split())


def project_settings(host, db, pid):
    host.assert_project_available(pid)
    row = one(db, "SELECT workspace_json,folder,name FROM projects WHERE id=? AND archived=0", (pid,))
    require(row, "NOT_FOUND", "Project unavailable")
    settings = ProjectWorkspace.model_validate_json(row["workspace_json"])
    limits = {"commands": bool(host.tools.providers["exec_command"].commands_enabled),
              "network": settings.network == "allow",
              "write": bool(settings.write_scope == "project" or settings.writable_project_paths
                            or settings.writable_directories)}
    return row, settings, limits


def choices(host, db, pid, link=None):
    row, _, limits = project_settings(host, db, pid)
    result = dict(limits, mcp_servers=[], skills=[], has_folder=bool(row["folder"]))
    result["plugins"] = rows(db, """SELECT id,name,revision FROM plugins p WHERE enabled AND NOT removed AND EXISTS
        (SELECT 1 FROM plugin_components WHERE plugin_id=p.id AND kind IN ('mcp','skill')) ORDER BY name,id""")
    versions = {key: {} for key in GROUPS}
    parts = {}
    for plugin in result["plugins"]:
        versions["plugins"][plugin["id"]] = plugin.pop("revision")
        parts[plugin["id"]] = []
    for part in rows(db, """SELECT c.plugin_id,c.kind,c.target_id FROM plugin_components c
                     JOIN plugins p ON p.id=c.plugin_id WHERE p.enabled AND NOT p.removed
                     AND c.kind IN ('mcp','skill') ORDER BY c.plugin_id,c.kind,c.target_id"""):
        group = "mcp_servers" if part["kind"] == "mcp" else "skills"
        parts[part["plugin_id"]].append((group, part["target_id"]))
    discovered = {row["server_id"] for row in rows(db, """SELECT server_id FROM mcp_catalogs c
        JOIN mcp_servers s ON s.id=c.server_id AND s.revision=c.revision""")}
    for group in ("mcp_servers", "skills"):
        condition, args = ("AND removed=0 AND (project_id IS NULL OR project_id=?)", (pid,)) if group == "skills" else ("", ())
        for item in rows(db, f"""SELECT id,revision,config_json FROM {group} WHERE 1 {condition} ORDER BY id""", args):
            config = json.loads(item["config_json"])
            if config.get("enabled", True) and not config.get("removed") and config.get("expose_to_controller", True):
                if group == "mcp_servers" and item["id"] not in discovered:
                    continue
                versions[group][item["id"]] = item["revision"]
                if not config.get("plugin_owner"):
                    result[group].append({"id": item["id"], "name": config.get("name") or item["id"]})
    for item in result["plugins"]:
        item["requires_network"] = any(group == "mcp_servers" for group, _ in parts[item["id"]])
    result["plugins"] = [item for item in result["plugins"]
                         if all(key in versions[group] for group, key in parts[item["id"]])]
    if link:
        binding = json.loads(link["workspace_json"])
        selected, pinned = binding["selection"], binding["assets"]
        stale = {key: [] for key in GROUPS}
        for group in GROUPS:
            available = {row["id"] for row in result[group]}
            for key in selected[group]:
                components = parts.get(key, ()) if group == "plugins" else ()
                if key not in available or any(versions[kind].get(identity) != pinned[kind].get(identity)
                                                for kind, identity in [(group, key), *components]):
                    stale[group].append(key)
        # Bind consent to what this editor actually saw, including referenced services.
        revision = fingerprint([link["id"], binding.get("generation", 0), row["folder"], row["workspace_json"],
                                versions, parts])
        result.update(workspace=selected, workspace_revision=revision, stale=stale)
    return result


def catalog_revision(binding):
    # Changing a route to the same pinned service does not change the native tool catalog.
    pinned, selected = binding["assets"], binding["selection"]
    return fingerprint([pinned["mcp_servers"], pinned["skills"],
                        sorted(set(selected["skills"]) & set(selected["required"]))])


def selected_assets(host, db, pid, selection, pinned_before=None):
    """Keep component IDs and revisions in B's binding. Never forward a launch definition."""
    pinned = {group: {} for group in GROUPS}
    def accepted(group, identity, revision):
        return pinned_before is None or pinned_before[group].get(identity) == revision

    def unavailable(group, identity, code, name=None):
        require(pinned_before is not None and identity not in selection["required"], code,
                "A selected workspace component is unavailable", component_id=identity,
                details={"workspace_component": group, "component_name": name})

    owners = {}
    for identity in selection["plugins"]:
        plugin = one(db, "SELECT revision,name,enabled,removed FROM plugins WHERE id=?", (identity,))
        if not plugin or not plugin["enabled"] or plugin["removed"] or not accepted("plugins", identity, plugin["revision"]):
            unavailable("plugins", identity, "PLUGIN_DISABLED", plugin and plugin["name"])
            continue
        pinned["plugins"][identity] = plugin["revision"]
        parts = rows(db, """SELECT kind,target_id FROM plugin_components WHERE plugin_id=?
                             AND kind IN ('mcp','skill')""", (identity,))
        require(parts, "PLUGIN_UNAVAILABLE", "Plugin has no available tools or Skills")
        for item in parts:
            group = "skills" if item["kind"] == "skill" else "mcp_servers"
            owners.setdefault((group, item["target_id"]), {})[identity] = plugin["name"]
    for group in ("mcp_servers", "skills"):
        ids = set(selection[group]) | {identity for kind, identity in owners if kind == group}
        for identity in sorted(ids):
            if group == "skills":
                record = one(db, """SELECT * FROM skills WHERE id=? AND NOT removed
                                  AND (project_id=? OR project_id IS NULL)""", (identity, pid))
            else:
                record = one(db, "SELECT * FROM mcp_servers WHERE id=?", (identity,))
            config = json.loads(record["config_json"]) if record else None
            sources = owners.get((group, identity), {})
            if (not record or not accepted(group, identity, record["revision"]) or not config.get("enabled", True)
                    or config.get("removed") or config.get("plugin_owner") and config["plugin_owner"] not in sources):
                # The same service may be selected directly and by several
                # plugins. Losing any required route blocks a new submission.
                if identity in selection[group]:
                    unavailable(group, identity, "PERMISSION_DENIED", config and config.get("name"))
                for plugin_id, name in sources.items():
                    unavailable("plugins", plugin_id, "PERMISSION_DENIED", name)
                continue
            if group == "mcp_servers":
                require(selection["network"] and config.get("expose_to_controller", True),
                        "PERMISSION_DENIED", "This connection requires network and business tool access")
                require(one(db, "SELECT 1 FROM mcp_catalogs WHERE server_id=? AND revision=?",
                            (identity, record["revision"])), "MCP_NOT_DISCOVERED", "Discover this service revision first")
            pinned[group][identity] = record["revision"]
    return pinned


def bind(host, db, pid, options):
    check_fields(options, set(FLAGS + GROUPS) | {"required"})
    row, _, limits = project_settings(host, db, pid)
    require(row["folder"], "WORKSPACE_UNAVAILABLE", "Choose a project directory first")
    selection = {}
    for flag in FLAGS:
        value = options.get(flag, False)
        require(type(value) is bool and (not value or limits[flag]), "PERMISSION_DENIED", "Project permission unavailable")
        selection[flag] = value
    for group in GROUPS:
        ids = options.get(group, [])
        require(isinstance(ids, list) and all(isinstance(v, str) and v for v in ids) and len(set(ids)) == len(ids),
                "INVALID_REQUEST", "Choose distinct components")
        selection[group] = sorted(ids)
    required = options.get("required", [])
    require(isinstance(required, list) and all(isinstance(v, str) for v in required)
            and set(required) <= {v for group in GROUPS for v in selection[group]},
            "INVALID_REQUEST", "Select a component before making it required")
    selection["required"] = sorted(set(required))
    return {"selection": selection, "assets": selected_assets(host, db, pid, selection),
            "revision": fingerprint([row["folder"], row["workspace_json"]])}


def authorized_settings(host, db, pid, binding):
    row, defaults, limits = project_settings(host, db, pid)
    options = binding["selection"]
    require(fingerprint([row["folder"], row["workspace_json"]]) == binding["revision"] and
            all(not options[name] or limits[name] for name in FLAGS),
            "REVISION_CONFLICT", "Project permissions changed")
    return row, defaults


def environment(host, db, pid, binding, identity, run):
    row, defaults = authorized_settings(host, db, pid, binding)
    options = binding["selection"]
    settings = Workspace(sandbox="native", read_scope="configured", environment_mode="isolated").resolved(
        defaults, row["folder"])
    if options["commands"] and defaults.environment_mode == "host":
        inherited = {name: os.environ[name] for name in BUILD_PATHS if name in os.environ}
        settings = settings.model_copy(update={"environment": {**inherited, **settings.environment}})
    if not options["write"]:
        settings = settings.model_copy(update={"write_scope": "configured", "writable_directories": (),
                                               "writable_project_paths": ()})
    if not options["network"]:
        settings = settings.model_copy(update={"network": "deny"})
    paths = WorkspacePaths.for_instance(settings, identity, run, host.root)
    return ExecutionEnvironment(host.protect_workspace(paths, identity), settings)


def description(env, binding):
    env.available()
    value = env.describe()
    value.update(os=platform.system(), os_version=platform.release(), arch=platform.machine(), shell=env.shell(),
                 temp_dir=str(env.paths.temp_dir or env.paths.work_dir / "tmp"),
                 timezone=time.tzname[time.localtime().tm_isdst], path_separator=os.sep,
                 commands=binding["selection"]["commands"], write=binding["selection"]["write"])
    required = set(binding["selection"]["required"]).intersection(binding["selection"]["skills"])
    if required:
        value["required_skills"] = sorted(required)
    value["tools"] = [{"name": name, "description": DESCRIPTIONS[name], "input_schema": schema}
                      for name, schema in SCHEMAS.items()
                      if value["commands"] or name not in {"exec_command", "write_stdin"}]
    return value


def extension_tools(db, binding):
    tools = []
    for server, revision in binding["assets"]["mcp_servers"].items():
        record = one(db, """SELECT c.tools_json,s.config_json FROM mcp_catalogs c JOIN mcp_servers s ON s.id=c.server_id
                            WHERE c.server_id=? AND c.revision=?""", (server, revision))
        allowed = json.loads(record["config_json"]).get("allowed_tools")
        for tool in json.loads(record["tools_json"]):
            if allowed is not None and tool["upstream_name"] not in allowed:
                continue
            spec = tool["spec"]
            tools.append({"id": spec["name"], "service": server, "name": server + "__" + tool["upstream_name"],
                          "upstream_name": tool["upstream_name"],
                          "description": spec["description"], "input_schema": spec["input_schema"]})
    if binding["assets"]["skills"]:
        catalog = ["Read a selected Skill or its reference file."]
        for item in rows(db, """SELECT skill_id,description FROM json_each(?) s
                JOIN skill_versions v ON v.skill_id=s.key AND v.revision=s.value
                WHERE description<>'' ORDER BY skill_id""", (json.dumps(binding["assets"]["skills"]),)):
            catalog.append(f"{item['skill_id']}: {item['description']}")
        tools.append({"name": "load_skill", "description": "\n".join(catalog),
                      "input_schema": {"type": "object", "properties": {
                          "skill_id": {"enum": list(binding["assets"]["skills"])}, "path": {"type": "string"},
                          "offset": {"type": "integer", "minimum": 0}},
                          "required": ["skill_id"], "additionalProperties": False}})
    return tools


def mcp_tool(db, binding, name):
    for server, revision in binding["assets"]["mcp_servers"].items():
        row = one(db, """SELECT json_extract(t.value,'$.upstream_name') AS tool FROM mcp_catalogs c,
                     json_each(c.tools_json) t WHERE c.server_id=? AND c.revision=?
                     AND json_extract(t.value,'$.spec.name')=?""", (server, revision, name))
        if row:
            return server, row["tool"]
    require(False, "TOOL_UNAVAILABLE", "Unknown workspace tool")


def catalog_page(host, db, pid, binding, *, offset=0, name=None):
    require(type(offset) is int and offset >= 0 and (name is None or isinstance(name, str)),
            "INVALID_REQUEST", "Invalid capability query")
    assets = binding["assets"]
    items = []
    for identity, revision in assets["skills"].items():
        item = one(db, "SELECT name,description FROM skill_versions WHERE skill_id=? AND revision=?", (identity, revision))
        if item:
            items.append(dict(item, id=identity, kind="skill"))
    for server, revision in assets["mcp_servers"].items():
        record = one(db, """SELECT c.tools_json,s.config_json FROM mcp_catalogs c JOIN mcp_servers s ON s.id=c.server_id
                            WHERE c.server_id=? AND c.revision=?""", (server, revision))
        allowed = json.loads(record["config_json"]).get("allowed_tools")
        for tool in json.loads(record["tools_json"]):
            if allowed is not None and tool["upstream_name"] not in allowed:
                continue
            spec = tool["spec"]
            item = {"kind": "mcp", "id": spec["name"], "name": tool["upstream_name"], "description": spec["description"]}
            if name == item["id"]:
                return dict(item, input_schema=spec["input_schema"])
            items.append(item)
    require(name is None, "TOOL_UNAVAILABLE", "Unknown tool")
    return {"items": items[offset:offset + 25], "next_offset": offset + 25 if len(items) > offset + 25 else None}
