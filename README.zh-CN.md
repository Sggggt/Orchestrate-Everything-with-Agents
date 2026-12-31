<p align="center">
  <img src="src/oea/web/static/mark.svg" width="88" height="88" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center">
  <strong>一个本机工作台，统一驾驭你使用、共享或亲手构建的任意 Agent。</strong>
</p>

<p align="center">
  <a href="README.md">English</a> · 简体中文 · <a href="docs/user-guide.zh-CN.md">中文用户指南</a> · <a href="docs/getting-started.md">安装与启动</a> · <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.2.2">版本下载（v5.2.2）</a> · <a href="docs/README.md">文档目录</a>
</p>

<p align="center">
  <sub>
    <strong>MIT 开源许可</strong> · <strong>本地优先</strong>（<code>127.0.0.1</code> + SQLite）· <strong>内含 Python</strong> · <strong>Windows x64 &amp; Linux x64</strong> · <strong>Android 10+</strong> 加密伴侣 · <em>macOS 暂不支持原生沙箱</em>
  </sub>
</p>

---

**Orchestrate Everything with Agents（`OEA`）** 是一款开放、本地优先的 AI Agent 工作台与协作基础设施。

项目在笔记本上，Codex 登录在工作站上，同事想请你的审查助手看一段代码。用 OEA，你可以分别决定程序在哪台电脑运行、项目在哪台电脑工作，以及谁能联系哪些助手。

- **所有 Agent，一张桌面** —— 像浏览器标签一样并排运行 Codex、Claude Code、Antigravity、DeepSeek Harness、Hermes Agent、OEA 原生沙箱 Agent 或你自研的工具。随时直接开启独立私聊，需要协作时一键 **加入群聊**。
- **远程工作（实验性功能）**　从项目电脑借用另一台电脑上的程序。你只需描述任务，模型就能在项目电脑读写文件、运行命令、使用已授权的网络和工具。私密项目也能用。
- **远程协作（实验性功能）**　把项目共享给指定电脑或手机，逐个助手决定谁能发起私聊、谁能在群里 @ 它。助手的创建、模型和工作目录只在项目电脑管理。
- **Android 移动工作台**　离开电脑后继续看回复、回答问题、处理授权范围内的请求和下载成果。
- **统一用量中心，看清每一分额度与花费** —— 在同一张仪表盘（以及对话底部摘要栏）里对照订阅额度窗口、API 消费、订阅折算与含缓存 Token 用量，按执行电脑、来源与时间段自由筛选。
- **超出对话范围时，白盒可控接管** —— 发消息前预览 **请求处理 / 仅通知** 影响范围、弹窗只读查看嵌套 **子代理**、用双层 **LangGraph** 画布可视化编排推理与流水线，或通过 **OAP 1.0** 将沙箱 Agent 嵌入你自己的应用。

<p align="center">
  <img src="docs/assets/workbench-overview-zh.png" alt="OEA 5.1.0 会话概览深色主题——本地与跨设备 Agent、执行任务、产物、用量中心导航与已连接设备" width="100%">
</p>
<p align="center"><em>纯合成演示工作区（展示 OEA 5.1.0 全新中性深色主题，深浅外观与中英语言独立切换）：在一个本机指挥中心统筹你的 Agent、任务、产物、用量与已配对设备。</em></p>

---

## 开放底座，而不是封闭的支持清单

自研工具可通过适配器接入桌面标签页、群聊与 Android。可用的控件、历史记录和用量事件取决于插件声明并实现的能力。

| 开放接入层 | 连接什么 | 开箱即得的能力 |
| --- | --- | --- |
| **[Agent Provider v2](docs/plugins/agent-providers.zh-CN.md)** | 任意外部或自研 Agent CLI / 服务 | 桌面多标签页、原生模型/权限控件、独立私聊或群聊 `@` 唤醒、登出后保留历史与 Android 访问（独立 Python 进程运行） |
| **[MCP + Skill](docs/mcp.md)** | 任意支持 MCP 的 AI 客户端 | 通过精简双工具控制面按需调用 OEA 工作区、工作流、执行回执与群聊协作 |
| **[OAP 1.0](docs/applications/README.md)** | 你自己的本地应用与专属界面 | 通过 `/api/oap/v1` 嵌入受控隔离的 OEA Agent 执行，能力取交集并与个人工作台严格隔离 |
| **OEA 原生 Agent** | 任意兼容 OpenAI / Anthropic 的模型（自带密钥） | OS 级原生沙箱、可编程 LangGraph 推理图、并行多实例与缓存折算预算账本 |

**基于同一套契约，开箱可用的参考适配器：**

OEA 内置 **Codex**、**Antigravity** 与 **Claude Code**，并提供 **DeepSeek Harness** 与 **Hermes Agent** 的[可选集成包](integrations/README.zh-CN.md)。在共享项目中，所有者可分别开放已有助手的私聊和群聊 @。在 5.2.2 中，私密项目也能借用已配对电脑上的程序。命令、文件和选定工具在项目电脑上执行。五款程序均可在兼容会话中调用原生子代理。详见[版本与账号要求](docs/releases/5.2.2.md#compatible-main-conversations)。

<sub>
  <strong>正在开发自己的 Agent 产品？</strong> 安装并启用独立适配器（<code>logo.png</code> + <code>plugin.json</code> + <code>provider.py</code>），桌面端与 Android 端即可自动发现——从免密钥<a href="examples/provider-example-chat/">通用模板</a>和 <a href="docs/plugins/agent-providers.zh-CN.md">Agent Provider v2 规范</a>起步。
</sub>

---

## 实际使用体验

> 工作环境和多机协作截图来自 OEA 5.2.0。其他桌面截图展示 5.1.0 的合成工作区。Android 配图为界面示意图。

### 1. 多产品原生标签页、独立私聊与子代理只读透视

像浏览器标签一样并排打开多款 Agent 产品。无需注册群聊账号即可直接发起**独立私聊**，任务需要团队配合时随时点击顶栏 **加入群聊**。每个标签保留各自的原生模型、推理强度、权限、审批与底部实时额度提示——关闭标签不断开连接，登出不丢历史记录。

<p align="center">
  <img src="docs/assets/other-agents-tabs-zh.png" alt="OEA 5.1.0 桌面多产品原生标签页——保留各自控件、子代理入口与底部订阅额度摘要" width="100%">
</p>

<details>
<summary><strong>不离开主对话，只读透视嵌套子代理进度</strong></summary>

支持的工具会在对话顶栏和活动卡片中提供 **子代理** 入口。在同一弹窗内查看子代理记录、进入下一级或按路径返回，主对话的草稿与阅读位置完整保留。

  <img src="docs/assets/subagent-modal-zh.png" alt="在 OEA 5.1.0 主对话内只读查看子代理的任务与工具记录" width="100%">
</details>

### 2. 跨工具、跨电脑的统一用量中心

告别“不知道哪个订阅快触顶、API 到底花在哪台机器上”的盲区。**用量中心**把 **订阅账号额度窗口**（Codex、Claude Code 剩余百分比与重置时间）、**API 消费**、**订阅折算** 与 **含缓存 Token 明细** 汇聚到同一视图，覆盖 OEA 原生 Agent、OEA 内第三方对话以及支持的本机客户端历史（Codex、Claude Code、DeepSeek Harness、Hermes Agent 与 Antigravity 实时费用）。

按 **运行电脑**、**来源** 或 **时段**（今天 / 7 天 / 30 天 / 90 天）自由筛选；还可按需向指定协作电脑共享用量汇总（绝不共享私聊正文），并在对话底栏一键点开实时额度明细。

<p align="center">
  <img src="docs/assets/usage-center-zh.png" alt="OEA 5.1.0 用量中心——展示 Codex 与 Claude Code 账号额度、API 消费、订阅折算、Token 用量与多设备 7 天对比柱图" width="100%">
</p>

### 3. 有秩序的协作群聊，拒绝失控消耗

把本地沙箱 Agent、外部产品和协作电脑请进同一个持久房间。发送前，输入框上方预览条会明确提示本次是 **请求处理**（唤醒指定成员并消耗预算）还是 **仅通知**（零模型调用）。每条消息分离记录 `已保存 · 已送达 · 已读`，原生支持离线 LaTeX 公式渲染与图文混排，轻点成员头像即可直达获准查看的原会话。

<p align="center">
  <img src="docs/assets/group-chat-zh.png" alt="OEA 5.1.0 跨产品跨电脑协作群聊——含离线 LaTeX 公式、设备标记与请求处理/仅通知发送前预览" width="100%">
</p>

### 4. 远程工作（实验性功能）

在运行程序的电脑上打开 **已连接设备 → 第三方工具共享**，把程序共享给项目电脑。在项目电脑的 **外部智能体** 里选择运行设备和程序，确认“运行于”和“工作于”，再勾选这次对话需要的权限、插件、MCP 服务和 Skills。

例如，在 Linux 笔记本上打开私密项目，借用 Windows 工作站的 Codex 修复测试。文件修改、编译、测试和业务联网都在笔记本执行。工作站保留登录、原生会话和模型用量。程序及其模型服务会收到对话、必要文件片段与工具结果。连接中断时，工作不会转到工作站执行。[查看兼容版本和账号要求](docs/releases/5.2.2.md#compatible-main-conversations)

<p align="center">
  <img src="docs/assets/remote-work-zh.png" alt="在项目电脑新建 Codex 对话，选用实验室工作站上的程序并授权本机命令、联网、接口文档和代码审查 Skill" width="86%">
</p>

在已有对话里打开 **工作环境**，随时增减插件、MCP 服务和 Skills。新增工具在下次发送时加载。打开 **审阅** 查看项目电脑上的 Git 变更，选中代码行、写下评语，再把评语加入对话草稿，确认后交给 Agent 修改。

### 5. 远程协作（实验性功能）

**换台电脑，继续同一条对话。** 已获项目和对应第三方程序两项访问权的电脑，可以在共享项目中查看已有投影对话并接管。原对话、工作目录和文件留在各自的设备上。项目电脑可随时收回控制。

在 **已连接设备** 中配对电脑或手机，核对两端的六位数字。连接使用端到端加密的 iroh QUIC。打开 **项目设置 → 多机协作**，把项目从私密改为共享，再选择协作设备。即使设备能看到项目，助手的两项权限也默认关闭。

图中的协作者能私聊技术文档助手，只能在群里 @ 代码审查助手。测试助手同时接受两种联系。协作者可以查看自己的对话和成果，不能读取别人的私聊。项目改名和新建本机第三方对话可由所有者在 **收件箱** 审批。[查看设备与授权指南](docs/peer-ui.md)

<p align="center">
  <img src="docs/assets/peer-devices-zh.png" alt="OEA 5.1.0 已连接设备——管理协作电脑、我的手机、协作手机与工具共享" width="49%">
  <img src="docs/assets/remote-share-zh.png" alt="多机协作中选择共享设备，分别勾选每个助手的允许对话和允许群聊 @ 权限" width="49%">
</p>

<details>
<summary><strong>统一的外部智能体目录：跨本机与协作电脑一览无余</strong></summary>

一键切换 **本机** 与已配对协作电脑、筛选 **OEA 创建** 与 **外部接入** 会话，一眼区分 **已入群**、**私聊** 与 **历史** 状态——插拔新产品适配器无需改动核心代码。

  <img src="docs/assets/other-agents-directory-zh.png" alt="OEA 5.1.0 外部智能体目录——跨设备切换、五款适配器入口与已入群/私聊/历史状态" width="100%">
</details>

### 6. 离开电脑，依然掌控全局（Android 移动工作台）

无需开放公网端口，也无需把代码上传云端。通过端到端加密的 **iroh QUIC** 在 **Android 10+** 随时连回你的工作站，支持深色和浅色 Material 3 主题。底栏提供 **项目、最近、设置**，按授权显示 **收件箱、用量**。

- **核验加密配对：** 扫码或粘贴一次性邀请，核对两端六位数字并在电脑同意；可选 **自动**、**自建中继** 或 **仅直连**。
- **两种手机角色：** **我的手机** 可访问私密项目、用量汇总与审批收件箱（支持限定项目范围）；**协作手机** 仅见获准共享项目，电脑端随时撤销。
- **离桌实时接管：** 流式回复、后台前台服务保活、执行中追加指令或排队、实时工具与命令审批、图片上传、设备端离线语音听写（Android 12+）、离线 LaTeX 排版与移动端 **用量中心**。

<p align="center">
  <img src="docs/assets/android-hub-zh.png" alt="OEA 5.1.0 Android 会话与适配器入口——显示 iroh QUIC 加密连接、五款适配器与已授权的 5 栏底栏导航" width="31%">
  &nbsp;
  <img src="docs/assets/android-thread-zh.png" alt="OEA 5.1.0 Android 全屏原生对话——含可折叠工具调用、实时命令确认审批与底栏剩余额度提示" width="31%">
  &nbsp;
  <img src="docs/assets/android-usage-zh.png" alt="OEA 5.1.0 Android 用量中心——查看 Codex 与 Claude Code 额度、API 消费、订阅折算与多设备对比图" width="31%">
</p>
<p align="center"><em>依据 OEA 5.1.0 Android 界面规范制作的纯合成演示图：会话与适配器入口 · 全屏对话与实时工具审批 · 移动端用量中心。</em></p>

<p align="center">
  <sub>建议电脑与手机保持同一版本（5.2.2，构建号 50202）。</sub><br>
  <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.2/oea-mobile.apk">下载 APK</a> · <a href="mobile/README.md#connect">配对指南</a> · <a href="mobile/README.md#connection-modes">连接模式</a> · <a href="mobile/README.md#conversation-controls">操作说明</a>
</p>

### 7. 超出对话范围时，双层白盒 LangGraph 画布接管

从对话起步；当任务需要确定性与复用时，在同一套 **LangGraph** 内核上打开两块全屏画布：**智能体架构画布** 向内编排单个 Agent 的思考回路（内置模板、原生节点与独立试运行），**工作流画布** 向外固化可复跑的并行与条件门控流水线，并与 Python SDK 完全一致。

<p align="center">
  <img src="docs/assets/agent-canvas-zh.png" alt="OEA 5.1.0 Agent 架构画布——可视化编辑 15 节点核验与发布审计推理回路" width="49%">
  <img src="docs/assets/workflow-canvas-zh.png" alt="OEA 5.1.0 业务工作流画布——可视化编排并行实例评测与条件发布门控" width="49%">
</p>

---

## 设计原则与信任边界

| 原则 | 落地方式 |
| --- | --- |
| **能力优先于形式** | 默认单兵强 Agent 或外部独立私聊起步，仅在职责与上下文真正需要隔离时才拆出群聊协作、并行实例或可选协调层。 |
| **诚实回执与清晰账本** | 消息、任务、工具调用与产物分离状态并带幂等键；结果未知如实提示复核，绝不盲目重放副作用。用量始终归属运行 Agent 或工具的电脑，API 消费与订阅折算严格分列。 |
| **本地主权** | 轻量单宿主（`127.0.0.1` + SQLite）、本机加密凭据库，工作空间位于 Git 与云同步目录之外；多设备间通过加密 QUIC 点对点互联。 |
| **绝不伪装沙箱** | **OEA 原生 Agent** 在 **Windows ProcessContainer/PSEC** 或 **Linux Bubblewrap** 内执行，不可用即停止；**外部适配器与 MCP 服务**作为独立进程在**当前桌面用户账号下**运行，遵守原生客户端权限。 |
| **宿主授权透明** | `--allow-commands` 开启宿主命令执行（原生沙箱与外部 CLI 派发均需开启）；`oea install-integration` 仅写入所选客户端配置（[详见说明](docs/mcp.md)），随时可撤销卸载。 |

---

## 快速开始

### 1. 安装并打开工作台

下载 [Windows x64 安装程序](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.2/OEA-Setup-5.2.2-windows-x64.exe) 或 [Linux x86_64 安装程序](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.2/OEA-Setup-5.2.2-linux-x86_64.run)。Windows 双击运行，Linux 允许文件作为程序执行后打开。安装向导提供目录选择、进度和错误提示，内含 Python、应用依赖和原生组件。

安装后双击桌面的 **OEA** 图标即可打开工作台。系统托盘可查看后台任务、检查更新和退出。安装更新前会征求确认。[安装、升级与卸载](docs/getting-started.md#update-tool) · [5.1.1 下载迁移说明](docs/releases/desktop-downloads.md)

<details>
<summary><strong>校验摘要、Windows 运行库与旧版升级</strong></summary>

- 请对照 [`SHA256SUMS`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.2/SHA256SUMS) 校验下载包。
- Windows Setup 会检查 [Microsoft Visual C++ v14 x64 运行库](docs/getting-started.md#windows-runtime)。缺失或版本偏低时，按提示从微软获取并安装或修复。
- **macOS：** 暂不支持原生 OS 沙箱；文档、SDK 客户端与外部集成可使用，本地沙箱命令执行需 Windows x64 或 Linux x64。
- **从 4.x 至 5.1.2 升级**　停止宿主和客户端 MCP，备份后[离线转换到 Schema 21](docs/migration/README.md#peer-collaboration-in-500)。4.x 项目默认私密，5.x 保留原共享范围。升级后逐个选择允许对话和群聊 @ 的助手。

</details>

### 2. 接入工具与设备

- **内置客户端：** 打开 **构建 → 插件 → MCP**，或运行 `oea install-integration --client codex` / `antigravity`。
- **可选适配器包：** 下载 [`OEA-client-plugins-5.2.2.zip`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.2/OEA-client-plugins-5.2.2.zip)（含 DeepSeek Harness 与 Hermes Agent），或从 [`integrations/`](integrations/README.zh-CN.md) 构建。
- **自研产品接入：** 阅读 **[Agent Provider v2 规范](docs/plugins/agent-providers.zh-CN.md)**，从免密钥**[通用模板](examples/provider-example-chat/)**起步。
- **连接电脑或手机：** 打开 **已连接设备 → 添加设备**，选择 **连接电脑** 或 **添加手机**，选定角色与连接方式并生成一次性邀请。粘贴到另一台电脑或用 Android 扫码，核对两端六位数字，手机点 **连接**，再在电脑点 **同意连接**。

### 3. 在 Python 中编排或通过 OAP 1.0 嵌入自有应用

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

下面是一个零模型调用的确定性[工作流](docs/workflows.md)示例：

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

- **适合：** 跨设备同时使用多款 AI 工具（或自研 Agent）、重视本地数据主权与诚实回执预算、希望在一个工作台统一掌控额度与协作的工程师、研究者与开发者。
- **暂不适合：** 需要零配置云端托管 SaaS、企业多租户 RBAC，或要求在 macOS 上使用原生 OS 沙箱的团队。

---

## 文档导航

| 主题 | 推荐阅读 |
| --- | --- |
| **新手入门** | **[中文用户指南](docs/user-guide.zh-CN.md)**（[English](docs/user-guide.md)） · **[安装与快速开始](docs/getting-started.md)** · **[OEA 5.2.2 说明](docs/releases/5.2.2.md)** · **[历史版本](docs/releases/README.md)** |
| **开放接入协议** | **[Agent Provider v2](docs/plugins/agent-providers.zh-CN.md)** · **[OAP 1.0 应用接入](docs/applications/README.md)** · **[MCP](docs/mcp.md)** · **[插件体系](docs/plugins/README.md)** · **[Skill 策略](docs/skills.md)** |
| **图编排与协作** | **[可编程 Agent 架构](docs/agent-architectures.md)** · **[业务工作流](docs/workflows.md)** · **[交付要求与执行证据](docs/execution-quality.md)** · **[群聊协作](docs/collaboration.md)** |
| **多机与用量** | **[设备配对与共享](docs/peer-ui.md)** · **[协作机制](docs/peer/README.md)** · **[用量中心与预算](docs/budgets/README.md#usage-center)** · **[离线迁移](docs/migration/README.md)** |
| **运行时与移动端** | **[API Box 与模型协议](docs/models/README.md)** · **[工作底座与本机工具](docs/workbench.md)** · **[原生沙箱](docs/native/README.md)** · **[Android 移动工作台](mobile/README.md)** · **[直连协议](docs/mobile.md)** |
| **SDK 与底层设计** | **[Python SDK](docs/sdk.md)** · **[HTTP 与 RPC 接口](docs/api.md)** · **[系统架构](docs/architecture.md)** · **[代码模块](docs/modules.md)** · **[文档总目录](docs/README.md)** |

---

## 参与贡献、安全与许可证

- **开发与贡献：** 环境搭建、契约测试与开源仓库规范见 **[CONTRIBUTING.md](CONTRIBUTING.md)**。
- **安全边界与报告：** 信任边界说明与漏洞报告方式见 **[SECURITY.md](SECURITY.md)**。
- **开源许可：** **[MIT 许可证](LICENSE)**。
