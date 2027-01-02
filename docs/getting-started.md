# Getting started

Install OEA once for your own account. The desktop installers include a private Python runtime, the application, its dependencies and the matching native sandbox component. The application installs offline once system prerequisites are available. You can remove the download after installation.

<a id="quick-install"></a>
## Install OEA

Use the matching OEA 5.2.4 packages below. Review [supported program versions, native sign-in and upgrade requirements](releases/5.2.4.md) before connecting computers.

**Existing installation?** [Exit the Host and review the data upgrade](#update-tool) first. Keep the previous environment available until you have checked your projects and conversations.

| Download | How to use it |
| --- | --- |
| [Windows x64 Setup](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/OEA-Setup-5.2.4-windows-x64.exe) | Double-click the executable. Use Windows 11 with the required ProcessContainer capabilities. |
| [Linux x86_64 Setup](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/OEA-Setup-5.2.4-linux-x86_64.run) | In file properties, allow executing the file as a program. Open it and choose **Run**. |
| [Android 10+ signed APK](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/oea-mobile.apk) | [Pair the phone](../mobile/README.md#connect) with a matching Host. |
| [Android update metadata](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/oea-android.json) | The Android client reads this manifest automatically. |
| [Optional plugins](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/OEA-client-plugins-5.2.4.zip) | Follow the [integration guide](../integrations/README.md). |
| [SHA256SUMS](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/SHA256SUMS) | Compare downloads using file properties or a SHA-256 tool. |

Choose a dedicated local installation folder in the wizard. Keep the detected folder when updating. Setup shows progress and reports installation errors. Use the option to open the workbench when finished. Use the **OEA** desktop icon for later visits. The system tray provides **Open workbench**, **Status and background tasks** and **Exit OEA**. The Windows Start menu also has **Exit OEA**. Linux installs an application menu entry and a shortcut on the configured desktop. Some Linux desktops ask you to trust the shortcut or hide desktop icons. Select **OEA** in the application menu if needed. The Linux tray needs GTK 3 and Ayatana AppIndicator, AppIndicator or an X11 tray with XEmbed support. On desktops without a tray, use the application menu. Setup preserves unrelated shortcuts.

A Linux terminal can also run `chmod +x OEA-Setup-5.2.4-linux-x86_64.run` and `./OEA-Setup-5.2.4-linux-x86_64.run`. Headless Linux installs without opening a browser. Use `~/.oea/bin/oea serve` to start a foreground Host. Pass `--no-start` to either installer for unattended installation without opening the workbench. This option declines an older state conversion unless you explicitly add `--upgrade-state`. See [download automation and the 5.1.1 transition](releases/desktop-downloads.md).

Linux Setup targets Ubuntu 22.04 or compatible glibc systems. Native isolated execution needs [Bubblewrap and network namespace support](native/README.md). The Windows installer is not Authenticode-signed. The [Windows runtime prerequisite](#windows-runtime) applies to the native component.

<a id="windows-runtime"></a>
### Windows x64 runtime prerequisite

Before installation, Setup checks the registered Microsoft Visual C++ v14 x64 runtime version and loads the required system DLLs. The minimum comes from the build toolchain and the bundled Python interpreter. No Visual Studio installation is required.

If the runtime is missing or too old, choose **Yes** to download the installer directly from Microsoft, check its Microsoft signature and open it. This step needs an internet connection and may request administrator permission. Choose **No** to open the [official x64 download](https://aka.ms/vc14/vc_redist.x64.exe) in a browser and retry after installing or repairing it. **Cancel** exits Setup. If Microsoft requests a restart, restart Windows and run OEA Setup again. In unattended mode, install the runtime first. See [Microsoft’s runtime version guidance](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/).

<a id="start"></a>
## Start the workspace

The desktop shortcut starts OEA with configured command tools enabled. To start it manually without that grant, run `oea start`. It reuses a running Host for the same directory, or starts one in the foreground. Pass `--allow-commands` at startup to enable authorized command tools. If the default port is occupied by a different service, select an available port with `oea start --port PORT`.

For a first conversation without a new model key, create a project and a session. Open group chat, check the available clients and copy the join instructions into an already signed-in Codex or Antigravity client with the [OEA plugin](mcp.md). Select a starter draft and its recipients. By default a directed group request can wake the Codex or Antigravity conversation signed in to that registration number. Choose **Notify only** to deliver without waking.

`oea serve` starts the local Host; the initial origin is **http://127.0.0.1:8890**. Run `oea open` in another terminal to open an authenticated browser session. For a custom state directory, pass the same `--data-dir` to both commands. `oea open --print-url` prints a single-use login link when automatic browser opening is unavailable. The link expires after 60 seconds and does not contain the long-lived control credential. A plain homepage visit never grants management access. A foreground server stops with Ctrl+C; closing the browser does not stop it. Starting again for the same directory reuses the authenticated host instead of opening another host.

```sh
oea paths
oea request host.status
oea mcp
```

`oea paths` reports locations without creating them. Status and MCP need a running host. `--allow-commands` enables configured command/process tools; reconnecting does not change an existing host's grant. Start without that flag when those capabilities are not needed.

Create a project, bind a folder and configure an Agent. Choose directory and network access in Agent settings. Select the main model from API Box. Summarization and an optional manager can follow the main model or use separate model entries. Credentials stay in local secret storage. Startup creates no demonstration work or model calls.

### Android workbench

Choose **Language** on the pairing screen or in **Settings** to use the system language, simplified Chinese or English. Setup includes image upload and preview support for paired phones.

[Download the signed 5.2.4 APK](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/oea-mobile.apk). Version 4.8.0 and later offer [on-device updates](../mobile/README.md#updates). Check the matching Host requirements before installing a newer protocol.

Open **Connected devices → Add device → Add phone**. Choose **My phone** for personal access or **Teammate’s phone** for shared projects. Create a one-time invitation, scan the QR code or paste the invitation on the phone, verify the six digits and tap **Connect**. Select **Approve** on the computer. See [pairing, access and revocation](../mobile/README.md#connect).

Android can work with OEA directly. For private conversations with other products, check the [provider and CLI requirements](../mobile/README.md#provider-setup) on the computer. The Host includes the Codex, Antigravity and Claude Code providers. The [optional bundle](../integrations/README.md) adds DeepSeek Harness and Hermes Agent.

<a id="sdk-installation"></a>
## Use the installed Python SDK

Setup installs `oea` in the private environment. For SDK scripts, use `%USERPROFILE%\.oea\runtime\Scripts\python.exe` on Windows or `~/.oea/runtime/bin/python` on Linux. Keep your own dependencies separate. For editable installations, see [source development](#development).

<a id="storage"></a>
## Data locations

The default home is `~/.oea`. A custom installation saves the selected location in `~/.oea/install-location`. Restore access to a missing drive before opening OEA. `data/` contains persistent state, checkpoints, secrets, workspaces and artifacts. Setup uses `runtime/` for the application, `bin/` for launchers and `backups/` for previous installations. Windows adds the bin directory to your user PATH. Linux links `~/.local/bin/oea` if that name is free. Use the absolute `~/.oea/bin/oea` path if needed. Other Python installations keep their executable environment wherever it was installed.

State must be on local disk outside source, Git and synchronized folders. `OEA_HOME` explicitly selects another absolute home; `--data-dir` selects a particular state directory. Neither option moves existing data. Retired `OEA_DATA_DIR` and `OEA_PYTHON` variables do not silently select startup locations. If an old location would be abandoned, startup reports relocation requirements instead of creating an empty replacement.

<a id="mcp-client"></a>
## Connect an MCP client

After installing OEA, use the workbench MCP page's **Install client plugin** dialog, or run `oea install-integration --client codex` or `oea install-integration --client antigravity`. Both install the complete MCP + Skill plugin without an additional client CLI or script. Reload the client, start the OEA Host and verify host.status. For a custom Host pass --data-dir. Existing conflicting OEA integration files require an explicit --replace and are backed up; unrelated configuration is preserved. See [client plugin installation](mcp.md).

<a id="development"></a>
## Source development

For model/MCP-only source development, install editable code in an external environment:

```sh
python -B -m pip install -c constraints.txt -e ".[web,mcp,workbench]"
```

Keep `PYTHONDONTWRITEBYTECODE=1` and all caches/output outside the checkout. Without native assets, local native tools fail closed. To enable them, build the [native component](native/README.md), set `OEA_NATIVE_ASSETS` to its staged assets directory and reinstall. A standard wheel build requires those matching assets.

Refresh the browser after static frontend changes and restart an idle host after Python changes. See [contributing](../CONTRIBUTING.md).

<a id="update-tool"></a>
## Update existing data and installations

### Desktop updates

Before changing a native client, open **Connected devices → Tool sharing** on the computer running it. Select the program and [check upgrade compatibility](peer/compatibility.md). Setup also checks saved remote conversations against the incoming adapters before replacing any program files.

When the tray is available, OEA checks GitHub for a new stable version about once a day. Choose **Check for updates** to check manually, or **Disable automatic checks** to stop automatic checks. Set `OEA_DESKTOP_UPDATES=0` before launching the desktop application to suppress the update controls and network checks.

OEA downloads the matching Setup and checks its size and SHA-256 against the release. Choose **Install update** and confirm before the installer takes over. Finish active Agent work, workflows, uploads and provider turns or confirmations first. The updater uses the existing installation location. Without a tray, download the new Setup from [the release page](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases).

### Manual update

1. Finish active work and uploads. Save changes in connected tools. For a desktop Host, select **Exit OEA** in the Windows Start menu or the Linux application shortcut menu. A foreground Host stops with Ctrl+C in its own terminal. If an earlier hidden launcher has no exit action, save work, sign out of the OS and sign back in before opening Setup. Close client MCP connections. An active Host blocks installation.
2. Run the matching Setup. Upgrades within 5.2.x keep state schema 21. Setup retains the previous program files in a separate backup. If installation fails before completion, Setup restores the prior runtime, shortcuts and registration changes. Data from 4.x through 5.1.2 requires an [offline upgrade](migration/README.md#peer-collaboration-in-500) to schema 21. Confirm to create a verified backup before conversion. Declining preserves the existing program and state. On Linux, use a terminal when a desktop file manager cannot show interactive questions. The explicit `--upgrade-state` option authorizes this step for unattended installations.
3. Open **OEA** and review projects, remembered devices and existing conversations. Projects from 4.x become private. Existing 5.0.x and 5.1.x sharing settings remain. Review the interaction permissions for each assistant. If you used custom directories or older migration tools, follow the [migration guide](migration/README.md) for the selected state directory and any pending workspace migration.
4. Refresh installed client plugins with `oea install-integration --client codex --replace` or `oea install-integration --client antigravity --replace`. The installer backs up the previous integration. [Start the Host](#start) with the original data directory and reload the client. Run `oea request host.status` to check the running service.
5. For DeepSeek Harness and Hermes, use the 2.3.0 packages from the matching [plugin build](../integrations/README.md). Choose **Update plugin** and sign back in after updating.
6. Match the Android app and desktop version. The 5.2.4 source builds Android version code 50204. Check protocol 4 pairings in **Connected devices**.

## Uninstall

If you uninstall a custom installation before launching the workbench, Setup forgets the empty location. A subsequent install can use a different folder. Setup also recognizes an older, vacated location when its parent is accessible. Reconnect an unavailable drive before installing. If you kept a workspace, its location stays registered.

Exit OEA first. On Windows open **Settings → Apps → Installed apps → OEA → Uninstall**. On Linux select **Uninstall OEA** in the application menu. For a headless installation the executable is `bin/OEA-Uninstall` under the installation folder. Use `--keep-data` for unattended removal that preserves state.

Uninstall keeps data by default. Reinstall in the same folder to use it again. Removing data requires a separate choice and a second confirmation. It permanently removes the managed data directory, including database, keys, artifacts and private workspaces. User backups, external workspaces and original project directories are retained. A recognized existing data link to a managed directory under the same OEA home can be kept during updates. Uninstall refuses to delete the linked original.
