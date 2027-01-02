# OEA for Android 5.2.4

Start Agent work on the computer, follow the response from your phone and answer a question without reopening the desktop workbench. The app follows the phone’s language, using Simplified Chinese for Chinese and English otherwise. [中文使用指南](../docs/user-guide.zh-CN.md#android-手机直连)

**Choose the phone’s role before pairing.** **My phone** can access private projects and the approval inbox. If you limit it to selected projects, it cannot access other computers’ projects, direct messages or computer-wide approvals. **Teammate’s phone** follows each project’s sharing settings. Project selection does not change tool filesystem permissions. Application conversations and private workflows remain isolated.

Choose **System default**, **简体中文** or **English** from the globe on the pairing screen or **Settings → Language**. On Android 13 and later, the selection also appears in [Android’s app language settings](https://developer.android.com/guide/topics/resources/app-languages). Changing the interface language keeps your chats, drafts and pairing. Messages, code and custom provider content stay in their original language.

## Install

Choose the matching desktop Setup and signed APK from [OEA 5.2.4](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.2.4). Verify both files against [`SHA256SUMS`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/SHA256SUMS). For a source build, use the same revision for the [Host](../docs/native/README.md#build-and-package) and the [app](#build).

[Install the Host](../docs/getting-started.md#quick-install) with the `web` extra and install [oea-mobile.apk](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/oea-mobile.apk) on Android 10 or later. Run `oea start` to launch (or reuse) the Host and open the workbench, or start the Host with `oea serve` and open the workbench with `oea open` in another terminal.

After upgrading from 4.7.x, pair again. Android checks the app’s signing identity and version code. The app removes saved pairings from protocols 2 and 3 and prompts for a fresh invitation.

## Connect

1. Open **Connected devices → Add device → Add phone** on the computer. Choose the role and connection mode, then **Create one-time invitation**. Keep the computer awake.
2. On the phone, tap **Scan** and scan the QR code. To pair without a camera, choose **Copy invitation** on the computer, transfer the entire invitation privately and tap **Paste invite** on the phone.
3. Check that both screens show the same six digits, then tap **Connect** and choose **Approve** on the computer. The digits alone cannot locate the computer. Keep the invitation private. It expires after five minutes or five unsuccessful proof attempts. Successful pairing consumes it.
4. To revoke access, choose **Remove device** on the computer or **Settings → Remove this computer** on the connected phone. If you clear a pairing offline, remove the device on the computer as well.

### Connection modes

All three modes use end-to-end encrypted iroh QUIC. The computer displays **Direct** or **Relay** when it knows the selected path. That path can change during a connection.

| Computer setting | When to use it | Network services |
| --- | --- | --- |
| **Automatic** | Start here for connections across networks. | Public endpoint discovery and default relays. A relay can carry encrypted traffic while the peers find a direct route. |
| **Custom relay** | You operate an iroh relay. Enter one to three distinct HTTPS origins, one per line, such as `https://relay.example.com`. | Only the configured relays, without public endpoint discovery. Omit credentials, paths, query strings and fragments. |
| **Direct only** | The phone can reach the computer over a local or routed network. | Uses addresses in the invitation, with no relay or public endpoint discovery. |

### Remember this computer

**Remember this computer** is on by default. Android encrypts the phone’s endpoint key, device token, Host ticket, relay settings and recent project and session selection with an Android Keystore key. The app’s no-backup directory holds the encrypted record. Drafts and transcripts stay in phone memory. The Host saves the pairing locally. Use **Remove device** to revoke it. Management credentials stay on the computer.

## Work from a phone

The conversation directory, native thread header, group messages and @ picker use icons from the Host's enabled plugins. Group, instance and native timelines load earlier pages as you scroll up. Use the wide history control for a manual fetch. A group wake appears as a labeled message in the native conversation.

The app typesets common inline and display LaTeX locally with [Compose LaTeX](https://github.com/huarangmeng/latex) 1.6.3-kt2.1.2 and bundled KaTeX fonts. See the [renderer license](app/src/main/assets/ComposeLatex-LICENSE.txt) and [font notices](app/src/main/assets/KaTeX-LICENSE.txt). No WebView or network formula service is needed.

On a personal phone, use **More actions → Archive** beside a local session to archive it. Choose **Restore** in the session list to restore it.

OEA, Codex and Antigravity show live replies with expandable tool activity, command output and public summaries when available. Only user messages have a bubble in these conversations. Markdown supports tables, lists, quotations, code blocks, emphasis and HTTP links. Swipe sideways to read wide tables or code.

- **Sessions.** Use **Projects** to browse sessions and **Recent** to return to a conversation. **Inbox** and **Usage** stay available across lists on authorized devices. Use **Settings** to switch computers. Open or create sessions, browse earlier messages and jump between recent conversations. Archived sessions are read-only. Application conversations and private workflow executions remain isolated.
- **Group chat.** Open **Group chat** and select recipients with the **@** button. A directed message can ask an OEA instance or manager to handle work. Choose **Notify only** for a notice. Replies link to an earlier message. Use the recipient picker for delivery and check the counts. A plain broadcast starts no model. Requests can wake the exact conversation signed in to the addressed account through an enabled provider. The Agent can use the OEA plugin to reply. Its private output is never forwarded automatically.
- **Agent conversations.** Create an instance with an optional first message, follow live responses, answer requests for input and request cancellation. Previously accepted OEA runs have their own lifecycle when a phone disconnects.
- **OEA Agents.** Manage definitions, models, workspaces and archiving on the project computer. Collaborators need separate permissions for private conversations and group mentions. [Check remote work and collaboration settings](../docs/peer-ui.md).
- **Third-party conversations.** Bind the project folder on the computer and sign in to the appropriate CLI. Open a session, tap **Other agents** and choose an enabled product such as Codex, Antigravity or Claude Code. Saved conversations remain listed after logout and Host restarts. Open a signed-in conversation directly. New and reopened conversations start privately. Use **Join group** to select an identity or create one for this group. A signed-out number can be reused even if it remains a member elsewhere. Under **Other sessions**, select an authorized group to open its own history. **Sign out** releases the current login and keeps the conversation, membership and offline inbox. On the user's request the Agent can call `external_agents.logout` for its own login. **Group accounts** lets you create, rename or delete registrations. Deleting a signed-out registration preserves history. Choose **Leave group** in its menu to leave. Support for steering, confirmations and interruption depends on the CLI. Switching views leaves other work running. Ending the pairing closes the provider processes managed for this link.

### Provider setup

For experimental cross-device work, use the [supported builds and native connections](../docs/releases/5.2.4.md#compatible-main-conversations). The program computer handles model sign-in. The project computer supplies the work tools. The setup below covers conversations that run alongside their project.

The Host supplies tabs and controls from its enabled [conversation plugins](../docs/plugins/agent-providers.md). Codex, Antigravity and Claude Code ship with the Host. The [optional bundle](../integrations/README.md) adds DeepSeek Harness and Hermes Agent. Install an adapter in the computer workbench under **Plugins**. Disable it there to remove the tab and invalidate its group routes. After an update, reconnect the client integration and join again.

These tabs use native CLI processes on the computer. The provider controls its own tools, account, execution permissions and approvals. The [MCP and Skill plugins](../docs/mcp.md) let external Agents use OEA and join group chats. They are optional for Android. Installing a plugin does not sign in to the provider or transfer control of a desktop window.

[Codex App Server](https://learn.chatgpt.com/docs/app-server) uses a native Codex executable on the Host’s `PATH` or a supported Windows npm installation. Sign in to Codex on the computer. The initial sandbox is read-only with on-request approvals. With command access enabled on the Host, the phone can also select workspace write or full access. Full access permits operations outside the project folder. A saved thread can be visible while a separate process still owns it. Finish or release the conversation in the original client before trying to continue. For independently owned desktop work, check the devices supported by [official remote connections](https://learn.chatgpt.com/docs/remote-connections).

Tap **/** to insert a Codex Skill or an ACP command offered by the connected client. In Codex, tap the sandbox label to change sandbox scope or **Approval** independently. Approve once, answer a form or select a session grant when offered. Unsupported and expired requests have separate diagnostics. Antigravity retains the selected ACP mode within the Host grant. After a Host restart, sign in to the group again and check any interrupted submission before sending again.

The composer reads model and reasoning choices from the connected provider. Tap the model, permission label or effort level to change it between turns. The ring shows reported context usage and available window settings. See [conversation controls](../docs/mobile.md#event-recovery) for streaming and recovery.

[Antigravity ACP](https://antigravity.google/docs/ide/extensions/acp/) uses the official [Antigravity CLI](https://antigravity.google/docs/install/?tab=cli). Install `agy` on the Host’s `PATH` or in `tools/antigravity/` under the OEA home. Sign in with an interactive `agy` session on the computer. Personal Google accounts can also use `agy acp --login`. ACP lists compatible CLI histories and excludes the standalone App and IDE. For supported desktop sessions, see [Antigravity Remote Control](https://antigravity.google/docs/remote-control/).

### Conversation controls

Use the photo icon to attach up to four images to an ordinary task, a group message or a supported provider turn. Android decodes camera images, scales the longest edge to at most 2560 pixels and uploads PNG or JPEG files up to 5 MiB each. Tap a thumbnail in a message to view it. Uploads remain session artifacts when removed from a draft.

Use the microphone in group chat and any conversation to dictate locally. Android 12+ with an on-device recognition service and the selected language pack is required. Only the phone's recognizer receives the sound. Review and edit the draft before sending. Tap a reasoning label or drag the slider to a supported level and apply.

[Claude Code](https://code.claude.com/docs/en/cli-reference) uses a dedicated stream-json process. A new conversation gets a fresh session ID. Reopening a saved conversation retains its original ID. Install the latest native CLI and log in first. OEA reads the model list at initialization. With Host commands disabled, the provider starts in restricted mode with Read, Glob and Grep. With commands enabled, the client's permission policy applies. Tools requiring approval are denied in this noninteractive mode. Configure the OEA control MCP in the client separately for explicit public replies. No private responses are reposted automatically.

Consecutive activity entries collapse into a work log. During a turn, use the send arrow to steer or tap **Queue** to send after the turn finishes. The queue lives in phone memory and pauses on a thread switch, stopping a turn or losing the connection. Returning from the background with a live connection keeps the queue active.

In **Full access**, Codex automatically accepts an explicit MCP tool approval for this invocation when the request has no form fields. Login and data-entry requests still appear. The command approval policy is independent.

Antigravity reports the standard session modes through ACP. With command access enabled on the Host, choose **New Turbo chat** from the conversation menu or permission panel. This explicitly starts an isolated process with the [CLI permission flag](https://antigravity.google/docs/ide/extensions/acp/). It skips most tool approvals, including on group mentions. Existing conversations retain their own permissions.

### Reconnect and troubleshoot

- If a relay is unavailable, check that both devices can reach it. Default relays use secure WebSockets on TCP port 443. Network tunnels can affect routing. The app has no explicit HTTP proxy setting and does not use `HTTP_PROXY` or `HTTPS_PROXY` to select a relay connection.
- In **Direct only**, check that the devices have a usable network route and that UDP is allowed. If the computer’s addresses changed, start a new link. If direct traffic is blocked, use **Automatic** or **Custom relay**.
- Stop the current link before changing modes. For a long custom invitation, shorten the relay list or the addresses.
- If the code expires or the attempt limit is reached, start a fresh link on the computer. If a remembered pairing cannot reconnect, check the network and original port, then choose **Retry** on the computer. You can also revoke the saved device and pair again.
- Switching apps keeps the existing link alive through a connected-device foreground service. Revoking the link, removing the app task or stopping the process ends background connectivity. The app reconnects on an actual transport interruption. The running app can retry unconfirmed keyed writes using their original keys. Check history before manually resending after losing the app process or an uncertain outcome.
- If a provider is unavailable, check the project’s bound folder, CLI installation, account sign-in and version on the computer. An installed CLI alone does not establish an authenticated session.

## Build

The Android package is `org.oea.mobile` with `versionName` 5.2.4 and `versionCode` 50204. Use JDK 21, Gradle 8.14.3 and Android SDK Platform 36. Set `ANDROID_HOME`. Copy the mobile source directory to an empty external build directory and set `GRADLE_USER_HOME` outside the checkout. Run these commands in the copy.

```sh
gradle :app:assembleDebug
gradle :app:assembleRelease
```

A local release build produces an unsigned APK. Sign it with [apksigner](https://developer.android.com/tools/apksigner) using your own key stored outside the checkout. Verify the signature before installing. Use the same signing identity for updates to your build.

The app uses Kotlin, Jetpack Compose Material 3, CameraX and [ZXing Core](https://github.com/zxing/zxing/tree/zxing-3.5.3/core). Camera frames are decoded on the device. Bouncy Castle supplies SRP primitives. The [iroh Android binding](https://github.com/n0-computer/iroh-ffi) provides QUIC transport. The build uses `computer.iroh:iroh-android:1.2.0` with `net.java.dev.jna:jna:5.19.1@aar` for 16 KiB page compatibility across `arm64-v8a`, `armeabi-v7a`, `x86` and `x86_64`. Desktop libraries are excluded. CommonMark 0.24.0 with the tables and strikethrough extensions parses Markdown for native Compose rendering. The APK includes the OEA MIT license and [third-party notices](../docs/releases/4.8.1.md#android-third-party-notices).

## Direct link v4

The [direct-link protocol 4](../docs/mobile.md) runs independently of control protocol 9.0, OAP 1.0 and state schema 21. The Host verifies project ownership and permissions. The phone can neither set arbitrary working directories nor forward control RPC calls.

## Updates

The [stable download](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest/download/oea-mobile.apk) and [update manifest](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest/download/oea-android.json) follow the latest public GitHub release. The app checks at launch and on the first foreground entry of a new day. Tap **Check for updates** on the pairing page or in **Settings** to check again. A failed automatic check leaves the conversation undisturbed.

Only an increasing Android version code offers an upgrade. The app derives the tagged APK path from the version, checks SHA-256, package identity, version name, version code and the installed signing certificate, then invokes the Android package installer. The user chooses to download and confirms installation on the phone. The system may request permission to install apps from this source. A test-signed installation cannot be upgraded with a differently signed APK.

### Usage center

Tap **Usage** in the bottom bar. The account card shows remaining quota and separates different meters. Tap **Unattributed quota readings** to view additional unidentified readings. Codex chats show the main limit only for a confirmed matching account. Select a computer or tap its row to filter cost and tokens. **Connected computer** identifies the paired Host. Usage follows the computer running the Agent or projected tool. Phone actions have no separate usage row. In a subscription chat, tap the most constrained limit for details. See [usage and privacy](../docs/budgets/README.md#usage-center).

## Continuing work on Android

An unrestricted personal phone can select an existing projected chat, edit its workspace tools, reclaim control and review Git changes. For an authorized shared project, choose an existing conversation and take control to continue. Tap a line, then a second line in the same hunk for a range. Add the review to the draft and send it when ready. [Permissions and roles](../docs/peer-ui.md) apply on every request.
