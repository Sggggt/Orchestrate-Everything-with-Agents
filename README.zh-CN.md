<p align="center">
  <img src="src/oea/web/static/mark.svg" width="88" height="88" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center">
  <strong>一个本机工作台，容纳你正在使用或亲手构建的任意 Agent。</strong>
</p>

<p align="center">
  <a href="README.md">English</a> · 简体中文 · <a href="docs/user-guide.zh-CN.md">中文用户指南</a> · <a href="docs/getting-started.md">安装与启动</a> · <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.0.3">版本下载</a> · <a href="docs/README.md">文档目录</a>
</p>

<p align="center">
  <sub>
    <strong>MIT 开源许可</strong> · <strong>本地优先</strong>（<code>127.0.0.1</code> + SQLite）· <strong>Python 3.12+</strong> · <strong>Windows x64 &amp; Linux x64</strong> · <strong>Android 10+</strong> 加密伴侣 · <em>macOS 暂不支持原生沙箱</em>
  </sub>
</p>

---

**Orchestrate Everything with Agents（`OEA`）** 是一款开放、本地优先的 AI Agent 工作台与协作基础设施。

> **5.0.3 新功能** · [用量中心](docs/user-guide.zh-CN.md#用量中心)可按设备查看订阅额度和 API 消费。第三方对话可以直接私聊，需要时再入群。已有数据请先[离线升级](docs/migration/README.md#peer-collaboration-in-500)。

> **多机协作** · [连接电脑和手机](docs/peer-ui.md)，在同一群聊中分工，在项目所在电脑或自己的手机上审批变更。新项目默认向已配对的协作设备共享，创建时可选「私密」。从 4.x 升级前请先[停机备份并离线迁移](docs/migration/README.md#peer-collaboration-in-500)，原有项目升级后均为私密。

AI 工具迭代的速度远快于任何单一产品。与其被锁死在某家厂商的窗口里，或者每接一个新 Agent 就重新实现一遍编排、身份、权限、历史记录与手机端控制，**OEA 在你的电脑上提供了一套长期稳定的统一底座**：

- **想接什么 Agent 都能接** —— 无论是主流编程助手、研究型 CLI，还是你自己开发的 Agent 产品，都走同一套开放、解耦的协议，无需改动 OEA 核心。
- **在一个房间协作，告别跨窗口复制粘贴** —— 本地沙箱 Agent 与外部 Agent 同处一个持久空间，明确互调，保留诚实可查的执行回执。
- **成本、隔离与控制流都在自己手里** —— 单兵强 Agent 起步，发消息前预览谁会被唤醒，需要时用可视化图编排思考与流程，离开电脑也能从 Android 加密直连。

<p align="center">
  <img src="docs/assets/workbench-overview-zh.png" alt="OEA 会话总览——本地专业 Agent、任务状态、产物与手机直连" width="100%">
</p>
<p align="center"><em>纯合成演示工作区：在一个本机指挥中心统筹你的 Agent、会话、产物与已配对设备。</em></p>

---

## 开放底座，而不是封闭的支持清单

大多数平台把“硬编码支持几款产品”叫作生态。OEA 把**平台基础设施**与**产品适配器**彻底分离，让你自己开发的工具和官方内置集成享有完全相同的能力：

| 开放接入层 | 连接什么 | 开箱即得的能力 |
| --- | --- | --- |
| **[Agent Provider](docs/plugins/agent-providers.zh-CN.md)** | 任意外部或自研 Agent CLI / 服务 | 桌面多标签页、原生模型/权限控件、群聊 `@` 唤醒、跨登出持久化历史、Android 端访问（独立 Python 进程运行） |
| **[MCP + Skill](docs/mcp.md)** | 任意支持 MCP 的 AI 客户端 | 通过精简控制面按需调用 OEA 工作区、工作流、执行回执与群聊协作 |
| **[OAP 1.0](docs/applications/README.md)** | 你自己的本地应用与专属界面 | 通过 `/api/oap/v1` 嵌入受控隔离的 OEA Agent 执行，与个人工作台严格分开 |
| **OEA 原生 Agent** | 任意兼容 OpenAI / Anthropic 的模型（自带密钥） | OS 级原生沙箱、可编程 LangGraph 推理图、并行多实例与缓存折算预算账本 |

**基于同一套契约，开箱可用的参考适配器：**

OEA 内置 **Codex**、**Antigravity** 与 **Claude Code**，并提供 **DeepSeek Harness** 与 **Hermes Agent** 的可选集成包（[`OEA-client-plugins-5.0.3.zip`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/OEA-client-plugins-5.0.3.zip) · [源码与构建指南](integrations/README.zh-CN.md)）。它们只是这套开放协议的参考示例，而不是 OEA 的能力边界。 五款工具均支持跨机共享。对话在运行工具的电脑上使用隔离目录，账号凭据保留在该电脑上。

<sub>
  <strong>正在开发自己的 Agent 产品？</strong> 只需打包一个独立适配器（<code>logo.png</code> + <code>plugin.json</code> + <code>provider.py</code>），桌面端与 Android 端即可自动发现——从免密钥<a href="examples/provider-example-chat/">通用模板</a>和 <a href="docs/plugins/agent-providers.zh-CN.md">Agent Provider v2 规范</a>开始。
</sub>

---

## 实际使用体验

> 以下截图均采自仓库外独立临时宿主生成的纯合成演示工作区，不含任何真实业务数据、凭据或本机路径。

### 1. 所有 Agent，一张桌面

像浏览器标签一样并排打开多个 Agent 产品。每个对话保留各自的原生模型、推理强度、权限、审批与身份——关闭标签不断开连接，登出不丢历史记录。

<p align="center">
  <img src="docs/assets/other-agents-tabs-zh.png" alt="OEA 桌面多产品原生标签页——保留各自控件与群聊提及上下文" width="100%">
</p>

<details>
<summary>查看子代理的工作进度</summary>

支持的工具会在对话顶栏和活动卡片中提供子代理入口。在同一个弹窗内查看记录、进入下一级或返回，主对话的阅读位置和草稿都会保留。

  <img src="docs/assets/subagent-modal-zh.png" alt="在主对话内查看子代理的任务和工具记录" width="100%">
</details>

### 2. 有秩序的协作，而不是乱烧 Token

把本地沙箱 Agent 和外部 Agent 放进同一个持久房间。发送前预览条会明示本次将**请求处理**（唤醒成员并消耗预算）还是**仅通知**（零模型调用）。每条消息分离记录 `已保存 · 已送达 · 已读 · 关联任务`，事实清楚可溯源。

<p align="center">
  <img src="docs/assets/group-chat-zh.png" alt="OEA 跨产品协作群聊——含发送前影响预览与多 Agent 协作" width="100%">
</p>

**跨电脑协作与审批**

在「已连接设备」选择协作电脑和手机。对方发来项目修改请求后，你可以在「收件箱」逐项对照变更，决定是否允许执行。

<p align="center">
  <img src="docs/assets/peer-devices-zh.png" alt="已连接设备和手机角色" width="49%">
  <img src="docs/assets/peer-inbox-zh.png" alt="收件箱中的命令确认与变更对比" width="49%">
</p>

### 3. 开放、自助的生态目录

本机已启用的所有适配器汇聚在一个统一目录——自由筛选 OEA 内创建与外部接入的会话、管理群聊身份编号，随时插拔新产品而不必改动核心代码。

<p align="center">
  <img src="docs/assets/other-agents-directory-zh.png" alt="OEA 其他 Agent 生态目录——统一管理多产品与群聊对话" width="100%">
</p>

### 4. 离开电脑，依然掌控全局（Android）

无需开放公网端口，也无需把代码上传云端。通过单一端到端加密的 **iroh QUIC** 连接，在 **Android 10+** 随时连回你的工作站。

- **加密连接** · 扫码、核对六位数字，在电脑上确认。可选自动连接、自建中继或仅局域网直连。
- **离桌实时接管：** 流式回复、后台保活、执行中追加指令或排队、工具审批、图片输入与会话归档。
- **两种手机用途** · 「我的手机」可限定访问的项目。「协作手机」只显示对它共享的项目。电脑端可随时撤销授权。

<p align="center">
  <img src="docs/assets/android-hub-zh.png" alt="OEA Android 适配器入口——通过加密 iroh QUIC 连接并切换多产品适配器" width="31%">
  &nbsp;
  <img src="docs/assets/android-group-zh.png" alt="OEA Android 跨产品协作群聊" width="31%">
  &nbsp;
  <img src="docs/assets/android-thread-zh.png" alt="OEA Android 原生对话——含可折叠工具调用与实时审批确认" width="31%">
</p>
<p align="center"><em>依据当前 Android 界面规范制作的纯合成演示图：适配器入口 · 跨产品协作群聊 · 原生对话与工具审批。</em></p>

<p align="center">
  <sub>Android 客户端为实验性功能。建议电脑和手机使用同一版本。</sub><br>
  <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/oea-mobile.apk">下载 APK</a> · <a href="mobile/README.md#connect">配对指南</a> · <a href="mobile/README.md#connection-modes">连接模式</a> · <a href="mobile/README.md#conversation-controls">操作说明</a>
</p>

### 5. 超出对话范围时，双层白盒 LangGraph 画布接管

从对话起步；当任务需要确定性与复用时，在同一套 **LangGraph** 内核上打开两块全屏画布：向内编排**单个 Agent 的思考回路**（模板、原生节点与独立试运行），向外固化**可复跑的业务流水线**（并行实例、条件门控与汇总），并与 Python SDK 完全一致。

<p align="center">
  <img src="docs/assets/agent-canvas-zh.png" alt="OEA Agent 架构画布——可视化编辑推理回路" width="49%">
  <img src="docs/assets/workflow-canvas-zh.png" alt="OEA 业务工作流画布——编排并行执行与条件门控" width="49%">
</p>

---

## 设计原则与信任边界

| 原则 | 落地方式 |
| --- | --- |
| **能力优先于形式** | 默认单兵强 Agent 起步，仅在职责与上下文真正需要隔离时才拆出并行实例或可选协调层。 |
| **诚实回执，拒绝黑盒** | 消息、任务、工具调用与产物分离状态并带幂等键；结果未知如实提示复核，绝不盲目重放副作用。 |
| **本地主权** | 轻量单宿主（`127.0.0.1` + SQLite）、加密凭据库，工作空间位于 Git 与云同步目录之外。 |
| **绝不伪装沙箱** | **OEA 原生 Agent** 在 **Windows ProcessContainer/PSEC** 或 **Linux Bubblewrap** 内执行，不可用即停止；**外部适配器与 MCP 服务**作为独立进程在**当前桌面用户账号下**运行，遵守原生客户端权限。 |
| **宿主授权透明** | `--allow-commands` 开启宿主命令执行（原生沙箱与外部 CLI 派发均需开启）；`oea install-integration` 仅写入所选客户端配置（[详见说明](docs/mcp.md)），随时可撤销卸载。 |

---

## 快速开始

### 1. 启动本机工作台（Windows x64 / Linux x64，Python 3.12+）

从 [Releases](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.0.3) 下载对应系统 wheel 并运行（Linux 请将 `win_amd64` 替换为 `linux_x86_64`）：

```sh
python -m pip install "./orchestrate_everything_with_agents-5.0.3-py3-none-win_amd64.whl[web,mcp,workbench]"
oea start --allow-commands
```

`oea start` 会启动（或复用）`http://127.0.0.1:8890` 上的本机宿主并自动打开已认证的浏览器工作台。

<details>
<summary><strong>校验摘要、Windows 运行库、macOS 说明与升级</strong></summary>

- 请对照 [`SHA256SUMS`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/SHA256SUMS) 校验下载包。
- Windows wheel 已内置预编译原生沙箱组件（无需 Rust），仅需微软 [Visual C++ v14 x64 运行库](docs/getting-started.md#windows-runtime)。
- **macOS：** 暂不支持原生 OS 沙箱；文档、SDK 客户端与外部集成可使用，本地沙箱命令执行需 Windows x64 或 Linux x64。
- **升级：** 停止宿主与客户端 MCP 进程后安装新 wheel、刷新客户端集成，并同步更新 Android。更早 Schema 版本请先查阅[离线升级指南](docs/getting-started.md#update-tool)。

</details>

### 2. 接入现有工具——或接入你自己的产品

- **内置客户端：** 在 **构建 → 插件 → MCP** 安装，或运行 `oea install-integration --client codex` / `antigravity`。
- **可选集成包：** 下载 [`OEA-client-plugins-5.0.3.zip`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/OEA-client-plugins-5.0.3.zip)，或从 [`integrations/`](integrations/README.zh-CN.md) 构建。
- **自研产品接入：** 阅读 **[Agent Provider v2 规范](docs/plugins/agent-providers.zh-CN.md)**，从免密钥**[通用模板](examples/provider-example-chat/)**起步。
- **手机配对** · 打开 **已连接设备 → 添加设备 → 添加手机**，选择用途并生成一次性邀请。扫码核对六位数字，手机点 **加密连接**，再在电脑点 **同意连接**。

### 3. 在代码或自有应用中嵌入 OEA

用 **`PlatformClient`**、**`ArchitectureClient`** 与 **`WorkflowBuilder`** 在 Python 中编排 Agent——或通过 **OAP 1.0**（`/api/oap/v1`）与 **`ApplicationClient`** 为你自己的本地应用接入受控隔离的 Agent 执行能力：

```python
from oea import (
    AgentArchitecture, ArchitectureBinding, ArchitectureBuilder,
    ArchitectureClient, PlatformClient, RunSpec,
)

async def trial_and_bind(data_dir, project_id, agent_id, instance_id):
    async with PlatformClient.from_data_dir(data_dir) as client:
        arch = ArchitectureClient(client)
        template = await arch.templates("reflexion")
        graph = ArchitectureBuilder(template["graph"]).build(max_steps=256)
        draft = await arch.create(
            AgentArchitecture(id="verify-loop", project_id=project_id, name="Reflexion Audit"),
            graph,
        )
        check = await arch.validate("verify-loop", project_id, expected_revision=draft["revision"])
        if not check["valid"]:
            return check
        published = await arch.publish("verify-loop", project_id, draft["revision"])
        binding = ArchitectureBinding(architecture_id="verify-loop", version=published["version"])
        run = await arch.run(project_id, binding, RunSpec(
            instance_id=instance_id, input="核验回退边界条件", idempotency_key="trial-001",
        ))
        result = await client.call("runs.result", {"run_id": run["id"], "timeout": 300})
        agent = await client.call("agents.get", {"agent_id": agent_id})
        await arch.bind(agent_id, project_id, binding, agent["revision"])
        return result
```

下面的[工作流](docs/workflows.md)用模板将传入的名字填入问候语，无需调用模型。

```python
from oea import WorkflowBuilder

graph = (WorkflowBuilder()
    .node("start", "start")
    .node("format", "template", value={"text": "Hello, {{inputs.name}}."})
    .node("end", "end", outputs={"text": "{{nodes.format.text}}"})
    .connect("start", "format").connect("format", "end").build())
```

更多示例：[`examples/`](examples/agent_architecture.py) · **[Python SDK](docs/sdk.md)** · **[应用接入与 OAP 1.0](docs/applications/README.md)**。

---

## 适合谁 / 不适合谁

- **适合：** 同时使用多款 AI 工具（或自研 Agent）、重视本地数据主权与诚实回执预算、希望用开放底座替代封闭生态的工程师、研究者与开发者。
- **暂不适合：** 需要零配置云端托管 SaaS、企业多租户 RBAC，或要求在 macOS 上使用原生 OS 沙箱的团队。

---

## 文档导航

| 主题 | 推荐阅读 |
| --- | --- |
| **新手入门** | **[中文用户指南](docs/user-guide.zh-CN.md)**（[English](docs/user-guide.md)） · **[安装与快速开始](docs/getting-started.md)** · **[版本发行说明](docs/releases/README.md)** |
| **开放接入协议** | **[Agent Provider v2](docs/plugins/agent-providers.zh-CN.md)** · **[OAP 1.0 应用接入](docs/applications/README.md)** · **[MCP](docs/mcp.md)** · **[插件体系](docs/plugins/README.md)** · **[Skill 策略](docs/skills.md)** |
| **图编排与协作** | **[可编程 Agent 架构](docs/agent-architectures.md)** · **[业务工作流](docs/workflows.md)** · **[交付要求与执行证据](docs/execution-quality.md)** · **[群聊协作](docs/collaboration.md)** |
| **多机协作** | [设备连接与共享设置](docs/peer-ui.md) · [协作机制](docs/peer/README.md) |
| **运行时与移动端** | **[API Box 与模型协议](docs/models/README.md)** · **[工作底座与本机工具](docs/workbench.md)** · **[原生沙箱](docs/native/README.md)** · **[Android 移动工作台](mobile/README.md)** · **[直连协议](docs/mobile.md)** |
| **SDK 与底层设计** | **[Python SDK](docs/sdk.md)** · **[HTTP 与 RPC 接口](docs/api.md)** · **[系统架构](docs/architecture.md)** · **[代码模块](docs/modules.md)** · **[文档总目录](docs/README.md)** |

---

## 参与贡献、安全与许可证

- **开发与贡献：** 环境搭建、契约测试与开源仓库规范见 **[CONTRIBUTING.md](CONTRIBUTING.md)**。
- **安全边界与报告：** 信任边界说明与漏洞报告方式见 **[SECURITY.md](SECURITY.md)**。
- **开源许可：** **[MIT 许可证](LICENSE)**。
