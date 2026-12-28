# Getting started

OEA uses the `oea` entry point and Python 3.12+. Native local execution is available for Windows x64 and Linux x64 through matching platform wheels. The wheel includes the Rust component; normal installation does not compile Rust or require Node/.NET for that component.

<a id="quick-install"></a>
## Install a platform wheel

**Upgrading from 5.0.3?** Keep your existing state directory. No schema conversion is needed. Stop the Host before replacing the package and [refresh the client integrations](#update-tool).

**Upgrading from 4.x or 5.0.0–5.0.2?** Stop the Host and follow the [offline upgrade guide](migration/README.md#peer-collaboration-in-500) before opening existing state. Projects migrated from 4.x start private. Existing 5.0.x sharing choices are preserved. New projects default to sharing with paired peers.

Choose the Windows or Linux wheel from [OEA 5.1.0](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.1.0). For the experimental [Android workbench](../mobile/README.md#connect), install the signed APK from the same release on Android 10 or later. Verify each download against `SHA256SUMS` before installing.

OEA 5.1.0 uses control protocol 9.0, OAP 1.0, state schema 19 and [Android direct-link protocol 4](mobile.md). See the [release notes](releases/5.1.0.md) and [update instructions](#update-tool).

| System | File for 5.1.0 |
| --- | --- |
| Windows x64 | [`orchestrate_everything_with_agents-5.1.0-py3-none-win_amd64.whl`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/orchestrate_everything_with_agents-5.1.0-py3-none-win_amd64.whl) |
| Linux x64 | [`orchestrate_everything_with_agents-5.1.0-py3-none-linux_x86_64.whl`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/orchestrate_everything_with_agents-5.1.0-py3-none-linux_x86_64.whl) |
| Android 10+ (experimental) | [oea-mobile.apk for 5.1.0](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/oea-mobile.apk) |
| Android update metadata | [`oea-android.json`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/oea-android.json) |
| Source distribution | [`orchestrate_everything_with_agents-5.1.0.tar.gz`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/orchestrate_everything_with_agents-5.1.0.tar.gz) |
| Optional client plugins and Agent Provider v2 adapters | [`OEA-client-plugins-5.1.0.zip`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/OEA-client-plugins-5.1.0.zip) |
| Integrity check | [`SHA256SUMS`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/SHA256SUMS) |

Run the installation command from the directory containing the downloaded file. Windows uses `win_amd64`; Linux uses `linux_x86_64`. The Linux wheel is built on Ubuntu 22.04, requires a compatible C runtime, and is not a manylinux wheel. Native Linux tools also require host policy to permit unprivileged user and network namespaces.

Windows users should complete the [Visual C++ runtime prerequisite](#windows-runtime) before starting native tools.

To check a file against its entry in `SHA256SUMS`, use `Get-FileHash -Algorithm SHA256 FILE` in PowerShell or `sha256sum FILE` on Linux. Replace `FILE` with the downloaded filename.

```sh
python -m pip install "./orchestrate_everything_with_agents-5.1.0-py3-none-win_amd64.whl[web,mcp,workbench]"
oea --version
oea start --allow-commands
```

For Linux, use the `linux_x86_64` filename instead. A virtual environment keeps the installation separate from other Python applications. The optional [Windows installer](#windows-shortcuts) manages one for you. For native backend prerequisites and policy limitations, see [native execution](native/README.md). Unsupported platforms or missing capabilities do not silently run commands without isolation.

<a id="windows-runtime"></a>
### Windows x64 runtime prerequisite

MSVC-built Windows wheels require the **Microsoft Visual C++ v14 Redistributable (x64)**, including `VCRUNTIME140.dll`. Install or repair the [current official x64 package](https://aka.ms/vc14/vc_redist.x64.exe), then follow any restart request from its installer. Microsoft requires a runtime version at least as recent as the MSVC toolset used to build the application; see its [supported runtime guidance](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). The redistributable provides runtime libraries; Visual Studio and C++ build tools are not required for a prebuilt OEA wheel.

You can inspect the registered x64 runtime from PowerShell:

```powershell
Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' |
    Select-Object Installed, Version
```

`Installed = 1` indicates a registered runtime. After starting OEA, run `oea request host.status` and check `native_component.state` and the backend capability report to verify that the component actually loads. A `VCRUNTIME140.dll` error or native-component startup failure calls for checking this prerequisite. The required Windows 11/PSEC capabilities still apply.

`Install-OEA.ps1` installs OEA's Python environment and wheel; it does not install this system runtime. The OEA wheel does not bundle the Visual C++ runtime DLLs.

<a id="start"></a>
## Start the workspace

Run `oea start` to open the workbench in one step. It reuses a running Host for the same directory, or starts one in the foreground. Pass `--allow-commands` at startup to enable authorized command tools. If the default port is occupied by a different service, select an available port with `oea start --port PORT`.

For a first conversation without a new model key, create a project and a session. Open group chat, check the available clients and copy the join instructions into an already signed-in Codex or Antigravity client with the [OEA plugin](mcp.md). Select a starter draft and its recipients. By default a directed group request can wake the Codex or Antigravity conversation signed in to that registration number. Choose **Notify only** to deliver without waking.

`oea serve` starts the local Host; the initial origin is **http://127.0.0.1:8890**. Run `oea open` in another terminal to open an authenticated browser session. For a custom state directory, pass the same `--data-dir` to both commands. `oea open --print-url` prints a single-use login link when automatic browser opening is unavailable. The link expires after 60 seconds and does not contain the long-lived control credential. A plain homepage visit never grants management access. A foreground server stops with Ctrl+C; closing the browser does not stop it. Starting again for the same directory reuses the authenticated host instead of opening another host.

```sh
oea paths
oea request host.status
oea mcp
```

`oea paths` reports locations without creating them. Status and MCP need a running host. `--allow-commands` enables configured command/process tools; reconnecting does not change an existing host's grant. Start without that flag when those capabilities are not needed.

Create a project, bind a folder and configure an Agent. Choose directory and network access in Agent settings. Select the main model from API Box. Summarization and an optional manager can follow the main model or use separate model entries. Credentials stay in local secret storage. Startup creates no demonstration work or model calls.

### Android workbench (experimental)

The `web` extra includes Pillow for image uploads and previews. If you installed only the base package, install the matching wheel with `[web]` before connecting the phone.

[Download the signed 5.1.0 APK](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/oea-mobile.apk). Version 4.8.0 and later offer [on-device updates](../mobile/README.md#updates). Check the matching Host requirements before installing a newer protocol.

Open **Connected devices → Add device → Add phone**. Choose **My phone** for personal access or **Teammate’s phone** for shared projects. Create a one-time invitation, scan the QR code or paste the invitation on the phone, verify the six digits and tap **加密连接**. Select **Approve** on the computer. See [pairing, access and revocation](../mobile/README.md#connect).

Android can work with OEA directly. For private conversations with other products, check the [provider and CLI requirements](../mobile/README.md#provider-setup) on the computer. The Host includes the Codex, Antigravity and Claude Code providers. The [optional bundle](../integrations/README.md) adds DeepSeek Harness and Hermes Agent.

<a id="sdk-installation"></a>
## Install into a Python environment

Keep the environment outside the checkout, and use its Python for SDK scripts.

<a id="windows-powershell"></a>
### Windows PowerShell

```powershell
python -m venv "$env:USERPROFILE\.venvs\oea"
& "$env:USERPROFILE\.venvs\oea\Scripts\python.exe" -m pip install "./orchestrate_everything_with_agents-5.1.0-py3-none-win_amd64.whl[web,mcp,workbench]"
& "$env:USERPROFILE\.venvs\oea\Scripts\oea.exe" start --allow-commands
```

<a id="windows-cmd"></a>
### Windows Command Prompt

```bat
python -m venv "%USERPROFILE%\.venvs\oea"
"%USERPROFILE%\.venvs\oea\Scripts\python.exe" -m pip install "./orchestrate_everything_with_agents-5.1.0-py3-none-win_amd64.whl[web,mcp,workbench]"
"%USERPROFILE%\.venvs\oea\Scripts\oea.exe" start --allow-commands
```

<a id="linux-macos"></a>
### Linux

```sh
python3 -m venv "$HOME/.venvs/oea"
"$HOME/.venvs/oea/bin/python" -m pip install "./orchestrate_everything_with_agents-5.1.0-py3-none-linux_x86_64.whl[web,mcp,workbench]"
"$HOME/.venvs/oea/bin/oea" start --allow-commands
```

Linux also requires the native backend's system dependencies. Installing a CLI environment does not make `import oea` available to another interpreter. Native macOS execution is not part of this release.

<a id="storage"></a>
## Data locations

The default home is `~/.oea`. `data/` contains persistent state, checkpoints, secrets, workspaces and artifacts. The Windows convenience installer uses `runtime/`, `cache/` and `bin/` for its environment, caches and launchers. Other Python installations keep their executable environment wherever it was installed.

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

<a id="windows-shortcuts"></a>
## Windows convenience scripts

```powershell
.\Install-OEA.ps1 -Wheel .\orchestrate_everything_with_agents-5.1.0-py3-none-win_amd64.whl
.\Start-Workspace.ps1
```

The installer creates the managed runtime, installs the wheel and places `oea` and launchers in `~/.oea/bin`. It does not install a compiler. Source builders may instead provide `OEA_NATIVE_ASSETS`; `-Editable` is an explicit development mode. Stop the host before updating its Python environment.

The launcher starts or reuses the host and opens the browser. New hosts enable configured command/process tools by default, including when opening `Start-Workspace.cmd`. Use `-AllowCommands:$false` in PowerShell to start without that grant. It supports `-Port`, `-NoBrowser`, `-AllowCommands`, `-DataDir` and `-Python`. Reusing a host preserves its existing grant; `host.status.allow_commands` and `agents.check` report it. Changing that grant requires restarting the host after its active work is handled. The launcher does not migrate state, install dependencies or modify models.

<a id="update-tool"></a>
## Update existing data and installations

**Upgrading from 4.x or 5.0.0–5.0.2** requires an offline upgrade to schema 19. Stop the Host and client MCP processes before replacing the wheel. Keep the same data directory and retain the previous installation until you have checked the upgrade.

1. Verify the new wheel against the release `SHA256SUMS`. In the stopped runtime, run `python -m pip install --upgrade "PLATFORM_WHEEL.whl[web,mcp,workbench]"`, substituting the actual wheel path.
2. Before restarting, inspect the data with `oea upgrade-state --data-dir STATE_DIRECTORY --in-place`. Older schemas, including 17 and 18, require an [offline upgrade](migration/README.md#peer-collaboration-in-500). Protocol-four and newer state supports a backed-up in-place upgrade or a separate target. Earlier formats require a separate target. If an in-place migration or [repair](migration/README.md#controller-settings) is needed, supply a new `--backup-dir` and `--apply`.
3. Inspect private files with `oea migrate-workspaces --data-dir STATE_DIRECTORY`. If `changed` is true, repeat the command with `--backup-dir NEW_BACKUP_DIRECTORY --apply`. Choose a separate, unused path for this backup. Check that a subsequent inspection reports zero pending instances.
4. Refresh installed client plugins with `oea install-integration --client codex --replace` or `oea install-integration --client antigravity --replace`. The installer backs up the previous integration. [Start the Host](#start) with the original data directory and reload the client. Run `oea request host.status` to check the running service.
5. If you use DeepSeek Harness, Hermes Agent or Claude Code, extract [the optional bundle](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.1.0/OEA-client-plugins-5.1.0.zip) and refresh the [client files](../integrations/README.md). To upgrade an earlier Harness or Hermes provider to 2.1.2, select **Update plugin** and choose the matching ZIP in `packages/`. Updating ends current logins. Sign back in to the retained conversations.
6. On Android, verify and install the matching signed APK (5.1.0, build **50100**). Check saved protocol 4 pairings in **Connected devices**. Earlier protocols require a fresh invitation.

To reapply a wheel with the same installed version, stop the Host and client MCP processes, verify the current release checksums, then run `python -m pip install --force-reinstall --no-deps PLATFORM_WHEEL.whl`. The Windows installer also reapplies the selected wheel after resolving dependencies. Use matching Host and SDK package contents; the version string alone does not identify an exact archive. Refresh client plugins and official Skill revisions afterward.

Continue with the [User Guide](user-guide.md), [中文指南](user-guide.zh-CN.md), [SDK](sdk.md) and [workflows](workflows.md).
