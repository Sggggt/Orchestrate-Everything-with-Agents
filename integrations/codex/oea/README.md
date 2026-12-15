# Orchestrate Everything with Agents

After installing OEA, run `oea install-integration --client codex` to install this MCP + Skill plugin. Reload Codex, start OEA's Host if needed and ask the plugin to read host.status. Plugin installation needs no model call, no separate client CLI and no manual MCP or Skill setup.

The package contains the portable manifest, OEA MCP template, complete orchestration Skill, logo and license. The CLI installs and activates the local plugin through documented Codex profile settings, preserving explicit enable/disable and tool policies. Local installation binds the user's current OEA runtime and selected data directory; the distributed package contains no paths, credentials or Host state.

New Agent creation defaults to direct management with one ordinary instance. Manager mode is configured only when explicitly requested. Configuration checks, accepted work and real business correctness are separate results.

The workbench MCP page also offers **Install client plugin**. Its install icon calls the same installer; confirmed replacement creates backups. Close the client before replacing an occupied plugin, then reload it after installation.

To use Codex conversations on Android, sign in to the Codex CLI on the computer and bind a directory to the OEA project. The phone connects through Codex App Server. Pairing is managed in the OEA workbench. The control MCP has no device management tools.

OEA also serves as collaboration infrastructure for multiple third-party Agent products. Explicitly join a chosen chat with members.join, then exchange directed messages using external member IDs. Disconnection keeps deliveries; members.leave stops new ones. Chat membership is independent of management authority. The installed MCP declares the product name through OEA_CLIENT_PRODUCT; generic clients fall back to MCP client information.
