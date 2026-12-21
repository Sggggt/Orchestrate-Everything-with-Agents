"""Declarative provider discovery. Plugin code is only imported in a worker."""

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from oea.contracts.errors import RuntimeFault, require
from oea.workspace.paths import user_home


ROOT = Path(__file__).resolve().parent
# Client files are distribution data. Never search the project, user plugin folders or PATH for a catalog.
INTEGRATIONS = ROOT.parents[2] / "oea-integrations"
if ROOT.parents[2].name == "src" and (ROOT.parents[3] / "pyproject.toml").is_file():
    INTEGRATIONS = ROOT.parents[3] / "integrations"
CATALOG = json.loads((INTEGRATIONS / "catalog.json").read_text(encoding="utf-8"))
BUNDLED_ROOTS = {product: INTEGRATIONS / product / "provider" for product in CATALOG["providers"]}
BUNDLED = {}
for product, directory in BUNDLED_ROOTS.items():
    manifest = json.loads((directory / "plugin.json").read_text(encoding="utf-8"))
    if manifest["name"] != "provider-" + product or manifest["extensions"]["org.oea"]["agent_provider"]["id"] != product:
        raise ValueError(f"Invalid bundled provider identity: {product}")
    BUNDLED[manifest["name"]] = manifest


class ClientIntegration(BaseModel):
    """Only packaged manifests may specify local installation destinations."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    layout: Literal["marketplace_toml", "directory_json"]
    profile: str
    profile_env: str | None = None
    configuration: str
    mcp_file: str
    destination: str
    legacy_cache: str | None = None
    marketplace_file: str | None = None

    @property
    def marketplace(self):
        return self.layout == "marketplace_toml"

    @property
    def folder(self):
        override = os.environ.get(self.profile_env) if self.profile_env else None
        return Path(override) if override else Path.home() / self.profile


CLIENTS = {}
for manifest in BUNDLED.values():
    extension = manifest["extensions"]["org.oea"]
    if "client_integration" in extension:
        product = extension["agent_provider"]
        CLIENTS[product["id"]] = ClientIntegration(name=product["name"], **extension["client_integration"])


class LaunchMode(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,47}$")
    name: str = Field(min_length=1, max_length=48)
    description: str = Field(min_length=1, max_length=256)


class ProviderSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    protocol: Literal[1]
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,53}$")
    name: str = Field(min_length=1, max_length=60, pattern=r"^[\w .+-]+$")
    thread_metadata: list[list[str]] = Field(default_factory=list, max_length=8)
    capabilities: list[Literal["stop", "approve", "controls", "context_window", "images"]] = Field(default_factory=list)
    launch_modes: list[LaunchMode] = Field(default_factory=list, max_length=12)
    executable: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    isolated: bool = False
    home_tool: bool = False
    windows_npm: str | None = Field(default=None, pattern=r"^[@a-zA-Z0-9*_/.-]+$")

    def matches(self, name):
        return name.casefold() in (self.id, self.name.casefold())


def parse(manifest, root=None):
    value = manifest.get("extensions", {}).get("org.oea", {}).get("agent_provider")
    if value is None:
        return None
    try:
        spec = ProviderSpec.model_validate(value)
    except ValidationError:
        raise RuntimeFault("INVALID_PLUGIN", "Invalid Agent Provider declaration") from None
    require(manifest["name"] == "provider-" + spec.id and spec.name.strip() == spec.name and
            all(1 <= len(path) <= 4 and all(0 < len(key) <= 128 for key in path)
                for path in spec.thread_metadata), "INVALID_PLUGIN", "Invalid provider identity or metadata path")
    require(len({mode.id for mode in spec.launch_modes}) == len(spec.launch_modes),
            "INVALID_PLUGIN", "Launch mode IDs must be unique")
    if spec.windows_npm:
        require(all(part not in ("", ".", "..") and "**" not in part for part in spec.windows_npm.split("/")),
                "INVALID_PLUGIN_PATH", "Use a relative npm binary directory")
    if root is not None:
        entry = root / "provider.py"
        require(entry.is_file() and entry.resolve() == entry, "INVALID_PLUGIN_PATH", "Missing local provider.py")
    return spec


def command(spec):
    """Find a native binary without running plugin code, shell shims or project commands."""
    if not spec.executable:
        return ()
    paths = [Path(p) for p in os.get_exec_path() if Path(p).is_absolute()]
    if spec.home_tool:
        paths.insert(0, user_home() / "tools" / spec.id)
    binary = spec.executable + (".exe" if os.name == "nt" else "")
    for base in paths:
        path = base / binary
        if path.is_file() and os.access(path, os.X_OK):
            return (str(path),)
    if os.name == "nt" and spec.windows_npm:
        for base in paths:
            if (base / (spec.executable + ".cmd")).is_file():
                for path in (base / "node_modules").glob(spec.windows_npm + "/" + binary):
                    if path.is_file():
                        return (str(path),)
    return None


def metadata_id(spec, fields):
    for path in spec["thread_metadata"]:
        value = fields
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        if isinstance(value, str) and 0 < len(value) <= 256 and value.isprintable():
            return value
    return None
