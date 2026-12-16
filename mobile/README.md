# OEA for Android 4.7.1 (experimental)

Start Agent work on the computer, follow the response from your phone and answer a question without reopening the desktop workbench. The native app uses Chinese controls. [中文使用指南](../docs/user-guide.zh-CN.md#android-手机直连)

**One pairing grants one phone access to all ordinary workbench projects and sessions on the running Host.** This includes sending work, editing basic Agent settings and operating available third-party conversations. Application conversations and internal workflow executions remain isolated.

## Install

Use **4.7.1 on both devices**. Download the [Windows x64 wheel](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/orchestrate_everything_with_agents-4.7.1-py3-none-win_amd64.whl) or [Linux x64 wheel](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/orchestrate_everything_with_agents-4.7.1-py3-none-linux_x86_64.whl) and the [signed universal APK](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/oea-mobile-4.7.1.apk). Verify both downloads against [SHA256SUMS](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/SHA256SUMS).

[Install the Host](../docs/getting-started.md#quick-install) with the `web` extra and install `oea-mobile-4.7.1.apk` on Android 10 or later. Start the Host with `oea serve` and open the workbench with `oea open` in another terminal.

When upgrading from 4.7.0, update both devices and pair again. Android checks the app’s signing identity and version code. Earlier invitations and saved credentials cannot authorize a 4.7.1 link.

## Connect

1. On the computer, select **Connect phone → Internet → Start link**. Keep the computer awake.
2. On the phone, enter the six digits shown on the computer, including any leading zeros. You can also tap **扫码配对** to scan or **粘贴配对码** to paste. Tap **加密连接**. Keep the code private. Each invitation lasts five minutes, allows up to five verification attempts and expires on successful pairing.
3. To end access, choose **Stop link and revoke pairing** on the computer or **断开连接** on the connected phone. Closing the browser dialog leaves access active. If you clear a pairing offline, stop the link on the computer as well.

Internet mode uses `broker.emqx.io:8883` over TLS for discovery, authentication and encrypted connection details. STUN (`stun:stun.miwifi.com:3478`) helps find a direct network path. Workbench messages travel between the devices over WebRTC. OEA uses no TURN relay and makes no automatic firewall or router changes.

### Connect by IP

For a reachable IPv4 or IPv6 address, select **IP address** on the computer, choose a free TCP port and select **Start link**. On the phone, tap **使用 IP 地址**, enter the address, port and six digits, then tap **加密连接**. Scanning the QR code or pasting **Copy connection** fills in all three fields. This mode uses TLS 1.3 and skips public signaling and STUN.

For the standard Android Emulator on the same computer, choose **Local Android Emulator**. OEA binds to IPv4 loopback and supplies the [emulator’s host alias](https://developer.android.com/studio/run/emulator-networking) in the QR code and copied invitation.

### Remember this computer

**记住此电脑** is on by default. After successful pairing, Android Keystore protects the device credential, connection mode, any manual endpoint and recent project/session selection in the app’s no-backup directory. The phone keeps drafts and transcripts in memory. The Host holds pairing authorization in memory and retains work history under its usual policies. Management credentials remain on the computer.

## Work from a phone

- **Sessions.** Switch ordinary workbench projects at the top of the screen. Open or create sessions, browse earlier messages and jump between recent conversations. Archived sessions are read-only. Application conversations and private workflow executions remain isolated.
- **Group chat.** Open **协作群聊** and select recipients with the **@** button. A directed message can ask an OEA instance or manager to handle work. Choose **仅通知** for a notice. Replies link to an earlier message. Use the recipient picker for delivery and check the counts. A plain broadcast starts no model. External mentions deliver messages without starting provider turns.
- **Agent conversations.** Create an instance with an optional first message, follow live responses, answer requests for input and request cancellation. Previously accepted OEA runs have their own lifecycle when a phone disconnects.
- **Agent settings.** Edit the name, description, availability and default model. The Host checks the revision and preserves the rest of the definition. Changes apply to future work.
- **Third-party conversations.** Bind the project folder on the computer and sign in to the appropriate CLI. Open **Codex** or **Antigravity**. Start a conversation, resume available history or send follow-ups in the same project folder. Support for steering, one-time approval and interruption depends on the CLI. Switching views leaves other work running. Ending the pairing closes the provider processes managed for this link.

### Provider setup

These tabs use native CLI processes on the computer. The provider controls its own tools, account, execution permissions and approvals. The [MCP and Skill plugins](../docs/mcp.md) let external Agents use OEA and join group chats. They are optional for Android. Installing a plugin does not sign in to the provider or transfer control of a desktop window.

[Codex App Server](https://learn.chatgpt.com/docs/app-server) uses a native Codex executable on the Host’s `PATH` or a supported Windows npm installation. Sign in to Codex on the computer. OEA requests a read-only sandbox and on-request approvals. A saved thread can be visible while a separate process still owns it. Finish or release the conversation in the original client before trying to continue. For independently owned desktop work, check the devices supported by [official remote connections](https://learn.chatgpt.com/docs/remote-connections).

[Antigravity ACP](https://antigravity.google/docs/ide/extensions/acp/) uses the official [Antigravity CLI](https://antigravity.google/docs/install/?tab=cli). Install `agy` on the Host’s `PATH` or in `tools/antigravity/` under the OEA home. Sign in with an interactive `agy` session on the computer. Personal Google accounts can also use `agy acp --login`. ACP lists compatible CLI histories and excludes the standalone App and IDE. For supported desktop sessions, see [Antigravity Remote Control](https://antigravity.google/docs/remote-control/).

### Reconnect and troubleshoot

- For Internet mode, check that both devices can reach the signaling service. Some networks block direct UDP connections. Try another network or use **IP address** if the computer is reachable. Stop the current link before changing modes.
- For IP mode, check the selected IP and port, routing and firewall policy. The computer’s loopback address is for local clients.
- During Internet pairing the phone checks up to five responding computers per round. Simultaneous first pairings can use up attempts on other computers. If a valid code fails, start a fresh link or use IP mode.
- If the code expires or the attempt limit is reached, start a fresh link on the computer. A pairing cannot be resumed across Host restarts.
- When the app returns to the foreground it reconnects and reloads the current view. The running app can retry unconfirmed keyed writes using their original keys. Check history before manually resending after losing the app process or an uncertain outcome.
- If a provider is unavailable, check the project’s bound folder, CLI installation, account sign-in and version on the computer. An installed CLI alone does not establish an authenticated session.

## Build

The Android package is `org.oea.mobile` with `versionName` 4.7.1 and `versionCode` 40802. Use JDK 21, Gradle 8.14.3 and Android SDK Platform 36. Set `ANDROID_HOME` and run from this directory. For an out-of-tree build, copy the source files to an empty external build directory first and set `GRADLE_USER_HOME` outside the checkout.

```sh
gradle :app:assembleDebug
gradle :app:assembleRelease
```

A local release build produces an unsigned APK. Sign it with [apksigner](https://developer.android.com/tools/apksigner) using your own key stored outside the checkout. Verify the signature before installing. Use the same signing identity for updates to your build.

The app uses Kotlin, Jetpack Compose Material 3, CameraX and [ZXing Core](https://github.com/zxing/zxing/tree/zxing-3.5.3/core). [Eclipse Paho](../docs/releases/4.7.1.md#android-third-party-notice) handles MQTT signaling, Bouncy Castle supplies SRP primitives and WebRTC carries the peer connection. The distributed APK includes the OEA MIT license and third-party notices. Camera frames are decoded on the device.

## Direct link v3

The experimental [direct-link protocol 3](../docs/mobile.md) runs independently of control protocol 8.0, OAP 1.0 and state schema 16. The Host verifies project ownership and permissions. The phone can neither set arbitrary working directories nor forward control RPC calls.
