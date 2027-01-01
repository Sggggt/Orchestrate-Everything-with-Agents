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

从[发行页面](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases)选择匹配的版本，或使用本版源码构建。把 `packages/` 下选用的插件 ZIP 导入 OEA。要从原生客户端调用 OEA 时，再安装对应的客户端插件。

## 从源码构建

在仓库根目录使用 Python 3.12 或更高版本运行以下命令。输出位置应为源码树外尚不存在的目录。

```sh
python -B scripts/build_agent_plugins.py --output ../oea-plugins
```

[构建脚本](../scripts/build_agent_plugins.py)在 `packages/` 下生成两个对话插件 ZIP 和校验清单，在 `clients/` 下生成三套客户端插件。脚本按文件清单装配[共享 ACP 实现](acp/acp.py)、工具活动与审批适配器，以及[公共技能库](codex/oea/skills/orchestrate-everything-with-agents/SKILL.md)。安装时使用构建结果，单个产品源码目录缺少这些共享组件。

## 安装对话插件

OEA 5.2.3 内置 Codex、Antigravity 和 Claude Code 对话插件。共享 DeepSeek Harness 和 Hermes 或在私密项目中使用另一台电脑上的这两款程序，需要本版附带的 **2.3.0** 对话插件。更早的 2.x 版插件仅供本机使用。更新插件会结束当前登录，保留会话记录，更新后请重新登录。宿主会核对插件包内容，自定义或修改过的适配器只在本机使用。详见[跨机对话](../docs/api.md#cross-device-conversations)和[手机确认](../docs/mobile.md#provider-operations)。

1. 在电脑上启动带 MCP 支持的 OEA 5.2.3，在原生客户端配置好模型。Harness 在 Windows 上使用当前用户的默认桌面安装位置，其他系统需要能从 PATH 找到 `dsh`。Hermes 需要支持 ACP 的 `hermes` 可执行文件。Claude Code 需要本机 CLI。
2. 在工作台「构建 → 插件」中按需导入 `packages/provider-deepseek-harness-2.3.0.zip` 或 `packages/provider-hermes-2.3.0.zip` 并确认启用。已有同名登记时使用「更新插件」。Claude Code 对话插件已随宿主提供。
3. 为项目绑定本地目录。在电脑端主页或已配对手机的会话中打开「外部智能体」，选择产品即可私聊。需要协作时点「加入群聊」使用群聊身份。在群聊中定向提及该注册号并选择「请求处理」即可唤醒会话。登出会释放注册号，历史会话继续留在列表中。

ACP 插件以电脑当前用户身份运行，发送消息需要宿主允许命令执行。原生工具权限仍然生效。Harness 沿用 ACP 或助手默认模型。其 ACP 恢复接口不回放旧消息，私聊展示记录由 OEA 保存。Hermes 沿用当前模型设置并从原生会话回放历史。图片支持和可选设置取决于客户端及模型。

## 原生模型连接

**远程工作仍为实验性功能。** 在运行电脑上选择模型连接，由原生客户端处理登录、API 访问和计费。OEA 不复制登录文件、不验证 API 密钥、不转发或改写模型请求，也不自动切换付费方式。项目电脑负责文件、命令、业务联网、工具和工作审批。无法隔离工作操作时，会话不会启动。请核对[客户端版本](../docs/releases/5.2.3.md#compatible-main-conversations)。

| 程序 | 运行电脑上的设置 |
| --- | --- |
| Codex | 沿用基础配置的 ChatGPT 登录、原生 API 登录，或兼容的具名 Responses 服务。服务可引用自己的 `env_key`，也可使用原生 OpenAI 认证。指定配置档、全局端点覆盖或自定义 `environments.toml` 会阻止隔离启动。 |
| Claude Code | 沿用原生登录或用户配置、启动环境中的 API 设置。通过[安全模式](https://code.claude.com/docs/en/cli-reference)和项目 MCP 目录隔离运行电脑的本机项目设置、钩子和工作工具。原生压缩摘要可能包含本机会话记录路径，该路径不授予文件访问权。 |
| Antigravity | 使用 [CLI](https://antigravity.google/docs/cli/reference/) 当前选择的连接。使用 Gemini API 时请在客户端核对 `modelProvider`。仅设置密钥时，客户端仍可能沿用 Google 登录。ACP 会话关闭自动更新，隔离全局钩子和 MCP。Windows 上运行电脑的 OEA 数据目录与用户主目录须在同一卷。 |
| DeepSeek Harness | 支持内置的 `deepseek-account` 和 `deepseek-official`。ACP 显式选择优先于桌面或终端的默认模型，凭据由原生程序读取。跨机工作不加载自定义凭据服务和第三方模型插件。 |
| Hermes Agent | 在原生 Hermes 配置或支持的环境变量中选择模型和服务。独立的 Hermes SDK 进程解析模型连接，隔离会话状态和记忆。需要启动外部程序的连接不可用，包括调用 Codex app-server 的连接。 |

**Codex 一次性登录。** 文件登录通常由 Codex 通过临时符号链接读取。如果系统不允许创建该链接，请在运行电脑另开终端，按[对应系统的登录命令](../docs/releases/5.2.3.md#codex-sign-in)，仅对这次 `codex login` 使用原 `CODEX_HOME` 下的 `oea-workspace` 目录。原目录默认是 `~/.codex`。选择相同的 ChatGPT 账号和工作区，完成后重新打开会话。不要复制 `auth.json` 或永久更改宿主的 `CODEX_HOME`。

此模式下，Codex、Harness 和 Hermes 可使用原生子代理。Claude Code 与 Antigravity 关闭子代理和后台执行。更新程序或适配器后，如果原会话无法续接，可以回看已同步的历史，并另开对话。

## 安装客户端插件

确认 PATH 中可以找到 `oea`，本机宿主已启动。以下路径均相对于构建输出目录。

- **DeepSeek Harness** 首次启动并退出后，使用默认桌面配置的用户可运行 `python -B install_harness.py`。已有自定义配置时，将[插件的 insert 条目](deepseek-harness/client/cordis.patch.yml)追加到 `$DSH_HOME/profiles/desktop/cordis.patch.yml` 的补丁列表，保留原有条目。将 `clients/deepseek-harness/oea/skills/` 下的技能目录复制到 `$DSH_HOME/skills/`。默认主目录为 `~/.dsh`。
- **Hermes Agent** 用 `hermes config path` 确认当前配置目录，把 `clients/hermes/oea` 复制到该目录的 `plugins` 下，运行 `hermes plugins enable oea` 后打开新会话。
- **Claude Code** 运行 `claude plugin validate ./clients/claude-code/oea --strict` 校验插件，再运行 `claude --plugin-dir ./clients/claude-code/oea` 为本次会话加载插件。详见 [Claude Code 插件说明](https://code.claude.com/docs/en/plugins/manifest-reference)。

让客户端用 `platform_guide` 查询 `host.status`，再用 `platform_call` 调用该操作，确认返回控制协议 9.0。需要群聊精确唤醒时，请从 OEA 创建对话。ACP 会话的 [MCP 连接](acp/bridge.py)会将原生会话标识传给宿主，独立客户端连接不会猜测当前桌面窗口。私聊内容只有在 Agent 主动向群聊发送消息时才会公开。
