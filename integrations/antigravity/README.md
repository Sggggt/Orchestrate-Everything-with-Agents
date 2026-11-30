# Antigravity integration

OEA 4.1.0 and later include this configuration package alongside the Codex Skill. Export it into a new directory outside the source checkout:

```sh
oea export-integration --client antigravity --output EXTERNAL_PACKAGE_DIRECTORY
```

The exported directory contains `plugin.json`, `mcp_config.json`, `assets/` and `skills/orchestrate-everything-with-agents/`, preserving the source package layout. Register the exported package using the client's integration configuration. The included MCP command is `oea mcp`, which connects to the existing OEA host. No state, credentials or registered business services are embedded in the package.

For only the Skill, use `oea export-skill --client antigravity --output EXTERNAL_SKILL_DIRECTORY`. The original `export-skill` command without a client selector continues to export the Codex Skill. Exports preserve existing directories and local instructions by refusing an occupied destination.

The workbench can merge the OEA server into the current Antigravity configuration at `~/.gemini/config/mcp_config.json` and install the Skill at `~/.gemini/config/skills/orchestrate-everything-with-agents/`. These are the current [customization discovery locations](https://antigravity.google/docs/customization-discovery/). Select another destination when your installation uses a custom configuration root. Existing client services and local Skill files are preserved; reload Antigravity after updating its configuration.
