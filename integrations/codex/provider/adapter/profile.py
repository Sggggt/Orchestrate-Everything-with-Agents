"""Build a session-specific Codex profile from the running computer's model settings."""

import hashlib
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

import tomlkit
import httpx

from oea.contracts.errors import RuntimeFault, require


MODEL_OPTIONS = (
    "model", "model_provider", "model_reasoning_effort", "model_reasoning_summary",
    "model_context_window", "model_auto_compact_token_limit", "model_verbosity",
    "service_tier", "personality", "approval_policy", "approvals_reviewer",
)
CONNECTION_OPTIONS = {
    "name", "base_url", "wire_api", "env_key", "env_key_instructions", "request_max_retries",
    "stream_max_retries", "stream_idle_timeout_ms", "supports_websockets", "requires_openai_auth",
}


def model_profile():
    """Only the active named Responses provider may supply a credential to its native CLI."""
    source = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    try:
        with source.open("rb") as stream:
            original = tomllib.load(stream)
    except FileNotFoundError:
        original = {}
    except (OSError, tomllib.TOMLDecodeError):
        raise RuntimeFault("PROVIDER_CONFIG", "Cannot read Codex model settings") from None
    require(not original.get("profile"), "PROVIDER_CONFIG", "Use the active Codex base profile")
    settings = {k: original[k] for k in MODEL_OPTIONS if k in original}
    selected = settings.get("model_provider", "openai")
    provider = original.get("model_providers", {}).get(selected)
    if not provider:
        require(selected == "openai", "PROVIDER_CONFIG", "Selected provider is unavailable")
        # Never convert a desktop subscription into a separately billed API session.
        require(original.get("forced_login_method") == "api" and os.getenv("OPENAI_API_KEY"),
                "PROVIDER_LOGIN", "Configure an API login for shared Codex sessions")
        require(not os.getenv("OPENAI_BASE_URL") and not original.get("openai_base_url"),
                "PROVIDER_CONFIG", "Use a named provider for a custom endpoint")
        value = os.environ["OPENAI_API_KEY"]
        settings.update(cli_auth_credentials_store="ephemeral", forced_login_method="api")
        return settings, {"OPENAI_API_KEY": value}, hashlib.sha256(("openai\0" + value).encode()).hexdigest()
    require(isinstance(provider, dict) and provider.keys() <= CONNECTION_OPTIONS and
            provider.get("wire_api", "responses") == "responses" and not provider.get("requires_openai_auth"),
            "PROVIDER_CONFIG", "Unsupported provider authentication or connection settings")
    endpoint = urlsplit(provider.get("base_url") or "")
    require(endpoint.hostname and not endpoint.username and not endpoint.password and not endpoint.query
            and not endpoint.fragment and (endpoint.scheme == "https" or
            endpoint.scheme == "http" and endpoint.hostname in {"localhost", "127.0.0.1", "::1"}),
            "PROVIDER_CONFIG", "Select a secure model endpoint")
    key = provider.get("env_key") or ""
    require(re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", key) and not key.upper().startswith("OEA_")
            and key.upper() not in {"PATH", "HOME", "USERPROFILE", "CODEX_HOME", "APPDATA", "LOCALAPPDATA"},
            "PROVIDER_CONFIG", "Use a named model credential")
    value = os.environ.get(key)
    require(value, "PROVIDER_LOGIN", "The selected Codex credential is not available")
    settings["model_providers"] = {selected: provider}
    identity = hashlib.sha256("\0".join((selected, provider["base_url"], value)).encode()).hexdigest()
    return settings, {key: value}, identity


def isolated_environment(home):
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG"}}
    env.update(CODEX_HOME=str(home), HOME=str(home), USERPROFILE=str(home),
               APPDATA=str(home), LOCALAPPDATA=str(home))
    return env


async def connection_models(settings, credentials):
    """Use the authenticated catalog. Codex can return bundled models for a named server."""
    selected = settings.get("model_provider", "openai")
    provider = settings.get("model_providers", {}).get(selected)
    url = provider["base_url"] if provider else "https://api.openai.com/v1"
    key = next(iter(credentials.values()))
    try:
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
            result = await client.get(url.rstrip("/") + "/models", headers={"Authorization": "Bearer " + key})
            result.raise_for_status()
            listing = result.json()
    except (httpx.HTTPError, ValueError):
        raise RuntimeFault("PROVIDER_LOGIN", "Cannot verify the Codex model connection") from None
    require(isinstance(listing, dict) and isinstance(listing.get("data"), list),
            "PROVIDER_CONFIG", "Invalid Codex model catalog")
    models = tuple(dict.fromkeys(item["id"] for item in listing["data"] if isinstance(item, dict)
                                and isinstance(item.get("id"), str) and item["id"].strip()))
    require(models, "PROVIDER_CONFIG", "No models available for the selected connection")
    return models


async def launch_profile(home, services):
    settings, credentials, identity = model_profile()
    selected = settings.get("model_provider", "openai")
    provider = settings.get("model_providers", {}).get(selected)
    models = await connection_models(settings, credentials)
    require(not settings.get("model") or settings["model"] in models,
            "PROVIDER_CONFIG", "The configured Codex model is not offered by this connection")
    settings["web_search"] = "disabled"
    # The session's load_skill catalog belongs to the project computer.
    settings["skills"] = {"bundled": {"enabled": False}, "include_instructions": False}
    settings["analytics"] = {"enabled": False}
    settings["check_for_update_on_startup"] = False
    config = home / "config.toml"
    require(not config.is_symlink(), "PERMISSION_DENIED", "Invalid profile file")
    env = isolated_environment(home)
    if provider:
        env.update(credentials)
    await services.open(settings, env)
    config.write_text(tomlkit.dumps(settings), encoding="utf-8")
    return env, selected, identity, None if provider else credentials["OPENAI_API_KEY"], models
