"""Local AI client MCP discovery, JSON/TOML parsing, and global import helpers."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import sys

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import new_id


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
    from oea.interfaces.clients import antigravity_config_path, codex_config_path

    home = Path.home()
    candidates = [
        ("codex", "Codex", codex_config_path(), "codex_toml"),
        ("antigravity", "Antigravity", antigravity_config_path(), "mcp_servers_json"),
    ]
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(("claude", "Claude Desktop", Path(appdata) / "Claude" / "claude_desktop_config.json", "mcp_servers_json"))
    elif sys.platform == "darwin":
        candidates.append(("claude", "Claude Desktop", home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json", "mcp_servers_json"))
    else:
        candidates.append(("claude", "Claude Desktop", home / ".config" / "Claude" / "claude_desktop_config.json", "mcp_servers_json"))
    candidates.extend([
        ("cursor", "Cursor", home / ".cursor" / "mcp.json", "mcp_servers_json"),
        ("claude_code", "Claude Code", home / ".claude.json", "mcp_servers_json"),
    ])
    return [
        {"id": key, "name": label, "config_path": str(path), "format": fmt, "exists": path.is_file()}
        for key, label, path, fmt in candidates
    ]


def _detect_format(path: Path, requested: str) -> str:
    if requested != "auto":
        return requested
    return "codex_toml" if path.suffix.lower() == ".toml" else "mcp_servers_json"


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


async def client_candidates(host, config_path: Path, *, format: str = "auto", cursor: int = 0, limit: int = 50) -> dict:
    fmt = _detect_format(config_path, format)
    if fmt == "codex_toml":
        page = await host.mcp.codex_candidates(config_path, cursor=cursor, limit=limit)
        return {**page, "format": fmt}
    entries = list((await asyncio.to_thread(_read_json_mcp_servers, config_path)).items())
    items = []
    for name, source in entries[cursor:cursor + limit]:
        identity = host.mcp.client_identity(name)
        candidate = {"name": name, "id": identity, "registered": identity in host.mcp.configurations}
        try:
            definition, env, headers = _json_server_definition(host, name, source)
            candidate.update(transport=definition.transport, enabled=definition.enabled, has_credentials=bool(env or headers), importable=True)
        except (RuntimeFault, ValueError, TypeError) as error:
            msg = error.safe_message if isinstance(error, RuntimeFault) else "This registration requires explicit platform configuration"
            candidate.update(importable=False, error={"code": getattr(error, "code", "MCP_IMPORT_UNSUPPORTED"), "message": msg})
        items.append(candidate)
    return {
        "items": items,
        "cursor": cursor + limit if cursor + limit < len(entries) else None,
        "format": fmt,
    }


async def import_client(host, config_path: Path, server_names: tuple[str, ...], *, format: str = "auto") -> dict:
    fmt = _detect_format(config_path, format)
    if fmt == "codex_toml":
        return await host.mcp.import_codex(config_path, server_names)
    host.assert_open()
    entries = await asyncio.to_thread(_read_json_mcp_servers, config_path)
    imported, skipped, errors = [], [], []
    for name in dict.fromkeys(server_names):
        try:
            require(name in entries, "NOT_FOUND", "The selected MCP registration no longer exists")
            definition, env, headers = _json_server_definition(host, name, entries[name])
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
