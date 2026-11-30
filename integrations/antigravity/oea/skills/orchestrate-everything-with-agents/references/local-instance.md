# Local installation reference

Read `host.status` to confirm the connected host and protocol. Keep verified interpreter, state-directory and connection settings only in the installed local copy; do not put secrets here.

The source distribution provides `docs/sdk.md`, `docs/modules.md`, and `examples/`. An existing host is accessed through `PlatformClient`; a new standalone Agent explicitly owns an external state directory.

To install this plugin in Antigravity, copy `integrations/antigravity/oea` to `~/.gemini/config/plugins/oea`. If Antigravity does not inherit `oea` from `PATH`, replace `"command": "oea"` in the installed copy's `mcp_config.json` with the absolute `oea` executable path (and add `--data-dir` if connecting to an isolated state directory).
