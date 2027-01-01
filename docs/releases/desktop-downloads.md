# Desktop downloads and source versions

From 5.1.2 onward, a single version tag supplies the desktop program, both Setup executables, Android client and optional plugins. Use the [release page](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest) for installation and the matching tag for source.

## Migrating a 5.1.1 download

The original 5.1.1 tag predates the change to desktop installers. Its old wheel and standalone source archive links no longer resolve. The [5.1.1 release](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.1.1) keeps the final Setup files and checksums. The original application is from [8a913e3](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/tree/8a913e3a57b64d2f820f812fc9211bbfbf7c67fd). The published installers used that application with [packaging source 7d1bdfd](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/tree/7d1bdfd597fd29753b672cc54a73f6bb6d4d5281/scripts/setup).

| Previous download | Current 5.1.1 entry |
| --- | --- |
| Windows x64 wheel | [Windows Setup](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.1/OEA-Setup-5.1.1-windows-x64.exe) |
| Linux x86_64 wheel | [Linux Setup](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.1/OEA-Setup-5.1.1-linux-x86_64.run) |
| Standalone source distribution | [Source tree at the tag](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/tree/v5.1.1) |

The Windows and Linux installers include Python and the SDK. For an existing 5.1.1 installation, exit the Host and run [5.2.3 Setup](../getting-started.md#quick-install) in the original folder. Follow the [offline backup and upgrade instructions](../getting-started.md#update-tool) to convert schema 20 to 21.

## Automated downloads

1. Read the [latest stable release](https://api.github.com/repos/Sggggt/Orchestrate-Everything-with-Agents/releases/latest) or the [pinned release](https://api.github.com/repos/Sggggt/Orchestrate-Everything-with-Agents/releases/tags/v5.2.3). Take the version from `tag_name` without its leading `v`.
2. Select the exact asset `OEA-Setup-{version}-windows-x64.exe` or `OEA-Setup-{version}-linux-x86_64.run` and `SHA256SUMS` from that same release. Use their `browser_download_url` fields and verify the file's SHA-256 against the matching entry. Versioned filenames change at each release.
3. Replace the old wheel installation step with Setup's `--no-start` option for noninteractive installation. On Linux, first mark the installer executable. Ensure the Host is stopped and system prerequisites are present. A required state migration needs separate consent. Use the [installed SDK interpreter](../getting-started.md#sdk-installation) for Python automation.

The release assets also include `OEA-client-plugins-{version}.zip`, `oea-mobile.apk` and `oea-android.json`. The repository tag provides the source and developer build instructions.
