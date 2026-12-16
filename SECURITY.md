# Security

This is a personal, local-first platform. The default host binds to loopback. Anyone holding its client token can manage its workspace. Keep the token, local encryption key, provider credentials, MCP secrets and backups private.

The experimental [Android workbench](mobile/README.md) authorizes one phone to access all ordinary projects and sessions, initiate work, change basic agent settings and control supported third-party conversations. Keep the six-digit code and QR code private. Each invitation allows up to five verification attempts, expires after five minutes and is consumed on successful pairing.

[Direct-link protocol 3](docs/mobile.md) uses SRP-6a to verify the code without transmitting it. Internet mode uses a public MQTT broker over TLS for discovery, authentication proofs and encrypted WebRTC session descriptions. The broker and STUN service can observe network metadata such as source IP addresses. Workbench traffic goes directly between devices over a WebRTC data channel. IP mode skips both public services and pins the temporary TLS 1.3 certificate after mutual authentication. The Host keeps its control token local. Stop the link to revoke the phone. Previously accepted OEA tasks keep their own lifecycle.

Third-party processes run as the computer user with the selected project's directory and the provider's own permissions. An OEA workspace binding selects the directory and does not sandbox external CLI tools. Confirm individual operations only after reviewing the request.

Native commands and process Agents use the configured PSEC or Bubblewrap boundary and fail closed when unavailable. Explicit trusted execution, in-process function tools and upstream MCP servers are trusted host extensions; process management alone is not isolation. Keep their code and grants under operator control. Skills, model output, messages and tool results do not grant additional authority. Do not expose the gateway directly to the public internet.

For a suspected vulnerability, use the repository host's private vulnerability reporting feature when available. Otherwise contact a maintainer through an existing private channel before disclosing sensitive details. Do not attach real tokens, populated SQLite files, private documents or customer records to public issues. Include a minimal synthetic reproduction, affected version and observed impact.

The project does not currently promise a fixed security support window. Fixes should preserve existing data and document any required operator action.
