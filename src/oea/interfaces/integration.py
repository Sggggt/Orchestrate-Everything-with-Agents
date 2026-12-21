"""Stage bundled plugin resources for the single CLI installation path."""

from pathlib import Path
import shutil
import tempfile

from oea.contracts.errors import require
from oea.contracts.configuration import PROTOCOL_VERSION
from oea.workspace.paths import external_path
from oea.plugins.providers.catalog import CLIENTS, INTEGRATIONS


SKILL = "oea/skills/orchestrate-everything-with-agents"


def _bundle(client):
    require(client in CLIENTS, "INVALID_REQUEST", "Choose a supported integration client")
    bundled = INTEGRATIONS / client
    require(bundled.joinpath(SKILL, "SKILL.md").is_file(),
            "SKILL_UNAVAILABLE", "The installed distribution has no bundle for this client")
    return bundled


def _export(source, output, *, marketplace_file=None):
    target = external_path(output)
    require(not target.exists(), "TARGET_EXISTS", "Choose a new export directory; existing files are preserved")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".oea-export-", dir=target.parent) as temporary:
        staged = Path(temporary) / "package"
        if marketplace_file:
            shutil.copytree(source / "oea", staged / "oea")
            catalog = staged / marketplace_file
            catalog.parent.mkdir(parents=True)
            shutil.copyfile(source / "marketplace.json", catalog)
        else:
            shutil.copytree(source / "oea", staged)
        require(not target.exists(), "TARGET_EXISTS", "The export destination appeared while preparing the package")
        staged.rename(target)
    return {"path": str(target), "protocol_version": PROTOCOL_VERSION}


def stage_integration(output: Path, *, client: str):
    """Copy a client's full configuration package, including its Skill and assets."""
    bundled = _bundle(client)
    result = _export(bundled, output, marketplace_file=CLIENTS[client].marketplace_file)
    plugin = Path(result["path"]) / "oea" if CLIENTS[client].marketplace else Path(result["path"])
    return {**result, "client": client, "plugin_path": str(plugin)}
