# OEA for Android 4.7.0 (experimental)

Start Agent work on the computer, follow the response from your phone and answer a question without reopening the desktop workbench. The native app uses Chinese controls. [中文使用指南](../docs/user-guide.zh-CN.md#android-手机直连)

**One pairing grants one phone access to all ordinary workbench projects and sessions on the running Host.** This includes sending work, editing basic Agent settings and operating available third-party conversations. Application conversations and internal workflow executions remain isolated.

## Install

1. On your computer, [install OEA 4.7.0](../docs/getting-started.md#quick-install) with the `web` extra. Use the [Windows x64 wheel](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.0/orchestrate_everything_with_agents-4.7.0-py3-none-win_amd64.whl) or [Linux x64 wheel](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.0/orchestrate_everything_with_agents-4.7.0-py3-none-linux_x86_64.whl). Start the Host with `oea serve` and open the workbench with `oea open` in another terminal.
2. Download the signed [oea-mobile-4.7.0.apk](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.0/oea-mobile-4.7.0.apk) for Android 10 or later. Check the downloaded files against [SHA256SUMS](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.0/SHA256SUMS). Open the APK on the phone and follow Android’s installation prompts.
3. For an update, use the matching Host and APK from the [same release](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.7.0). Android checks the app’s signing identity and update code. Restarting the Host requires a new pairing.

## Connect

1. Select **Connect phone** on the workbench toolbar. For a physical phone, choose **Network IP** and enter a reachable computer IPv4 or IPv6 address and a free TCP port. Keep the computer awake. OEA uses direct TLS 1.3 without a relay, automatic port forwarding or firewall changes.
2. For the standard Android Emulator on the same computer, choose **Local Android Emulator**. OEA binds to IPv4 loopback. The QR code and copied details use the [emulator's host alias](https://developer.android.com/studio/run/emulator-networking).
3. Select **Start link**. In the app, tap **扫描配对码** to scan the QR code or **粘贴连接信息** to paste the full invitation from **Copy connection**. For manual entry use the address, port and **Copy code** value. Check the address, then tap **加密连接**. Keep the invitation private. It expires after five minutes or one successful use.
4. End access with **Stop link and revoke pairing** on the computer or **断开连接** on the connected phone. Closing the browser dialog leaves access active. Clearing a pairing offline removes only the phone’s copy, so stop the link on the computer as well.

**记住此电脑** (Remember this computer) is on by default. After successful pairing, Android Keystore protects the phone credential, certificate pin, endpoint and recent project/session selection in the app’s no-backup directory. The phone keeps drafts and transcripts in memory. The Host holds pairing authorization in memory and retains work history under its usual policies. Management credentials remain on the computer.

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

- If the phone cannot reach the computer, check the selected IP and port, routing and firewall policy. A physical phone needs a reachable address. The computer’s loopback address is for local clients.
- If the code expires or certificate verification fails, compare the address and obtain a fresh invitation on the computer. A pairing cannot be resumed across Host restarts.
- When the app returns to the foreground it reconnects and reloads the current view. The running app can retry unconfirmed keyed writes using their original keys. Check history before manually resending after losing the app process or an uncertain outcome.
- If a provider is unavailable, check the project’s bound folder, CLI installation, account sign-in and version on the computer. An installed CLI alone does not establish an authenticated session.

## Build

The Android package is `org.oea.mobile` with `versionName` 4.7.0 and `versionCode` 40801. Use JDK 21, Gradle 8.14.3 and Android SDK Platform 36. Set `ANDROID_HOME` and run from this directory. For an out-of-tree build, copy the source files to an empty external build directory first and set `GRADLE_USER_HOME` outside the checkout.

```sh
gradle :app:assembleDebug
gradle :app:assembleRelease
```

A local release build produces an unsigned APK. Sign it with [apksigner](https://developer.android.com/tools/apksigner) using your own key stored outside the checkout. Verify the signature before installing. Use the same signing identity for updates to your build.

The app uses Kotlin, Jetpack Compose Material 3, CameraX and [ZXing Core](https://github.com/zxing/zxing/tree/zxing-3.5.3/core). The distributed APK includes the OEA MIT license and third-party notices. Camera frames are decoded on the device.

## Direct link v2

The experimental [direct-link protocol 2](../docs/mobile.md) runs independently of control protocol 8.0, OAP 1.0 and state schema 16. The Host verifies project ownership and permissions. The phone can neither set arbitrary working directories nor forward control RPC calls.
