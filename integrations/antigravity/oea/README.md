# OEA plugin for Antigravity

Install OEA first, then run:

```sh
oea install-integration --client antigravity
```

The OEA command installs the native plugin under ~/.gemini/config/plugins/oea, including MCP, complete Skill, logo and license. It requires neither a separate agy CLI nor a batch script. Reload Antigravity to load it. Plugin installation works offline and creates no OEA Host or model Run; start the OEA Host before checking the connection through host.status.

Use --data-dir for a custom Host. The installed MCP pins the OEA runtime and selected data directory. Existing native enable/disable preferences and unrelated client configuration remain intact. An unchanged repeat is a no-op. A different plugin or older manual OEA MCP/Skill causes an explicit conflict; --replace backs up those files before replacement and leaves unrelated services alone. A failed write rolls back the installer-owned changes.

The plugin follows Antigravity's [documented manual plugin discovery location](https://antigravity.google/docs/plugins#manual-plugin-installation). The old split setup, standalone exports and batch-script installation entry are removed. No public marketplace listing is implied.

The workbench MCP page also offers **Install client plugin**. Its install icon calls the same installer; confirmed replacement creates backups. Close the client before replacing an occupied plugin, then reload it after installation.

To use Antigravity conversations on Android, sign in to the Antigravity CLI on the computer and bind a directory to the OEA project. The phone connects through Antigravity ACP. Pairing is managed in the OEA workbench. The control MCP has no device management tools.

OEA also serves as collaboration infrastructure for multiple third-party Agent products. Explicitly join a chosen chat with members.join, then exchange directed messages using external member IDs. Disconnection keeps deliveries; members.leave stops new ones. Chat membership is independent of management authority. The installed MCP declares the product name through OEA_CLIENT_PRODUCT; generic clients fall back to MCP client information.
