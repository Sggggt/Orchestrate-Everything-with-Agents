"""Let the pinned Codex app-server own authentication and model discovery."""

import errno
import json
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

import tomlkit

from oea.budgets.metering import account_key, billing_type, fingerprint
from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.transport import Connection
from oea.security.files import atomic_write


ENABLED = ("skip_host_skill_discovery", "multi_agent_v2", "multi_agent_v2_dynamic_tools",
           "subagent_thread_environments")
DISABLED = ("hooks", "plugins", "apps", "shell_snapshot", "memories", "external_agent_memory_import",
            "remote_plugin", "in_app_browser", "browser_use", "computer_use", "image_generation",
            "unified_exec_tty", "skill_mcp_dependency_install", "code_mode", "host_skills_read",
            "executor_capability_discovery", "guardian_conversation_history_tools")
FEATURES = tuple(arg for flag, names in (("--enable", ENABLED), ("--disable", DISABLED))
                 for name in names for arg in (flag, name))
MODEL_OPTIONS = (
    "model", "model_provider", "model_reasoning_effort", "model_reasoning_summary",
    "model_context_window", "model_auto_compact_token_limit", "model_verbosity",
    "service_tier", "personality", "approval_policy", "approvals_reviewer", "cli_auth_credentials_store",
)
CONNECTION_OPTIONS = {
    "name", "base_url", "wire_api", "env_key", "env_key_instructions", "request_max_retries",
    "stream_max_retries", "stream_idle_timeout_ms", "supports_websockets", "requires_openai_auth",
    "websocket_connect_timeout_ms", "supports_standalone_web_search", "model_catalog_url",
}


def isolated_environment(home):
    env = {key: os.environ[key] for key in os.environ
           if key.upper() in {"PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG",
                              "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"}}
    env.update(CODEX_HOME=str(home), HOME=str(home), USERPROFILE=str(home),
               APPDATA=str(home), LOCALAPPDATA=str(home), CODEX_EXEC_SERVER_URL="none")
    return env


def model_profile(owner):
    """Only project non-secret model settings. Never load a credential store or run an auth helper."""
    try:
        with (owner / "config.toml").open("rb") as stream:
            original = tomllib.load(stream)
    except FileNotFoundError:
        original = {}
    except (OSError, tomllib.TOMLDecodeError):
        raise RuntimeFault("PROVIDER_CONFIG", "Cannot read Codex model settings") from None
    require(not original.get("profile"), "PROVIDER_CONFIG", "Use the active Codex base profile")
    settings = {k: original[k] for k in MODEL_OPTIONS if k in original}
    selected = settings.get("model_provider", "openai")
    provider = original.get("model_providers", {}).get(selected)
    require(not original.get("chatgpt_base_url") and not original.get("openai_base_url")
            and "OPENAI_BASE_URL" not in os.environ, "PROVIDER_CONFIG", "Use a named Codex model provider")
    if provider is not None:
        require(isinstance(provider, dict) and provider.keys() <= CONNECTION_OPTIONS
                and provider.get("wire_api", "responses") == "responses",
                "PROVIDER_CONFIG", "This Codex connection cannot be isolated")
        for url in ("base_url", "model_catalog_url"):
            if url in provider:
                endpoint = urlsplit(provider[url])
                require(endpoint.hostname and not endpoint.username and not endpoint.password and not endpoint.query
                        and not endpoint.fragment and (endpoint.scheme == "https" or
                        endpoint.scheme == "http" and endpoint.hostname in {"localhost", "127.0.0.1", "::1"}),
                        "PROVIDER_CONFIG", "Unsupported Codex endpoint")
        if key := provider.get("env_key"):
            require(re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", key) and not key.upper().startswith(("OEA_", "CODEX_"))
                    and key.upper() not in {"PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"},
                    "PROVIDER_CONFIG", "Invalid Codex environment reference")
        require(provider.get("requires_openai_auth") or provider.get("base_url"),
                "PROVIDER_CONFIG", "This Codex connection has no endpoint")
        provider.pop("env_key_instructions", None)
        settings["model_providers"] = {selected: provider}
    else:
        require(selected == "openai", "PROVIDER_CONFIG", "Selected provider is unavailable")
    return settings, fingerprint(selected, provider, settings.get("cli_auth_credentials_store"))


def login_identity(response):
    """An API login exposes no account identifier. Its secrets must remain opaque."""
    account = response.get("account") or {}
    billing = billing_type(account.get("type"))
    if billing == "subscription":
        key = account_key("codex", response)
        workspace = (response.get("workspaceRouting") or {}).get("chatgptAccountId")
        require(key and workspace,
                "PROVIDER_LOGIN", "Codex cannot identify the active subscription")
        return fingerprint("subscription", response.get("userId") or key, workspace)
    require(billing == "api" or response.get("requiresOpenaiAuth") is False and not account,
            "PROVIDER_LOGIN", "请先在程序电脑上登录 Codex。")
    return billing


async def source_login(client, selected, home):
    """Read native owner metadata only. No streaming, config dump, tool discovery or thread."""
    async def ignore(*_):
        pass

    rpc = Connection(ignore, ignore, client.rpc_error)
    require(not (home / "environments.toml").exists(), "PROVIDER_CONFIG",
            "Cannot isolate the active Codex executor configuration")
    await rpc.open(client.directory, [*client.executable, "app-server", *FEATURES],
                   env=isolated_environment(home))
    try:
        await rpc.request("initialize", {"clientInfo": {"name": "oea", "version": "1.0"},
                                         "capabilities": {"experimentalApi": True}})
        await rpc.write({"method": "initialized", "params": {}})
        if selected:
            providers = await rpc.request("modelProvider/list", {})
            require(providers["defaultProviderId"] == selected, "LOGIN_CHANGED", "Codex model provider changed")
        return await rpc.request("account/read", {"refreshToken": False})
    finally:
        await rpc.close()


def verify_login_home(home):
    require(home.resolve() == home and not any((home / name).exists() for name in (
        "config.toml", "environments.toml", "AGENTS.md", "AGENTS.override.md", "agents", "hooks.json")),
        "PROVIDER_CONFIG", "The isolated Codex login directory has local work settings")


def login_revision(home):
    # account/read uses a process cache. Only observe file replacement, never
    # open or hash credentials. Keyring changes are reported by Codex itself.
    try:
        info = (home / "auth.json").stat()
    except FileNotFoundError:
        return None
    except OSError:
        raise RuntimeFault("PROVIDER_LOGIN", "Codex login unavailable") from None
    return info.st_ino, info.st_mtime_ns


async def confirm_login(client):
    for home, previous in client.login_revisions.items():
        current = login_revision(home)
        if current == previous:
            continue
        selected = client.model_provider if home == client.owner_home else None
        response = await source_login(client, selected, home)
        require(login_identity(response) == client.source_identity,
                "LOGIN_CHANGED", "The active Codex account changed")
        client.login_revisions[home] = current


def login_home(client, settings):
    owner = client.owner_home
    shared = owner / "oea-workspace"
    shared.mkdir(mode=0o700, exist_ok=True)
    verify_login_home(shared)
    if settings.get("cli_auth_credentials_store", "file") != "file":
        return shared
    # Codex's file store resolves a symbolic link even for atomic refresh.
    # Never open the target, share a hard link, or copy a refresh token.
    private = shared / fingerprint(str(client.directory))
    created = not private.exists()
    if created:
        private.mkdir(mode=0o700)
    verify_login_home(private)
    reference = private / "auth.json"
    target = owner / "auth.json"
    try:
        reference.symlink_to(target)
    except FileExistsError:
        require(reference.is_symlink() and reference.readlink() == target, "PROVIDER_LOGIN",
                "The Codex login reference has changed")
    except OSError as error:
        if created:
            private.rmdir()
        if error.errno not in {errno.EACCES, errno.EPERM, errno.ENOTSUP} and getattr(error, "winerror", None) != 1314:
            raise RuntimeFault("PROVIDER_LOGIN", "Cannot isolate the Codex login") from None
        # Without symlink privileges, the owner signs in once using Codex itself.
        return shared
    client.login_reference = reference
    return private


def inherit_gateway_environment(env, key):
    # One dedicated plugin process serves one projected binding. Let the OS
    # inherit the named variable without looking up its value in the adapter.
    require("OEA_PROJECTED_PROVIDER" in os.environ, "PERMISSION_DENIED", "Expected an isolated worker")
    inherited = os.path.normcase(key)
    for name in tuple(os.environ):
        if name not in env and os.path.normcase(name) != inherited:
            del os.environ[name]
    os.environ.update(env)


async def launch_profile(client, services):
    owner = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
    require(owner.is_dir(), "PROVIDER_LOGIN", "请先在程序电脑上登录 Codex。")
    client.owner_home = owner
    settings, client.profile_identity = model_profile(owner)
    selected = client.model_provider = settings.get("model_provider", "openai")
    provider = settings.get("model_providers", {}).get(selected, {})
    client.login_revisions = {}
    if (not provider or provider.get("requires_openai_auth")) and (
            settings.get("cli_auth_credentials_store", "file") == "file"):
        client.login_revisions[owner] = login_revision(owner)
    source = await source_login(client, selected, owner)
    client.source_identity = login_identity(source)
    home = client.directory / "profile"
    if source.get("requiresOpenaiAuth"):
        home = login_home(client, settings)
        if client.login_revisions and not client.login_reference:
            client.login_revisions[home] = login_revision(home)
    else:
        require(provider and not provider.get("requires_openai_auth"), "LOGIN_CHANGED", "Codex login changed")
        settings["cli_auth_credentials_store"] = "ephemeral"
        verify_login_home(home)
    client.login_home = home
    env = isolated_environment(home)
    env["CODEX_SQLITE_HOME"] = str(client.directory / "profile")
    settings.update(web_search="disabled", analytics={"enabled": False}, check_for_update_on_startup=False,
                    skills={"bundled": {"enabled": False}, "include_instructions": False},
                    projects={str(client.directory): {"trust_level": "trusted"}})
    settings["log_dir"] = str(client.directory / "profile")
    overrides = tuple(arg for key, value in settings.items() for arg in (
        "-c", f"{key}={inline_toml(value)}"))
    config = client.directory / ".codex"
    config.mkdir(mode=0o700, exist_ok=True)
    require(config.resolve() == config, "PERMISSION_DENIED", "Invalid session config path")
    mcp = {}
    await services.open(mcp, env)
    atomic_write(config / "config.toml", tomlkit.dumps(mcp).encode())
    if key := provider.get("env_key"):
        require(not source.get("requiresOpenaiAuth"), "PROVIDER_CONFIG", "Ambiguous Codex authentication")
        inherit_gateway_environment(env, key)
        env = None
    return env, FEATURES + overrides


def inline_toml(value):
    if isinstance(value, dict):
        return "{" + ",".join(f"{json.dumps(k, ensure_ascii=False)}={inline_toml(v)}" for k, v in value.items()) + "}"
    return json.dumps(value, ensure_ascii=False)
