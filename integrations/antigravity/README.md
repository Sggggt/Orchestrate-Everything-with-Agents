# OEA plugin for Antigravity

Install OEA first, then run:

```sh
oea install-integration --client antigravity
```

The OEA command installs the native plugin under ~/.gemini/config/plugins/oea, including MCP, complete Skill, logo and license. It requires neither a separate agy CLI nor a batch script. Reload Antigravity to load it. Plugin installation works offline and creates no OEA Host or model Run; start the OEA Host before checking the connection through host.status.

Use --data-dir for a custom Host. The installed MCP pins the OEA runtime and selected data directory. Existing native enable/disable preferences and unrelated client configuration remain intact. An unchanged repeat is a no-op. A different plugin or older manual OEA MCP/Skill causes an explicit conflict; --replace backs up those files before replacement and leaves unrelated services alone. A failed write rolls back the installer-owned changes.

The plugin follows Antigravity's [documented manual plugin discovery location](https://antigravity.google/docs/plugins#manual-plugin-installation). The old split setup, standalone exports and batch-script installation entry are removed. No public marketplace listing is implied.

The workbench MCP page also offers **Install client plugin**. Its install icon calls the same installer; confirmed replacement creates backups. Close the client before replacing an occupied plugin, then reload it after installation.

Install and sign in to the Antigravity CLI on the computer. Bind a directory to your OEA project and pair the phone in the workbench. The phone connects to the OEA Host, which uses Antigravity ACP to open the conversation. Discover [device and sharing operations](../../docs/peer/README.md) with `platform_guide` in the `peers` area of the control MCP.
