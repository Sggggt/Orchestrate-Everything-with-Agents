# Release notes

From 5.1.1 onward the public desktop assets are Windows and Linux Setup files. The other attachments are the signed Android APK, update manifest, client plugin archive and SHA256SUMS. Use the [desktop download migration guide](desktop-downloads.md) for retired 5.1.1 URLs and source versions. From 5.1.2 onward a single tag supplies the app, Setup tools, plugins and Android source. The [packaging procedure](../native/README.md#build-and-package) verifies each application wheel internally and tests the corresponding Setup before publication.

For a version tag, the Android **Contracts** job retains its unsigned release APK for one day. Check the run, tag commit and artifact digest before using it. Align and sign `oea-mobile.apk` locally with the existing release key. Increase Android `versionCode` for every new public APK. Pass the matching tag’s Contracts run ID as `android_run` and the signed APK’s SHA-256 as `android_sha256` when dispatching **Release packages** on the tag. The workflow builds `oea-android.json` and includes both files in `SHA256SUMS`. Attach the signed APK to the draft. Verify its identity, version code, signer and digest against the preceding public release and the new manifest before publishing as latest. Check the [stable download](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest/download/oea-mobile.apk) and [update manifest](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest/download/oea-android.json) anonymously after publishing.

Product versions are independent of control protocol, OAP, state schema, graph format and native SDK versions. Each note records the contracts affected by that version. See [GitHub Releases](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases) for published packages and checksums. The 4.6.0 source milestone is first packaged in 4.6.1. The 4.1.1 changes were first packaged in 4.1.2.

| Version | Notes |
| --- | --- |
| 5.2.4 | [Reinstallation, remote chat compatibility and Android languages](5.2.4.md) |
| 5.2.3 | [Native model connections and Codex quota attribution](5.2.3.md) |
| 5.2.2 | [Git review, conversation handoff and workspace tools](5.2.2.md) |
| 5.2.1 | [Remote work, collaboration and SQLite compatibility](5.2.1.md) |
| 5.2.0 source only | [Project conversations and provider workspaces](5.2.0.md) |
| 5.1.2 | [Desktop wizard, tray, updates and uninstall](5.1.2.md) |
| 5.1.1 | [Private projects, scoped approvals, usage and conversation recovery](5.1.1.md) |
| 5.1.0 | [Desktop and Android navigation, themes and conversations](5.1.0.md) |
| 5.0.3 | [Usage center, private conversations and schema 19](5.0.3.md) |
| 5.0.2 | [Unread mentions and original-window delivery](5.0.2.md) |
| 5.0.1 | [Peer collaboration, phone approvals and conversation recovery](5.0.1.md) |
| 5.0.0 preview | [Device sharing, project privacy and offline migration](5.0.0.md) |
| 4.12.1 | [Conversation history, product icons, group mentions and offline LaTeX](4.12.1.md) |
| 4.12.0 | [Desktop conversation tabs and Agent Provider v2](4.12.0.md) |
| 4.11.0 | [Product integrations and the provider catalog](4.11.0.md) |
| 4.10.3 | [Conversation sign-out and group registrations](4.10.3.md) |
| 4.10.2 | [Third-party conversation history and account selection](4.10.2.md) |
| 4.10.1 | [Conversation images, local Android dictation and Claude Code](4.10.1.md) |
| 4.10.0 | [Background connectivity, conversation controls and isolated launch modes](4.10.0.md) |
| 4.9.0 | [Group mentions and signed-in conversations on Android](4.9.0.md) |
| 4.8.1 | [Managed private workspaces, live Android activity and workbench updates](4.8.1.md) |
| 4.8.0 | [Encrypted Android connections with iroh](4.8.0.md) |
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
