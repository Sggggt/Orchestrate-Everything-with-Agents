# Release notes

For a release with Android, build the client from the same source, sign it outside the repository and verify the APK. Pass its SHA-256 as `android_sha256` when dispatching **Release packages** on the matching tag. The workflow includes the digest in `SHA256SUMS`. Attach the signed `oea-mobile-<version>.apk` to the draft and check every download against the manifest before publishing. The signing key stays on the signing machine.

Product versions are independent of control protocol, OAP, state schema, graph format and native SDK versions. Each note records the contracts affected by that version. Installation packages are available from the [OEA 4.7.1 release](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.7.1). The 4.6.0 source milestone is first packaged in 4.6.1. The 4.1.1 changes were first packaged in 4.1.2.

| Version | Notes |
| --- | --- |
| 4.7.1 | [Direct internet connections and six-digit pairing](4.7.1.md) |
| 4.7.0 | [Experimental Android workbench and coding agent conversations](4.7.0.md) |
| 4.6.3 | [Archive and delete managed workspaces](4.6.3.md) |
| 4.6.2 | [Summary model and body-length settings](4.6.2.md) |
| 4.6.1 | [Host environments and shared-file distribution](4.6.1.md) |
| 4.6.0 | [Host development environments and managed shared files](4.6.0.md) |
| 4.5.0 | [Context management and a simpler desktop workbench](4.5.0.md) |
| 4.4.1 | [Request-local node guidance and conversation sources](4.4.1.md) |
| 4.4.0 | [External chat collaboration and registered external identities](4.4.0.md) |
| 4.3.2 | [Chinese/English and light/dark display preferences](4.3.2.md) |
| 4.3.1 | [Session-scoped overview instance selection](4.3.1.md) |
| 4.3.0 | [Isolated workflows and directed Agent or human replies](4.3.0.md) |
| 4.2.0 | [Fixed managers, configuration-selected system guidance and available recipients](4.2.0.md) |
| 4.1.3 | [One-click client installation and documentation consistency](4.1.3.md) |
| 4.1.2 | [Native client plugins and CLI installation](4.1.2.md) |
| 4.1.1 | [Directed messages and manager configuration](4.1.1.md) |
| 4.1.0 | [Workbench setup and global capabilities](4.1.0.md) |
| 4.0.1 | [Model protocols and state upgrades](4.0.1.md) |
| 4.0.0 | [API Box, plugins and Agent creation](4.0.0.md) |
| 3.4.6 | [Changes](3.4.6.md) |
| 3.4.5 | [Changes](3.4.5.md) |
| 3.4.4 | [Changes](3.4.4.md) |
| 3.4.3 | [Changes](3.4.3.md) |
| 3.4.2 | [Changes](3.4.2.md) |

See [installation and offline upgrades](../getting-started.md#update-tool) before changing an existing installation.
