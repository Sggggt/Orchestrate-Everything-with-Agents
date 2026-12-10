"""Install bundled OEA plugins in client profiles without starting an OEA Host."""

from __future__ import annotations

from collections.abc import MutableMapping
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

import tomlkit
from tomlkit.exceptions import ParseError

from oea.contracts.errors import RuntimeFault, require
from oea.interfaces.integration import stage_integration
from oea.security.files import atomic_write
from oea.storage.persistence import new_id
from oea.workspace.paths import external_path, resolve_data_dir, safe_child, user_home


def _read(path):
    if not path.exists():
        return None
    require(path.is_file() and path.stat().st_size <= 2 * 1024 * 1024,
            "INVALID_CLIENT_CONFIG", "Client configuration must be a file within 2 MiB")
    return path.read_bytes()


def _table(owner, name):
    value = owner.setdefault(name, {})
    require(isinstance(value, MutableMapping), "INVALID_CLIENT_CONFIG", "Client settings must be tables")
    return value


def _target(root, relative, data_dir):
    path = safe_child(root, relative)
    require(not path.is_relative_to(data_dir), "INVALID_CLIENT_CONFIG",
            "Client plugin files must stay outside OEA Host state")
    return path


def _same_tree(target, source):
    if not target.is_dir():
        return False
    expected = {p.relative_to(source): p for p in source.rglob("*") if p.is_file()}
    directories = {p.relative_to(source) for p in source.rglob("*") if p.is_dir()}
    found = set()
    for base, names, files in os.walk(target, followlinks=False):
        parent = Path(base)
        for name in names:
            path = parent / name
            if path.is_symlink() or path.is_junction() or path.relative_to(target) not in directories:
                return False
        for name in files:
            path = parent / name
            relative = path.relative_to(target)
            if path.is_symlink() or relative not in expected:
                return False
            original = expected[relative]
            if path.stat().st_size != original.stat().st_size or path.read_bytes() != original.read_bytes():
                return False
            found.add(relative)
    return found == set(expected)


def _runtime_entry(data_dir):
    candidate = Path(sys.executable).parent / ("oea.exe" if os.name == "nt" else "oea")
    command = candidate if candidate.is_file() else shutil.which("oea")
    require(command is not None, "CLIENT_COMMAND_UNAVAILABLE", "Install OEA before installing its client plugin")
    return {"command": str(Path(command).resolve()), "args": ["mcp", "--data-dir", str(data_dir)],
            "env": {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}}


def install_integration(client: str, *, data_dir: Path | None = None, replace: bool = False):
    """Install MCP and Skill together; replacing existing integration files requires an explicit flag."""
    require(client in {"codex", "antigravity"}, "INVALID_REQUEST", "Choose codex or antigravity")
    application = external_path(user_home())
    data = resolve_data_dir(data_dir)
    profile = external_path(
        Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
        if client == "codex" else Path.home() / ".gemini" / "config"
    )
    entry = _runtime_entry(data)
    entry["env"]["OEA_CLIENT_PRODUCT"] = "Codex" if client == "codex" else "Antigravity"
    identity = new_id("integration")
    client_backup = profile / ".oea-backups" / identity
    source_backup = application / "backups" / "client-plugins" / identity
    legacy = _target(profile, "skills/orchestrate-everything-with-agents", data)
    config = _target(profile, "config.toml" if client == "codex" else "mcp_config.json", data)
    previous = _read(config)
    raw = previous.decode("utf-8-sig") if previous is not None else ""
    try:
        settings = tomlkit.parse(raw) if client == "codex" else json.loads(raw) if raw.strip() else {}
    except (ParseError, ValueError):
        raise RuntimeFault("INVALID_CLIENT_CONFIG", "Client configuration is invalid; original files are unchanged") from None
    require(isinstance(settings, MutableMapping), "INVALID_CLIENT_CONFIG", "Client configuration must be an object")
    servers = settings.get("mcp_servers" if client == "codex" else "mcpServers", {})
    require(isinstance(servers, MutableMapping), "INVALID_CLIENT_CONFIG", "MCP settings must be an object")
    conflicts = [config] if "oea" in servers else []
    if legacy.exists():
        conflicts.append(legacy)
    if "oea" in servers:
        del servers["oea"]

    application.mkdir(parents=True, exist_ok=True)
    profile.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        staging = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=".oea-plugin-", dir=application)))
        client_staging = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=".oea-plugin-", dir=profile)))
        package = stage_integration(staging / "bundle", client=client)
        plugin = Path(package["plugin_path"])
        mcp = plugin / ("mcp.json" if client == "codex" else "mcp_config.json")
        declaration = json.loads(mcp.read_text(encoding="utf-8"))
        local_entry = dict(entry)
        if client == "codex":
            executable = Path(entry["command"])
            local_entry = {**entry, "command": executable.name,
                           "env": {**entry["env"], "PATH": str(executable.parent)}}
        declaration["mcpServers"]["oea"].update(local_entry)
        mcp.write_text(json.dumps(declaration, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        resources = []
        if client == "codex":
            source = _target(application, "client-plugins/codex", data)
            version = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))["version"]
            target = _target(profile, "plugins/cache/oea/oea/" + version, data)
            resources.append((source, staging / "bundle", source_backup / "distribution"))
            legacy_cache = _target(profile, "plugins/cache/oea/oea/local", data)
            if legacy_cache.exists():
                conflicts.append(legacy_cache)
                resources.append((legacy_cache, None, client_backup / "legacy-cache"))
            marketplaces = _table(settings, "marketplaces")
            current = marketplaces.get("oea")
            if current is not None:
                require(isinstance(current, MutableMapping), "INVALID_CLIENT_CONFIG", "Marketplace settings must be a table")
                if current.get("source_type") != "local" or current.get("source") != str(source):
                    conflicts.append(config)
            if current is None or config in conflicts:
                marketplaces["oea"] = {"source_type": "local", "source": str(source)}
            installed = _table(_table(settings, "plugins"), "oea@oea")
            installed.setdefault("enabled", True)
            enabled = installed["enabled"]
            enabled = enabled.unwrap() if hasattr(enabled, "unwrap") else enabled
            require(type(enabled) is bool, "INVALID_CLIENT_CONFIG", "Plugin enabled must be boolean")
            content = tomlkit.dumps(settings).encode("utf-8")
        else:
            source = None
            target = _target(profile, "plugins/oea", data)
            manifest_path = target / "plugin.json"
            if manifest_path.is_file():
                original = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
                if "disabled" in original:
                    require(type(original["disabled"]) is bool, "INVALID_CLIENT_CONFIG", "Plugin disabled must be boolean")
                    manifest = plugin / "plugin.json"
                    values = json.loads(manifest.read_text(encoding="utf-8"))
                    values["disabled"] = original["disabled"]
                    manifest.write_text(json.dumps(values, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            enabled = None
            content = (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode("utf-8") if config in conflicts else previous
        ready = client_staging / "plugin"
        shutil.copytree(plugin, ready)
        resources.append((target, ready, client_backup / "plugin"))
        if legacy.exists():
            resources.append((legacy, None, client_backup / "standalone-skill"))
        changes = []
        for path, desired, backup in resources:
            same = desired is not None and _same_tree(path, desired)
            if path.exists() and not same:
                conflicts.append(path)
            if not same:
                changes.append((path, desired, backup))
        require(replace or not conflicts, "INTEGRATION_CONFLICT",
                "An existing OEA integration differs; use --replace to back it up and replace it",
                details={"paths": [str(p) for p in dict.fromkeys(conflicts)]})

        committed = []
        backups = []
        try:
            for path, desired, backup in changes:
                path.parent.mkdir(parents=True, exist_ok=True)
                existed = path.exists()
                if existed:
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    path.rename(backup)
                    backups.append(str(backup))
                committed.append((path, backup if existed else None))
                if desired is not None:
                    desired.rename(path)
            if content != previous:
                require(_read(config) == previous, "CLIENT_CONFIG_CHANGED", "Client configuration changed during installation")
                config.parent.mkdir(parents=True, exist_ok=True)
                backup = client_backup / config.name if previous is not None else None
                if backup is not None:
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    config.rename(backup)
                    backups.append(str(backup))
                committed.append((config, backup))
                atomic_write(config, content)
        except BaseException as error:
            for path, backup in reversed(committed):
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.exists():
                    path.unlink()
                if backup is not None:
                    backup.rename(path)
            if isinstance(error, PermissionError):
                raise RuntimeFault("CLIENT_PROFILE_UNAVAILABLE",
                                   "Client profile is not writable or is in use; close the client and retry",
                                   details={"client": client}) from error
            raise

    return {"client": client, "installed": True, "plugin_path": str(target),
            "source_path": str(source) if source else None, "enabled": enabled,
            "reused": not committed, "backup_paths": backups, "requires_client_reload": True,
            "connection_verified": False}
