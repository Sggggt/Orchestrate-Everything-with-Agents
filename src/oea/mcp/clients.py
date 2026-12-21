"""Local AI client MCP discovery, JSON/TOML parsing, and global import helpers."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import sys
import tomllib

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.catalog import CATALOG, CLIENTS
from oea.storage.persistence import new_id


TOML = CATALOG["toml_import"]
IMPORT_FORMAT = rf"^(auto|{re.escape(TOML['format'])}|mcp_servers_json)$"


def forbid_control_bridge(command: str | None, args: list[str] | tuple[str, ...]):
    require(
        Path(command or "").stem.lower() not in {"oea", "multi-agent"}
        and not {"oea", "oea.interfaces.cli", "oea.stdio", "ma_runtime.cli"}.intersection(args),
        "CONTROL_BRIDGE_FORBIDDEN",
        "The platform control bridge cannot be imported as a business service",
    )


def validate_credential_entries(environment: dict[str, str], headers: dict[str, str]):
    for key, value in environment.items():
        require(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) and len(value) <= 16384,
                "MCP_IMPORT_UNSUPPORTED", "MCP environment entry is invalid")
    for key, value in headers.items():
        require(re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", key) and value and len(value) <= 16384 and "\r" not in value and "\n" not in value,
                "MCP_IMPORT_UNSUPPORTED", "MCP header entry is invalid")


def detect_clients() -> list[dict]:
    """Detect local configuration paths for supported AI clients."""
    home = Path.home()
    candidates = [
        (key, client.name, client.folder / client.configuration,
         TOML["format"] if client.marketplace else "mcp_servers_json")
        for key, client in CLIENTS.items()
    ]
    for profile in CATALOG["mcp_sources"]:
        paths = profile["paths"]
        base, relative = paths.get(sys.platform, paths["default"])
        root = home if base == "home" else os.environ.get(base)
        if root:
            candidates.append((profile["id"], profile["name"], Path(root) / relative, "mcp_servers_json"))
    return [
        {"id": key, "name": label, "config_path": str(path), "format": fmt, "exists": path.is_file()}
        for key, label, path, fmt in candidates
    ]


def _detect_format(path: Path, requested: str) -> str:
    require(re.fullmatch(IMPORT_FORMAT, requested), "INVALID_REQUEST", "Unsupported MCP configuration format")
    if requested != "auto":
        return requested
    return TOML["format"] if path.suffix.lower() == ".toml" else "mcp_servers_json"


def _read_toml_servers(config_path):
    source = Path(config_path).expanduser()
    require(source.is_absolute() and not str(source).startswith(("\\\\", "//")), "INVALID_REQUEST", "Choose an explicit local TOML file")
    try:
        require(source.is_file() and source.stat().st_size <= 2097152, "MCP_IMPORT_FAILED", "TOML configuration is unavailable or too large")
        entries = tomllib.loads(source.read_text(encoding="utf-8-sig")).get(TOML["table"], {})
    except (OSError, UnicodeError, ValueError):
        raise RuntimeFault("MCP_IMPORT_FAILED", "Cannot read the selected local TOML MCP configuration") from None
    require(isinstance(entries, dict), "MCP_IMPORT_FAILED", "TOML MCP registrations must be a table")
    return entries


def _toml_server_definition(host, name, source):
    """Normalize one selected registration; never connect during import."""
    from oea.mcp.upstream import MCPServer

    require(isinstance(source, dict), "MCP_IMPORT_UNSUPPORTED", "MCP registration must be a table")
    require(not any(source.get(key) for key in TOML["unsupported"]),
            "MCP_IMPORT_UNSUPPORTED", "Dynamic authentication and remote executors require explicit platform configuration")
    command, args = source.get("command"), source.get("args", [])
    require(isinstance(args, list) and all(isinstance(value, str) for value in args), "MCP_IMPORT_UNSUPPORTED", "MCP command arguments must be text")
    require(command is None or isinstance(command, str), "MCP_IMPORT_UNSUPPORTED", "MCP command must be text")
    forbid_control_bridge(command, args)
    allowed = source.get(TOML["allow"])
    denied = source.get(TOML["deny"], [])
    require((allowed is None or isinstance(allowed, list) and all(isinstance(value, str) for value in allowed)) and
            isinstance(denied, list) and all(isinstance(value, str) for value in denied), "MCP_IMPORT_UNSUPPORTED", "MCP tool filters must be lists of names")
    require(not denied or allowed is not None, "MCP_IMPORT_UNSUPPORTED", "A denylist-only service requires an explicit tool allowlist before import")
    env, headers = source.get("env", {}), source.get(TOML["headers"], {})
    inherited, header_env = source.get(TOML["inherit"], []), source.get(TOML["header_env"], {})
    require(all(isinstance(value, dict) and all(isinstance(key, str) and isinstance(item, str) for key, item in value.items()) for value in (env, headers, header_env)),
            "MCP_IMPORT_UNSUPPORTED", "Environment and header entries must be text mappings")
    require(isinstance(inherited, list) and all(isinstance(value, str) for value in inherited), "MCP_IMPORT_UNSUPPORTED", "Only local environment variable names can be imported")
    bearer = source.get(TOML["bearer_env"])
    require(bearer is None or isinstance(bearer, str), "MCP_IMPORT_UNSUPPORTED", "Bearer token reference must be an environment variable name")
    require(not (command and (headers or header_env or bearer)) and not (not command and (env or inherited)),
            "MCP_IMPORT_UNSUPPORTED", "Choose credentials matching the MCP transport")
    definition = MCPServer(id=host.mcp.client_identity(name), name=name[:80],
        description="Imported from local TOML MCP configuration", command=(command, *args) if command else (),
        transport="stdio" if command else "streamable_http", url=source.get("url", ""), cwd=source.get("cwd") or None,
        enabled=source.get("enabled", True), allowed_tools=tuple(value for value in allowed if value not in denied) if allowed is not None else None,
        timeout_seconds=source.get(TOML["timeout"], 120))
    missing = [key for key in (*inherited, *header_env.values(), *((bearer,) if bearer else ())) if key not in os.environ]
    require(not missing, "MCP_CREDENTIAL_REQUIRED", "A referenced environment variable is unavailable to this platform process")
    environment = {**env, **{key: os.environ[key] for key in inherited}}
    credentials = {**headers, **{key: os.environ[variable] for key, variable in header_env.items()}}
    if bearer:
        credentials["Authorization"] = "Bearer " + os.environ[bearer]
    validate_credential_entries(environment, credentials)
    return definition, environment, credentials


def _read_json_mcp_servers(config_path: Path) -> dict:
    source = Path(config_path).expanduser()
    require(source.is_absolute() and not str(source).startswith(("\\\\", "//")), "INVALID_REQUEST", "Choose an explicit local JSON file")
    try:
        require(source.is_file() and source.stat().st_size <= 2 * 1024 * 1024, "MCP_IMPORT_FAILED", "Configuration file is unavailable or too large")
        parsed = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        raise RuntimeFault("MCP_IMPORT_FAILED", "Cannot read the selected JSON MCP configuration") from None
    require(isinstance(parsed, dict), "MCP_IMPORT_FAILED", "JSON MCP configuration must be an object")
    entries = parsed.get("mcpServers")
    require(isinstance(entries, dict), "MCP_IMPORT_FAILED", "No mcpServers table was found in this JSON file")
    return entries


def _json_server_definition(host, name: str, source: dict):
    from oea.mcp.upstream import MCPServer

    require(isinstance(source, dict), "MCP_IMPORT_UNSUPPORTED", "MCP entry must be an object")
    command = source.get("command")
    args = source.get("args", [])
    url = source.get("url") or source.get("serverUrl") or source.get("httpUrl") or ""
    require(isinstance(args, list) and all(isinstance(v, str) for v in args), "MCP_IMPORT_UNSUPPORTED", "MCP args must be strings")
    require(command is None or isinstance(command, str), "MCP_IMPORT_UNSUPPORTED", "MCP command must be a string")
    require(isinstance(url, str), "MCP_IMPORT_UNSUPPORTED", "MCP URL must be a string")
    require(bool(command) ^ bool(url), "MCP_IMPORT_UNSUPPORTED", "Choose either a local command or an HTTP URL")
    if command:
        forbid_control_bridge(command, args)
    env = source.get("env", {})
    headers = source.get("headers", {})
    require(isinstance(env, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()),
            "MCP_IMPORT_UNSUPPORTED", "Environment entries must be string mappings")
    require(isinstance(headers, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()),
            "MCP_IMPORT_UNSUPPORTED", "Header entries must be string mappings")
    require(not (command and headers) and not (url and env), "MCP_IMPORT_UNSUPPORTED", "Credentials must match the MCP transport")
    validate_credential_entries(env, headers)
    definition = MCPServer(
        id=host.mcp.client_identity(name),
        name=name[:80],
        description="Imported from local client MCP configuration",
        command=(command, *args) if command else (),
        transport="stdio" if command else "streamable_http",
        url=url,
        cwd=source.get("cwd") or None,
        enabled=not bool(source.get("disabled", False)),
    )
    return definition, env, headers


def _reader(fmt):
    if fmt == TOML["format"]:
        return _read_toml_servers, _toml_server_definition
    return _read_json_mcp_servers, _json_server_definition


async def client_candidates(host, config_path: Path, *, format: str = "auto", cursor: int = 0, limit: int = 50) -> dict:
    fmt = _detect_format(config_path, format)
    require(type(cursor) is int and cursor >= 0 and type(limit) is int and 1 <= limit <= 100,
            "INVALID_REQUEST", "Use a bounded page")
    read, definition_for = _reader(fmt)
    entries = list((await asyncio.to_thread(read, config_path)).items())
    items = []
    for name, source in entries[cursor:cursor + limit]:
        identity = host.mcp.client_identity(name)
        candidate = {"name": name, "id": identity, "registered": identity in host.mcp.configurations}
        try:
            definition, env, headers = definition_for(host, name, source)
            candidate.update(transport=definition.transport, enabled=definition.enabled, has_credentials=bool(env or headers), importable=True)
        except (RuntimeFault, ValueError, TypeError) as error:
            public = isinstance(error, RuntimeFault) and fmt != TOML["format"]
            msg = error.safe_message if public else "This registration requires explicit platform configuration"
            candidate.update(importable=False, error={"code": error.code if public else "MCP_IMPORT_UNSUPPORTED", "message": msg})
        items.append(candidate)
    return {
        "items": items,
        "cursor": cursor + limit if cursor + limit < len(entries) else None,
        "format": fmt,
    }


async def import_client(host, config_path: Path, server_names: tuple[str, ...], *, format: str = "auto") -> dict:
    fmt = _detect_format(config_path, format)
    host.assert_open()
    require(0 < len(server_names) <= 32 and all(isinstance(name, str) and name for name in server_names),
            "INVALID_REQUEST", "Choose 1 to 32 exact registration names")
    read, definition_for = _reader(fmt)
    entries = await asyncio.to_thread(read, config_path)
    imported, skipped, errors = [], [], []
    for name in dict.fromkeys(server_names):
        try:
            require(name in entries, "NOT_FOUND", "The selected MCP registration no longer exists")
            definition, env, headers = definition_for(host, name, entries[name])
            if definition.id in host.mcp.configurations:
                skipped.append({"name": name, "id": definition.id})
                continue
            refs = {"environment_refs": {}, "header_refs": {}, "environment": {k: "" for k, v in env.items() if not v}}
            for field, values in (("environment_refs", env), ("header_refs", headers)):
                for key, value in values.items():
                    if not value:
                        continue
                    identity = new_id("credential")
                    await asyncio.to_thread(host.vault.set, identity, value)
                    refs[field][key] = "vault:" + identity
            require(not host.vault.contains_secret(definition.model_dump(mode="json")), "MCP_IMPORT_UNSUPPORTED",
                    "Move credentials out of public command and URL fields before importing")
            saved = await host.mcp.save(definition.model_copy(update=refs), expected_revision=0)
            imported.append(saved)
        except (RuntimeFault, ValueError, TypeError) as error:
            fault = error if isinstance(error, RuntimeFault) else RuntimeFault("MCP_IMPORT_UNSUPPORTED", "This registration requires explicit platform configuration")
            errors.append({"name": name, "error": fault.as_dict()})
    return {"imported": imported, "skipped": skipped, "errors": errors}


async def inspect_local(host, path: Path) -> dict:
    from oea.mcp.upstream import MCPServer

    raw_path = Path(path).expanduser()
    require(raw_path.is_absolute() and raw_path.exists(), "INVALID_REQUEST", "Choose an existing mcp.json file or directory")
    directory = raw_path.parent if raw_path.is_file() else raw_path
    root = directory.resolve()
    require(not root.is_relative_to(host.root) and not host.root.is_relative_to(root),
            "PERMISSION_DENIED", "MCP source cannot expose host state")
    source = raw_path.resolve() if raw_path.is_file() else (root / "mcp.json").resolve()
    require(source.is_relative_to(root) and source.is_file() and source.stat().st_size <= 256 * 1024,
            "INVALID_REQUEST", "Choose a valid mcp.json file within 256 KiB")
    try:
        config = json.loads(await asyncio.to_thread(source.read_text, encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        raise RuntimeFault("INVALID_REQUEST", "Cannot read the selected mcp.json file") from None
    require(isinstance(config, dict), "INVALID_REQUEST", "mcp.json must contain a JSON object")
    if isinstance(config.get("mcpServers"), dict):
        candidates = []
        for name, entry in config["mcpServers"].items():
            identity = host.mcp.client_identity(name)
            item = {"name": name, "id": identity, "registered": identity in host.mcp.configurations}
            try:
                definition, env, headers = _json_server_definition(host, name, entry)
                item.update(transport=definition.transport, url=definition.url, command=list(definition.command), has_credentials=bool(env or headers), importable=True)
            except (RuntimeFault, ValueError, TypeError) as error:
                item.update(importable=False, error={"message": getattr(error, "safe_message", "Unsupported entry")})
            candidates.append(item)
        return {"mode": "mcp_servers_json", "config_path": str(source), "directory": str(root), "items": candidates}
    require(not ({"env", "headers", "secret_values"} & config.keys()), "INVALID_REQUEST", "Use public MCPServer fields and named secret references")
    definition = MCPServer.model_validate({**config, "source_directory": root})
    return {
        "mode": "directory",
        "directory": str(root),
        "config_path": str(source),
        "server": {
            "id": definition.id,
            "name": definition.name or definition.id,
            "description": definition.description,
            "transport": definition.transport,
            "command": list(definition.command),
            "url": definition.url,
            "cwd": str(definition.cwd) if definition.cwd else str(root),
            "registered": definition.id in host.mcp.configurations,
        },
    }
