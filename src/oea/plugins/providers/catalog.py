"""Declarative provider discovery. Plugin code is only imported in a worker."""

import json
import hashlib
import os
import shutil
from functools import lru_cache
from pathlib import Path
import struct
from typing import Literal
import zlib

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


def projection_supported(spec, root):
    """Only packaged adapters or the exact published optional ACP sources can run projected."""
    if spec.protocol != 2:
        return False
    if spec.id in BUNDLED_ROOTS:
        return root == BUNDLED_ROOTS[spec.id]
    expected = CATALOG["projection_digests"].get(spec.id)
    if expected is None:
        return False
    fingerprint = hashlib.sha256()
    for relative in sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()):
        path = root / relative
        if path.resolve() != path:
            return False
        data = path.read_bytes()
        if path.suffix in {".py", ".txt", ".json"} or relative == "LICENSE":
            data = data.replace(b"\r\n", b"\n")
        fingerprint.update(relative.encode() + b"\0" + hashlib.sha256(data).digest())
    return fingerprint.hexdigest() == expected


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
    protocol: Literal[1, 2]
    native_id: Literal["thread_id", "conversation_id", "session_id"] | None = None
    logo: Literal["logo.png"] | None = None
    presentation: Literal["workspace", "editor", "terminal", "canvas", "classic"] = "workspace"
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,53}$")
    name: str = Field(min_length=1, max_length=60, pattern=r"^[\w .+-]+$")
    thread_metadata: list[list[str]] = Field(default_factory=list, max_length=8)
    capabilities: list[Literal["stop", "approve", "controls", "context_window", "images", "children"]] = Field(default_factory=list)
    launch_modes: list[LaunchMode] = Field(default_factory=list, max_length=12)
    executable: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    isolated: bool = False
    home_tool: bool = False
    windows_npm: str | None = Field(default=None, pattern=r"^[@a-zA-Z0-9*_/.-]+$")

    def matches(self, name):
        return name.casefold() in (self.id, self.name.casefold())


def read_logo(root):
    """Only a bounded self-contained PNG can cross the web asset boundary."""
    path = root / "logo.png"
    require(path.is_file() and path.resolve() == path and path.stat().st_size <= 256 * 1024,
            "INVALID_PLUGIN_PATH", "Provide a local logo.png up to 256 KiB")
    data = path.read_bytes()
    require(data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and
            data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82") and len(data) > 45,
            "INVALID_PLUGIN", "Invalid provider logo")
    width, height = struct.unpack_from(">II", data, 16)
    require(0 < width <= 1024 and 0 < height <= 1024, "INVALID_PLUGIN", "Logo dimensions exceed 1024 pixels")
    cursor, pixels = 8, False
    while cursor < len(data):
        require(cursor + 12 <= len(data), "INVALID_PLUGIN", "Invalid PNG chunk")
        end = cursor + 8 + int.from_bytes(data[cursor:cursor+4], "big")
        require(end + 4 <= len(data) and zlib.crc32(data[cursor+4:end]) == int.from_bytes(data[end:end+4], "big"),
                "INVALID_PLUGIN", "Invalid PNG checksum")
        pixels |= data[cursor+4:cursor+8] == b"IDAT" and end > cursor + 8
        cursor = end + 4
    require(pixels, "INVALID_PLUGIN", "Missing PNG image")
    return data


def parse(manifest, root=None):
    value = manifest.get("extensions", {}).get("org.oea", {}).get("agent_provider")
    if value is None:
        return None
    try:
        spec = ProviderSpec.model_validate(value)
    except ValidationError:
        raise RuntimeFault("INVALID_PLUGIN", "Invalid Agent Provider declaration") from None
    if spec.protocol == 2:
        require(spec.native_id and spec.logo, "INVALID_PLUGIN", "Agent Provider v2 requires native_id and logo.png")
    else:
        # Existing v1 registrations remain readable after an upgrade. New packages must identify their sessions.
        require(root is None and not spec.native_id and not spec.logo,
                "INVALID_PLUGIN", "Install an Agent Provider v2 package with a native ID and product logo")
    require(manifest["name"] == "provider-" + spec.id and spec.name.strip() == spec.name and
            all(1 <= len(path) <= 4 and all(0 < len(key) <= 128 for key in path)
                for path in spec.thread_metadata), "INVALID_PLUGIN", "Invalid provider identity or metadata path")
    require(len({mode.id for mode in spec.launch_modes}) == len(spec.launch_modes),
            "INVALID_PLUGIN", "Launch mode IDs must be unique")
    if spec.windows_npm:
        require(all(part not in ("", ".", "..") and "**" not in part for part in spec.windows_npm.split("/")),
                "INVALID_PLUGIN_PATH", "Use a relative npm binary directory")
    if root is not None:
        read_logo(root)
        entry = root / "provider.py"
        require(entry.is_file() and entry.resolve() == entry, "INVALID_PLUGIN_PATH", "Missing local provider.py")
    return spec


@lru_cache(maxsize=1)
def _codex_desktop():
    """Resolve the current user's registered desktop package without launching PowerShell."""
    import ctypes as ct
    api = ct.WinDLL("kernel32")
    family = "OpenAI.Codex_2p2nqsd0c76g0"
    count, size = ct.c_uint32(), ct.c_uint32()
    find = api.GetPackagesByPackageFamily
    if find(family, ct.byref(count), None, ct.byref(size), None) != 122:  # ERROR_INSUFFICIENT_BUFFER
        return None
    names, buffer = (ct.c_wchar_p * count.value)(), ct.create_unicode_buffer(size.value)
    if find(family, ct.byref(count), names, ct.byref(size), buffer):
        return None
    for name in sorted(names[:count.value], key=lambda n: tuple(map(int, n.split("_")[1].split("."))), reverse=True):
        length = ct.c_uint32()
        if api.GetPackagePathByFullName(name, ct.byref(length), None) != 122:
            continue
        path = ct.create_unicode_buffer(length.value)
        if not api.GetPackagePathByFullName(name, ct.byref(length), path):
            binary = Path(path.value) / "app/resources/codex.exe"
            if binary.is_file():
                return binary
    return None


def command(spec):
    """Find a native binary without running plugin code, shell shims or project commands."""
    if os.name == "nt" and spec.id == "codex" and spec.executable == "codex":
        binary = _codex_desktop()
        if binary and not binary.is_file():
            _codex_desktop.cache_clear()
            binary = _codex_desktop()
        if binary:
            return (str(binary),)
    if spec.id == "deepseek-harness" and not spec.executable:
        if os.name == "nt":
            base = os.environ.get("LOCALAPPDATA")
            if not base or not Path(base).is_absolute():
                return None
            app = Path(base) / "Programs/DeepSeek Harness"
            # An empty tuple asks the signed-off adapter to start its bundled Electron runtime.
            return () if (app / "DeepSeek Harness.exe").is_file() and (app / "resources/app.asar").is_file() else None
        executable = shutil.which("dsh")
        return (executable,) if executable and Path(executable).is_absolute() else None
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
