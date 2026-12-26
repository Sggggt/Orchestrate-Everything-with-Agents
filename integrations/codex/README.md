# OEA plugin for Codex

Install OEA first, then install its complete client plugin with one OEA CLI command:

```sh
oea install-integration --client codex
```

The command installs the bundled MCP and complete Skill, registers the local OEA marketplace, writes the versioned installed plugin cache and merges only the OEA plugin settings into Codex config.toml. Replacement backs up an older unversioned local cache before removing it from active discovery. It does not require a separate Codex CLI or a manual Install action. Reload Codex after installation, then ask OEA to read host.status. OEA's Host must be running for that connection check; plugin installation itself works offline and starts no Host or model.

The installed MCP pins this OEA runtime and data directory. Use `--data-dir EXISTING_STATE_DIRECTORY` for a custom Host. Codex profiles follow CODEX_HOME or the standard ~/.codex directory. Other client settings and explicit plugin enable/disable choices are retained.

Repeating an unchanged installation is a no-op. If a different OEA plugin or an older manual OEA MCP/Skill already exists, the command reports the conflict. Run with `--replace` only when you want to back up and replace those OEA integration files. Backups remain outside active plugin discovery; unrelated MCP services and client settings are preserved. Installing files is distinct from client reload, connection and business execution.

This plugin uses the [documented Codex plugin format, cache layout and plugin activation settings](https://developers.openai.com/plugins/build/plugins). The old standalone export, batch-script installation and independent Web configuration writer are removed; the workbench now invokes the shared installer directly.

The workbench MCP page also offers **Install client plugin**. Its install icon calls the same installer; confirmed replacement creates backups. Close the client before replacing an occupied plugin, then reload it after installation.

Sign in to Codex on the computer. On Windows, OEA looks for the installed desktop app first and can use a standalone CLI. On Linux, install the CLI on the Host. Bind a directory to your OEA project and pair the phone in the workbench. The phone connects to the OEA Host, which uses Codex App Server to open the conversation. Discover [device and sharing operations](../../docs/peer/README.md) with `platform_guide` in the `peers` area of the control MCP.
