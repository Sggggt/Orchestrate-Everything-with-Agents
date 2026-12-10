"""TOML workspace documents reuse the same typed configuration contracts."""

from typing import Literal

import tomlkit
from pydantic import ValidationError
from tomlkit.exceptions import ParseError

from oea.contracts.configuration import ProjectWorkspace, Workspace
from oea.contracts.errors import RuntimeFault, require
from oea.contracts.schema_validation import parameter_errors


WorkspaceKind = Literal["workspace", "project_workspace"]


def workspace_value(kind, value):
    model = Workspace if kind == "workspace" else ProjectWorkspace
    try:
        return model.model_validate(value)
    except ValidationError as error:
        raise RuntimeFault("INVALID_REQUEST", "Workspace configuration does not match its schema",
                           details={"errors": parameter_errors(error)}) from None


class ConfigurationFiles:
    @staticmethod
    async def render(kind: WorkspaceKind, value: dict):
        """Render one workspace as config.toml without changing saved settings."""
        settings = workspace_value(kind, value)
        document = tomlkit.document()
        document.add(tomlkit.comment("OEA workspace configuration. Apply changes through project or Agent settings."))
        document.add(tomlkit.comment("Omitted Agent fields inherit project defaults; explicit write_scope selects its own write grants."))
        document.add(tomlkit.comment("New defaults: host reads and development environment, network allowed, custom write directories."))
        document.add("workspace", settings.model_dump(mode="json", exclude_none=True))
        return {"filename": "config.toml", "content": tomlkit.dumps(document)}

    @staticmethod
    async def parse(kind: WorkspaceKind, content: str):
        """Validate a TOML workspace; persistence uses the original save operation."""
        require(len(content.encode("utf-8")) <= 2 * 1024 * 1024, "PAYLOAD_TOO_LARGE", "Configuration exceeds 2 MiB")
        try:
            document = tomlkit.parse(content)
        except ParseError as error:
            raise RuntimeFault("INVALID_REQUEST", "Configuration is not valid TOML",
                               details={"line": error.line, "column": error.col}) from None
        require(set(document) == {"workspace"} and isinstance(document["workspace"], dict),
                "INVALID_REQUEST", "Use a single [workspace] section for this configuration")
        settings = workspace_value(kind, document["workspace"].unwrap())
        return {"value": settings.model_dump(mode="json")}
