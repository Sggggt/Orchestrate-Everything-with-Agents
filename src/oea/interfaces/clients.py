"""Client configuration generation and safe merging for Codex, Antigravity, and generic MCP clients."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tomllib

from oea.contracts.errors import RuntimeFault, require
from oea.interfaces.skill import export_integration, export_skill
from oea.security.secrets import atomic_write
from oea.storage.persistence import new_id
from oea.workspace.paths import external_path


def codex_config_path() -> Path:
    home = os.environ.get("CODEX_HOME")
    return (Path(home).expanduser() if home else Path.home() / ".codex") / "config.toml"


def antigravity_config_path() -> Path:
    return Path.home() / ".gemini" / "config" / "mcp_config.json"


def _read_existing(target, host):
    target = external_path(target)
    require(not target.is_relative_to(host.root) and not host.root.is_relative_to(target),
            "PERMISSION_DENIED", "Target path must stay outside private host state")
    if not target.exists():
        return ""
    require(target.is_file() and target.stat().st_size <= 2 * 1024 * 1024,
            "INVALID_REQUEST", "Choose a client configuration file within 2 MiB")
    return target.read_text(encoding="utf-8-sig")


def _entry(host=None):
    if host is None:
        return {"command": "oea", "args": ["mcp"]}
    executable = Path(sys.executable).parent / ("oea.exe" if os.name == "nt" else "oea")
    command = str(executable) if executable.is_file() else shutil.which("oea")
    require(command is not None, "CLIENT_COMMAND_UNAVAILABLE", "Install the OEA command in this runtime before connecting a client")
    return {"command": command, "args": ["mcp", "--data-dir", str(host.root)],
            "env": {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}}


def _merge_entry(current, entry):
    from collections.abc import MutableMapping
    require(isinstance(current, MutableMapping), "INVALID_REQUEST", "The OEA client registration must be a table")
    for key in ("url", "http_headers", "headers", "bearer_token_env_var"):
        current.pop(key, None)
    for key in ("command", "args"):
        current[key] = entry[key]
    if "type" in current:
        current["type"] = "stdio"
    if "enabled" in current:
        current["enabled"] = True
    if "disabled" in current:
        current["disabled"] = False
    if entry.get("env"):
        environment = current.setdefault("env", {})
        require(isinstance(environment, MutableMapping), "INVALID_REQUEST", "The OEA environment must be a table")
        environment.update(entry["env"])
    return current


def merge_codex_toml(existing_text: str, entry=None) -> tuple[str, bool]:
    from collections.abc import MutableMapping
    import tomlkit
    from tomlkit.exceptions import ParseError
    try:
        document = tomlkit.parse(existing_text)
    except ParseError:
        raise RuntimeFault("INVALID_REQUEST", "Existing Codex config.toml is not valid TOML") from None
    servers = document.setdefault("mcp_servers", {})
    require(isinstance(servers, MutableMapping), "INVALID_REQUEST", "mcp_servers must be a table")
    servers.setdefault("oea", {})
    _merge_entry(servers["oea"], entry or _entry())
    return tomlkit.dumps(document), bool(existing_text.strip())


def merge_antigravity_json(existing_text: str, entry=None) -> tuple[str, bool]:
    try:
        parsed = json.loads(existing_text) if existing_text.strip() else {}
    except ValueError:
        raise RuntimeFault("INVALID_REQUEST", "Existing Antigravity mcp_config.json is not valid JSON") from None
    require(isinstance(parsed, dict), "INVALID_REQUEST", "Existing client configuration must be a JSON object")
    servers = parsed.setdefault("mcpServers", {})
    require(isinstance(servers, dict), "INVALID_REQUEST", "mcpServers must be an object")
    servers["oea"] = _merge_entry(servers.get("oea", {}), entry or _entry())
    return json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", bool(existing_text.strip())


async def configure_client(
    host,
    client: str,
    action: str = "preview",
    *,
    target_path: str | Path | None = None,
    skill_path: str | Path | None = None,
    include_skill: bool = False,
) -> dict:
    entry = _entry(host)
    if client == "codex":
        default_path = codex_config_path()
        target = Path(target_path).expanduser() if target_path else default_path
        existing = _read_existing(target, host)
        content, merged = merge_codex_toml(existing, entry)
        preview = merge_codex_toml("", entry)[0]
        default_skill_dir = target.parent / "skills" / "orchestrate-everything-with-agents"
    elif client == "antigravity":
        default_path = antigravity_config_path()
        target = Path(target_path).expanduser() if target_path else default_path
        existing = _read_existing(target, host)
        content, merged = merge_antigravity_json(existing, entry)
        preview = json.dumps({"mcpServers": {"oea": entry}}, ensure_ascii=False, indent=2)
        default_skill_dir = target.parent / "skills" / "orchestrate-everything-with-agents"
    else:
        preview = json.dumps({"mcpServers": {"oea": entry}}, ensure_ascii=False, indent=2)
        content = preview + "\n"
        merged = False
        target = Path(target_path).expanduser() if target_path else Path.home() / "oea-mcp.json"
        default_skill_dir = None

    if action == "preview":
        return {
            "client": client,
            "config_path": str(target),
            "exists": target.is_file(),
            "merged": merged,
            "preview": preview,
            "default_skill_path": str(default_skill_dir) if default_skill_dir else None,
        }

    dest = external_path(target)
    require(not dest.is_relative_to(host.root) and not host.root.is_relative_to(dest),
            "PERMISSION_DENIED", "Target path must stay outside private host state")
    dest.parent.mkdir(parents=True, exist_ok=True)
    backup_path = None
    if dest.is_file() and dest.read_bytes() != content.encode("utf-8"):
        backup_path = dest.parent / ".oea-backups" / new_id("config") / dest.name
        backup_path.parent.mkdir(parents=True)
        await asyncio.to_thread(shutil.copy2, dest, backup_path)
    if not dest.is_file() or dest.read_bytes() != content.encode("utf-8"):
        await asyncio.to_thread(atomic_write, dest, content.encode("utf-8"))
    written = [str(dest)]
    skill_note = ""
    if include_skill and client in {"codex", "antigravity"}:
        skill_target = Path(skill_path).expanduser() if skill_path else default_skill_dir
        if skill_target is not None:
            resolved_skill = skill_target.expanduser().resolve()
            require(not resolved_skill.is_relative_to(host.root) and not host.root.is_relative_to(resolved_skill),
                    "PERMISSION_DENIED", "Target path must stay outside private host state")
            if not resolved_skill.exists():
                exported = await asyncio.to_thread(export_skill, resolved_skill, client=client)
                written.append(exported["path"])
                skill_note = "，并导出了内置技能包"
            else:
                skill_note = "（技能目录已存在，已保留原文件）"
    return {
        "client": client,
        "config_path": str(dest),
        "written_files": written,
        "backup_path": str(backup_path) if backup_path else None,
        "requires_client_reload": True,
        "merged": merged,
        "summary": f"已{'更新' if merged else '写入'} {client} 配置文件{skill_note}",
    }
