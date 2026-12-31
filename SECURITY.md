# Security

This is a personal, local-first platform. The default host binds to loopback. Anyone holding its client token can manage its workspace. Keep the token, local encryption key, provider credentials, MCP secrets and backups private.

The [Android workbench](mobile/README.md) supports personal and teammate phones. Personal phones can be limited to selected projects. Teammate phones follow project sharing and per-assistant chat and group mention permissions. Only the project computer manages OEA Agent definitions, models and workspaces. Keep the QR code and copied invitation private. They contain the Host’s connection details and a six-digit secret. Each invitation allows up to five proof attempts, expires after five minutes and is consumed on successful pairing.

[Direct-link protocol 4](docs/mobile.md) uses end-to-end encrypted iroh QUIC. SRP-6a verifies the invitation secret without sending it over the link. Reconnection requires the paired phone’s endpoint key and device credential. The Host keeps its control token local. If you select **记住此电脑**, Android encrypts the pairing with an Android Keystore key.

**Automatic** uses public discovery and relays. These services can observe connection metadata such as endpoint identifiers or IP addresses. A relay forwards encrypted packets and cannot read workbench messages. **Custom relay** uses the configured relays without public endpoint discovery. **Direct only** uses neither. Stop the link on the computer to revoke access, including when the phone is offline. Previously accepted OEA tasks keep their own lifecycle.

With experimental remote work, the program computer runs a trusted client and holds its login. The program and model service receive messages, requested file excerpts and tool results. The project computer authorizes and runs project actions including file access, commands and network tools. A failed connection does not move work to the program computer.

Local third-party processes run as the computer user with the selected project's directory and the provider's own permissions. An OEA workspace binding selects the directory and does not sandbox external CLI tools. Confirm individual operations only after reviewing the request.

Native commands and process Agents use the configured PSEC or Bubblewrap boundary and fail closed when unavailable. Explicit trusted execution, in-process function tools and upstream MCP servers are trusted host extensions; process management alone is not isolation. Keep their code and grants under operator control. Skills, model output, messages and tool results do not grant additional authority. Do not expose the gateway directly to the public internet.

For a suspected vulnerability, use the repository host's private vulnerability reporting feature when available. Otherwise contact a maintainer through an existing private channel before disclosing sensitive details. Do not attach real tokens, populated SQLite files, private documents or customer records to public issues. Include a minimal synthetic reproduction, affected version and observed impact.

The project does not currently promise a fixed security support window. Fixes should preserve existing data and document any required operator action.

## Android updates

The app contacts GitHub Releases separately from workbench discovery, including in direct-only mode. GitHub can see network metadata. Update requests carry no OEA credentials. The app checks a newer package against the release digest and the installed app’s signing certificate before opening the Android installer. The installer requires user confirmation. The release key stays outside the repository and CI.
