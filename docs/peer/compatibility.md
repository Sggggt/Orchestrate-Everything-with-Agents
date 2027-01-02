# Check remote conversations before an update

[简体中文](#中文说明) · [Supported client builds](../releases/5.2.4.md#compatible-main-conversations)

On the computer that runs the program, open **Connected devices → Tool sharing**, select a program with existing cross-computer conversations and choose **Check upgrade compatibility**. Select or enter the complete version string you plan to install. The check groups conversations by their original build and counts those that may stop working. It includes signed-out chats. A build supported for a new conversation can still differ from the one required by an existing chat.

| Change | What to do |
| --- | --- |
| Native client update | Check the target before allowing the vendor's updater to run. OEA cannot intercept updates made by another application. Keep the required build available while finishing active work. |
| Optional conversation plugin | Review the warning when replacing the plugin in the workbench. Reinstalling a package, even with the same version label, changes its registration. Keep the existing registration if you need those chats. |
| OEA Setup, including a tray update | Setup checks the incoming adapters against stored conversations before replacing the runtime. Cancel to keep the current installation. A headless install stops on a mismatch. After reviewing the impact, use `--allow-incompatible-sessions` to continue. This is separate from `--upgrade-state`. |

The check reads saved versions and the adapter catalog. It does not run the native client or test logins. The built-in adapters in 5.2.4 retain the workspace revision from 5.2.3 when the manifests differ only by the release version. Other upgrades require their own compatibility review. A disabled or replaced adapter cannot regain the prior binding by reusing its name.

## Resume or recover

1. Check the program computer, client version, original sign-in and workspace. Restore the original client build where available and reconnect the same two computers. Check that sharing and project permissions are still granted.
2. Reopen the original chat and refresh. For a signed-out chat, select **Resume conversation**. Check the last saved response and any outstanding approvals before submitting more work.
3. If the original adapter registration or client is unavailable, open the synchronized history on the project computer. Only previously synced pages are available. Start a new chat with a supported version and provide the relevant context yourself. Check earlier receipts and changes before repeating any action. Keep the old chat until you have what you need.

## Control operation

Call `peers.provider_compatibility` on the program computer. With no parameters it inventories saved cross-computer bindings. Set `provider_id` to inspect one program and see its `supported_builds`. For a native upgrade pass the exact build string. For a plugin replacement use `replace_adapter: true` instead of `target_build`.

```json
{"provider_id":"antigravity","target_build":"1.6.7"}
```

For the CLI, save the JSON in a file and run `oea request peers.provider_compatibility --params-file check.json`. The same parameters work with the SDK and control MCP. `affected` counts potentially incompatible conversations. Each group in `items` gives the provider, required build, count and reason. A null reason means the compared versions match. `client_changed` indicates a different target, `unsupported_build` an unavailable original build, and `adapter_changed` an unavailable, changed or proposed replacement adapter. No task, login, message or private transcript is created or returned.

## 中文说明

在运行程序的电脑打开「已连接设备 → 第三方工具共享」，选中已有跨机对话的程序，点「检查升级兼容性」。选择或输入准备安装的完整版本。结果列出原对话使用的版本和可能受影响的数量，包含已登出的对话。支持新建对话的版本未必能继续旧对话。

- **更新原生客户端**时，先核对目标版本。OEA 无法拦截其他程序自行更新。仍有工作要继续时，请保留对应版本。
- **更换选装对话插件**时，先查看工作台提示。即使包的版本号相同，重新安装也会产生新的登记修订。需要继续原对话时请保留原登记。
- **更新 OEA** 时，安装程序会在替换文件前检查新包与原对话的兼容性。取消可保留原安装。无人值守安装遇到不兼容时会停止。确认影响后可以用 `--allow-incompatible-sessions` 继续，它和数据升级参数 `--upgrade-state` 分开生效。

检查只比对已保存的版本和适配器清单。恢复时还会核对实际客户端、账号、工作区和授权。5.2.3 升级到 5.2.4 时，已核验且仅发行版本变化的内置适配器沿用原会话绑定。停用后再启用或重新安装同名插件不能恢复旧登记。

**恢复原对话**时，先在运行电脑恢复所需客户端版本，登录原账号和工作区。重新连接两台电脑，核对程序共享和项目权限，刷新原对话。已登出的对话可点「恢复会话」。如果原版本或原插件登记无法恢复，在项目电脑查看已同步的历史，用支持的版本新建对话并带入必要信息。尚未同步的消息不会出现在本机历史中。先核对原回执和已完成的操作，避免重复执行。
