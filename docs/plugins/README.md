# Plugins

OEA plugins package global MCP connections, global Agent Skills and declared OEA capabilities. Packages use Agent Plugins 1.0.0: a root `plugin.json`, optional `mcp.json` and `skills/`, with OEA-specific declarations under `extensions`. Native operations are implemented by the OEA SDK; packages cannot load arbitrary host code. Plugins and MCP registrations are global across all projects; any Skill owned or referenced by a plugin must also remain global.

The workbench groups installed plugins, standalone MCP and standalone Skills under Plugins. Select an installed plugin’s name, or choose **插件设置** from its menu, to open its settings page. You can toggle the plugin, inspect its components and edit an MCP connection there. Third-party packages also support updating from a source. Installing a package does not grant it to every Agent. Bind capabilities explicitly; current revocation applies before each subsequent action. The official Plugin Creator assembles reusable packages, and Agent Factory provides authorized creation of project Agents.

Wrapping a third-party MCP never edits its original configuration or remote server. Existing registrations may be referenced. Editing a referenced connection through a plugin creates a plugin-owned copy and changes only that binding. Removing a plugin retains independently registered components and original files.

Authenticated external controllers manage plugins through the same typed operations as the browser. The control MCP remains an external client connection exposing `platform_guide` and `platform_call`; do not register it as an upstream business MCP. Exact parameters are discoverable from the shared registry.

Models, probes, plugins and created Agents use the existing Run budget and child-work inheritance. Plugins introduce no budget, quota or scheduling mechanism.

The workbench imports a plugin from a folder, ZIP upload or pinned Git source and previews its contents before installation. Catalog sources accept a selected JSON file or HTTPS address. Exported packages can be saved through the browser's system dialog. MCP onboarding can import selected registrations from an existing client configuration or a local `mcp.json`; it excludes the OEA control bridge. **安装客户端插件** supplies the OEA CLI commands. After installing OEA, run `oea install-integration --client codex` or `--client antigravity` to install MCP and Skill together, then reload the client. The installer preserves unrelated settings and backs up an existing OEA integration when replacement is explicitly requested with `--replace`.

## Official creation guidance

Agent Factory first reads its current creation grant and asks which model the manager should use: follow the Agent default or use a named authorized API Box connection. A choice already explicit in the task, including disabling the manager, is retained. An unanswered choice leaves only a draft; an executing Agent uses `wait_for_input` before saving a new definition. A generic manager prompt is refined for the actual responsibility, delegation, communication and verification needs.

The factory distinguishes definition creation, optional instance creation, assignment and verified delivery. Its `create_instance` tool creates main instances; manager instances are created by an authorized controller in a collaborative session. Configuration-only requests start no work. Plugin Creator uses `build_plugin` for a local reference package; portable export is a separate controller operation and never copies credentials or machine-specific configuration.

Bundled Skill source updates are adopted by the registered Skill's `skills.refresh` and expected revision, preserving existing bindings, enablement and older accepted versions. The official plugin identities, operation contracts and package format are unchanged by these instruction updates.

## Module boundaries

`contracts.py` defines package identities and built-in declarations. `packages.py` performs filesystem preparation and portable export without Host or database access. `catalog.py` owns explicit directory refresh and cached discovery. `bindings.py` computes scoped grants and pins accepted components. `service.py` coordinates lifecycle transactions through the existing MCP, Skill and Agent services; `factory.py` supplies run-authorized creation and packaging tools. Host only composes these services.

Updates preserve an accepted Run's component identities while later tasks use the new package. Disabling a plugin revokes subsequent calls to both accepted and current components. Shared registration and ownership changes commit in one transaction. Local wrapping uses existing references; portable export emits configuration templates without local endpoints, credentials or executable paths.
