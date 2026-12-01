"""Stage bundled plugin resources for the single CLI installation path."""

from importlib import resources
from pathlib import Path
import shutil
import tempfile

from oea.contracts.errors import require
from oea.contracts.configuration import PROTOCOL_VERSION
from oea.workspace.paths import external_path


CLIENT_SKILLS = {"codex": "oea/skills/orchestrate-everything-with-agents",
                 "antigravity": "oea/skills/orchestrate-everything-with-agents"}


def _bundle(client):
    require(client in CLIENT_SKILLS, "INVALID_REQUEST", "Choose a supported integration client")
    bundled = resources.files("oea").joinpath("integrations", client)
    if not bundled.joinpath(CLIENT_SKILLS[client], "SKILL.md").is_file():
        bundled = Path(__file__).resolve().parents[3] / "integrations" / client
    require(bundled.joinpath(CLIENT_SKILLS[client], "SKILL.md").is_file(),
            "SKILL_UNAVAILABLE", "The installed distribution has no bundle for this client")
    return bundled


def _export(source, output, *, marketplace=False):
    target = external_path(output)
    require(not target.exists(), "TARGET_EXISTS", "Choose a new export directory; existing files are preserved")
    target.parent.mkdir(parents=True, exist_ok=True)
    with resources.as_file(source) as directory, tempfile.TemporaryDirectory(prefix=".oea-export-", dir=target.parent) as temporary:
        staged = Path(temporary) / "package"
        shutil.copytree(directory, staged)
        if marketplace:
            catalog = staged / ".agents" / "plugins" / "marketplace.json"
            catalog.parent.mkdir(parents=True)
            (staged / "marketplace.json").rename(catalog)
        require(not target.exists(), "TARGET_EXISTS", "The export destination appeared while preparing the package")
        staged.rename(target)
    return {"path": str(target), "protocol_version": PROTOCOL_VERSION}


def stage_integration(output: Path, *, client: str):
    """Copy a client's full configuration package, including its Skill and assets."""
    bundled = _bundle(client)
    if client == "antigravity":
        bundled = bundled.joinpath("oea")
    result = _export(bundled, output, marketplace=client == "codex")
    plugin = Path(result["path"]) / "oea" if client == "codex" else Path(result["path"])
    return {**result, "client": client, "plugin_path": str(plugin)}
