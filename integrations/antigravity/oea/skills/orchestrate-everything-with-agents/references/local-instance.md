# Local installation reference

Read `host.status` to confirm the connected host and protocol. Keep verified interpreter, state-directory and connection settings only in the installed local copy; do not put secrets here.

The source distribution provides `docs/sdk.md`, `docs/modules.md`, and `examples/`. An existing host is accessed through `PlatformClient`; a new standalone Agent explicitly owns an external state directory.

After installing OEA, run `oea install-integration --client antigravity`, then reload Antigravity. The command installs MCP and the complete Skill together and binds the installed OEA executable and selected Host state. Use `--data-dir` to select another existing Host. For a differing existing integration, close the client and use `--replace` to back it up and replace it. The workbench's client installation dialog uses the same installer.
