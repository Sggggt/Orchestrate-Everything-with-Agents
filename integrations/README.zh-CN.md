# DeepSeek Harness、Hermes Agent 和 Claude Code 插件

[English](README.md) · [Agent Provider v2 开发指南](../docs/plugins/agent-providers.zh-CN.md) · [MIT 许可证](../LICENSE)

要在 OEA 电脑端和手机端打开私聊、通过群聊定向唤醒会话，请在宿主电脑安装**对话插件**。要从原生客户端查询或操作 OEA，请安装包含控制 MCP 和完整 Skill 的**客户端插件**。两者可分别安装。

| 产品 | OEA 对话插件 | 客户端源码 |
| --- | --- | --- |
| DeepSeek Harness | [可选 ACP 适配器](deepseek-harness/provider/provider.py) | [桌面 MCP 配置](deepseek-harness/client/cordis.patch.yml)和[安装脚本](deepseek-harness/install_harness.py) |
| Hermes Agent | [可选 ACP 适配器](hermes/provider/provider.py) | [插件清单](hermes/client/plugin.json)和 [MCP 配置](hermes/client/mcp.json) |
| Claude Code | [内置 stream-json 适配器](claude-code/provider/provider.py) | [Claude 插件清单和 MCP 配置](claude-code/client/.claude-plugin/plugin.json) |

[发行清单](catalog.json)还包含 [Codex](codex/provider/provider.py) 和 [Antigravity](antigravity/provider/provider.py) 的对话插件。对应客户端分别按 [Codex 安装说明](codex/README.zh-CN.md)和 [Antigravity 安装说明](antigravity/README.zh-CN.md)配置。插件进程以当前桌面用户的权限执行代码，请只安装可信来源的插件。

## 下载发行包

下载 [OEA-client-plugins-5.0.3.zip](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/OEA-client-plugins-5.0.3.zip)，核对同版 [SHA256SUMS](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/SHA256SUMS) 后解压。把 `packages/` 下选用的对话插件 ZIP 导入 OEA，把 `clients/` 下的客户端插件装到对应原生客户端。安装对话插件后即可在 OEA 中使用，独立客户端调用 OEA 时再安装客户端插件。

## 从源码构建

在仓库根目录使用 Python 3.12 或更高版本运行以下命令。输出位置应为源码树外尚不存在的目录。

```sh
python -B scripts/build_agent_plugins.py --output ../oea-plugins
```

[构建脚本](../scripts/build_agent_plugins.py)在 `packages/` 下生成两个对话插件 ZIP 和校验清单，在 `clients/` 下生成三套客户端插件。脚本按文件清单装配[共享 ACP 实现](acp/acp.py)、工具活动与审批适配器，以及[公共技能库](codex/oea/skills/orchestrate-everything-with-agents/SKILL.md)。安装时使用构建结果，单个产品源码目录缺少这些共享组件。

## 安装对话插件

OEA 5.0.3 内置 Codex、Antigravity 和 Claude Code 对话插件。DeepSeek Harness 和 Hermes 的跨机共享需要本版附带的 **2.1.2** 对话插件。已有 2.0.0、2.1.0 或 2.1.1 插件可继续在本机使用。更新插件会结束当前登录，保留会话记录，更新后请重新登录。宿主会核对插件包内容，自定义或修改过的适配器只在本机使用。详见[跨机对话](../docs/api.md#cross-device-conversations)和[手机确认](../docs/mobile.md#provider-operations)。

1. 在电脑上启动带 MCP 支持的 OEA 5.0.3，在原生客户端配置好模型。Harness 在 Windows 上使用当前用户的默认桌面安装位置，其他系统需要能从 PATH 找到 `dsh`。Hermes 需要支持 ACP 的 `hermes` 可执行文件。Claude Code 需要本机 CLI。
2. 在工作台「构建 → 插件」中按需导入 `packages/provider-deepseek-harness-2.1.2.zip` 或 `packages/provider-hermes-2.1.2.zip` 并确认启用。已有同名登记时使用「更新插件」。Claude Code 对话插件已随宿主提供。
3. 为项目绑定本地目录。在电脑端群聊或已配对手机中打开「其他 Agent」，选择产品即可私聊。需要协作时点「加入群聊」使用群聊身份。在群聊中定向提及该注册号并选择「请求处理」即可唤醒会话。登出会释放注册号，历史会话继续留在列表中。

ACP 插件以电脑当前用户身份运行，发送消息需要宿主允许命令执行。原生工具权限仍然生效。Harness 默认选择 `deepseek-flash`，其 ACP 恢复接口不回放旧消息，私聊展示记录由 OEA 保存。Hermes 沿用当前模型设置并从原生会话回放历史。图片支持和可选设置取决于客户端及模型。

## 安装客户端插件

确认 PATH 中可以找到 `oea`，本机宿主已启动。以下路径均相对于构建输出目录。

- **DeepSeek Harness** 首次启动并退出后，使用默认桌面配置的用户可运行 `python -B install_harness.py`。已有自定义配置时，将[插件的 insert 条目](deepseek-harness/client/cordis.patch.yml)追加到 `$DSH_HOME/profiles/desktop/cordis.patch.yml` 的补丁列表，保留原有条目。将 `clients/deepseek-harness/oea/skills/` 下的技能目录复制到 `$DSH_HOME/skills/`。默认主目录为 `~/.dsh`。
- **Hermes Agent** 用 `hermes config path` 确认当前配置目录，把 `clients/hermes/oea` 复制到该目录的 `plugins` 下，运行 `hermes plugins enable oea` 后打开新会话。
- **Claude Code** 运行 `claude plugin validate ./clients/claude-code/oea --strict` 校验插件，再运行 `claude --plugin-dir ./clients/claude-code/oea` 为本次会话加载插件。详见 [Claude Code 插件说明](https://code.claude.com/docs/en/plugins/manifest-reference)。

让客户端用 `platform_guide` 查询 `host.status`，再用 `platform_call` 调用该操作，确认返回控制协议 9.0。需要群聊精确唤醒时，请从 OEA 创建对话。ACP 会话的 [MCP 连接](acp/bridge.py)会将原生会话标识传给宿主，独立客户端连接不会猜测当前桌面窗口。私聊内容只有在 Agent 主动向群聊发送消息时才会公开。
