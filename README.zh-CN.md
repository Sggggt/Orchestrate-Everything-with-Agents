<p align="center">
  <img src="src/oea/web/static/mark.svg" width="96" height="96" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center">
  <strong>告别跨工具复制粘贴与失控烧钱 · 让一个更强大的 Agent 掌管全局 · 原生系统级沙箱 · 汇聚所有 AI 客户端的本机协作枢纽</strong>
</p>

<p align="center">
  <a href="README.md">English</a> · 简体中文 · <a href="docs/user-guide.zh-CN.md">中文用户指南</a> · <a href="docs/getting-started.md">安装与启动</a> · <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases">版本下载 (v4.12.0)</a> · <a href="docs/README.md">文档目录</a>
</p>

<p align="center">
  <sub>
    <strong>MIT 开源许可</strong> · <strong>100% 本地优先</strong>（<code>127.0.0.1</code> + SQLite）· <strong>Python 3.12+</strong> · <strong>Windows x64</strong>（ProcessContainer/PSEC）与 <strong>Linux x64</strong>（Bubblewrap）· <strong>Android 10+</strong> 加密直连（实验性）· <em>暂不支持 macOS 原生沙箱</em>
  </sub>
</p>

---

**Orchestrate Everything with Agents（`OEA`）** 是一款面向个人深度产出的轻量化、本地优先多智能体开发与协作平台——为工程师、科研人员与独立创作者打造，让你在自己的电脑上完全掌控模型连接、本地工具、代码文件与每一笔执行回执。

从单个足够强的 Agent 起步，仅在职责与上下文真正需要隔离时并行拉起多个独立实例；打开双层白盒 **LangGraph** 画布，按需定制单个 Agent 的推理回路或跨 Agent 业务流水线；把本机已登录的 **Codex**、**Antigravity** 等第三方 AI 客户端拉进同一个持久群聊协同核验；离开电脑时，还能通过端到端加密的 **Android 移动工作台（iroh QUIC）** 随时跟进流式进度与工具确认。

<p align="center">
  <img src="docs/assets/workbench-overview-zh.png" alt="OEA 会话总览——全新精简导航、多前沿模型专业 Agent、清晰任务状态与可溯源工作产物" width="100%">
</p>
<p align="center"><em>OEA 本机工作台（纯合成演示工作区）：精简的「主页 / 智能体 / 交付物 / 构建」导航、绑定不同前沿模型的专业 Agent、清晰任务记录、可溯源工作产物与顶栏一键手机直连——纯本机静态直出，零前端构建依赖。</em></p>

---

## 直击当下 AI Agent 工具的六大痛点

市面上的 AI 工具常常让人陷入两难：**封闭客户端孤岛**彼此割裂、**形式主义多智能体群聊**一发消息就全员唤醒空烧 Token、**云端流程图平台**把文件与密钥锁在远程服务器、**本地封装脚本**又往往直接以宿主权限裸奔且毫无回执可查。

OEA 用克制而硬核的本地工程体系逐一破局：

| 市面常见痛点 | OEA 的工程解法 |
| --- | --- |
| **1. 客户端孤岛，人肉充当“复制粘贴路由器”**<br>同时付费使用 Codex、Antigravity、Claude 与 GPT，却只能在四五个窗口间来回搬运代码差异、日志和评审意见。 | **跨产品本机协作群聊。** 直接邀请本机已登录的 **Codex** 与 **Antigravity** 以持久注册身份加入 OEA 群聊，与本地沙箱 Agent 同房协作；用 `@` 精确投递并围绕带溯源引用的产物交叉核验，不再让同一个 AI 自己验收自己。 |
| **2. “角色扮演剧场”式伪多智能体，一发消息就失控烧钱**<br>为了跑通一件事先强行搭一套虚拟组织架构，礼貌寒暄之间模型互相触发、预算悄然耗尽。 | **能力优先于形式 + 发送前影响预览。** 默认单兵强 Agent 起步，只有真正需要上下文隔离时才增加并行实例或可选 `manager`。发送前输入框明确预览本次将**请求处理**（唤醒本地实例并消耗预算）还是**仅通知**（静默送达、零模型调用），配以透明的缓存折算与成本预算账本。 |
| **3. 云端锁死数据，本地工具又裸奔无隔离**<br>云端编排器迫使你把代码与密钥上传远程；许多所谓本地工具要么直接用当前用户全权裸跑，要么在沙箱不可用时静默降级。 | **100% 本地优先 + 真正的操作系统级原生沙箱。** 单一轻量本机宿主（`127.0.0.1`）、只写加密 **API Box**、位于 Git 与云同步目录之外的 SQLite 状态库。所有文件、补丁与终端命令均运行在 **Windows ProcessContainer/PSEC** 或 **Linux Bubblewrap** 边界内——后端不可用时明确报错，绝不静默降级裸跑。 |
| **4. 黑盒提示词循环 + 超时断线只能盲猜重跑**<br>长任务中途超时或失败后只剩一堵聊天文字墙，既改不了 Agent 的思考逻辑，也分不清副作用到底有没有执行。 | **双层白盒 LangGraph 画布 + 诚实的工程回执。** 向内用 **Agent 架构画布**定制单体推理与自检回路，向外用 **工作流画布**编排并行流水线（统一 LangGraph 内核）。每条消息、任务、命令与产物均带幂等键与分离状态（`已保存 ≠ 已送达 ≠ 已读 ≠ 关联任务`），结果未知如实标为待核对，绝不盲目重放副作用。 |
| **5. 离开电脑就失联，远程控制又要暴露端口或上云**<br>电脑正在跑回归测试、文献提取或代码审计，出门后要么彻底失联，要么被迫开公网端口或把工作区托管给第三方云。 | **端到端加密 Android 移动工作台（iroh QUIC）。** 扫码加六位核对码加密直连，支持按项目精确授权与可选重启后免重扫；在 Android 10+ 实时查看流式回复、命令输出与工具确认，并直接操作电脑端已登录的 **Codex / Antigravity** CLI 会话。 |
| **6. 给自己的本地应用接 Agent，还要重写全套隔离与恢复**<br>想在自己的本地软件里嵌入可控 Agent，却不得不重复造一遍沙箱、权限校验、中断恢复与状态持久化轮子。 | **OAP 1.0 应用协议（`ApplicationClient`）+ Python SDK。** 通过 `/api/oap/v1` 直接复用 OEA 内核、原生沙箱、能力交集授权、未决副作用确认与断点流式恢复；应用会话与文件与个人工作台严格隔离。 |

---

## 你今天就能跑起来的典型场景

- **多客户端交叉代码与方案核验** —— 本地复现核验 Agent 在原生沙箱跑完回归测试并发布核验清单，在群聊中 `@Codex` 定位并修复性能瓶颈，再 `@Antigravity` 与本地架构评审 Agent 交叉核查边界条件——全程保留可溯源回执。
- **可控预算的多前沿模型协同** —— 在 **API Box** 一次配置 **OpenAI Chat Completions** 与 **Anthropic Messages** 密钥，为不同角色分别绑定最合适的模型，并清晰核算总上下文、缓存命中折算、供应商实报用量与根任务共享预算。
- **把高价值探索沉淀为可复用流水线** —— 当一次多批次基准评测、多文献参数提取或质量门控流程跑通后，在 **工作流画布** 或 Python `WorkflowBuilder` 中固化为带并行实例、条件分支与汇总节点的版本化工作流，随时一键复跑。
- **离桌移动监督与一键审批** —— 通勤或离桌期间在手机上实时跟踪流式推理摘要、命令日志、可横向滚动的 Markdown 表格，归档或恢复会话与 Agent，并随时响应 Codex 的 MCP/工具确认请求。

---

## 核心界面一览

> 以下截图均采集自仓库外独立临时宿主生成的纯合成演示工作区，不含任何本机路径、凭据或真实业务数据；名称、对话与评测数值仅用于展示界面能力，不代表真实测试结论或模型表现。

### 1. 跨产品协作群聊 —— 本地实例与 Codex / Antigravity 同房协同

把本地精细授权的沙箱 Agent 与你日常顺手的外部 AI 客户端放进同一个持久群聊。发送前，输入框顶部的**投递预览条**会直接明示本次消息将**请求处理**（可能启动本地任务或唤醒群聊账号当前登录的 Codex 或 Antigravity）还是**仅通知**（零模型调用）；`@` 选择器自动将离线外部成员置灰防误发，每条消息下方以精简单行回执呈现 `已保存 · 已送达 · 已读 · 关联任务`。

<p align="center">
  <img src="docs/assets/group-chat-zh.png" alt="OEA 协作群聊——本地沙箱实例、Codex 与 Antigravity 同房交叉核验，配有发送前影响预览条与请求处理/仅通知分段切换" width="100%">
</p>

### 2. 可编程 Agent 架构工作台 —— 白盒定制单个 Agent 的思考回路

走进单个 Agent 的内部控制流。从 **ReAct**、**Plan-and-Execute**、**Reflexion** 模板起步，或使用 13 种原生节点原语自由组合带类型的图状态、归约器、条件分支、循环、嵌套子图与独立**试运行面板**。候选草稿与正式生效版本严格分离，切换新版本绝不干扰在途运行。

<p align="center">
  <img src="docs/assets/agent-canvas-zh.png" alt="OEA Agent 架构画布——全屏可视化编辑 15 节点核验与发布自检回路，配有统一缩放/适应/相邻节点聚焦控件与简洁属性面板" width="100%">
</p>

### 3. 可视化业务工作流画布 —— 把成熟经验固化为可复用流水线

把值得反复执行的多步任务——如多批次并行评测、多文献实验条件提取、质量门控筛查与结论汇总——编排成版本化的 **LangGraph** 工作流。两套画布共用宽敞全屏视口、小地图导航与相邻节点聚焦控件，并与 Python `WorkflowBuilder` 保持完全语义一致。

<p align="center">
  <img src="docs/assets/workflow-canvas-zh.png" alt="OEA 业务工作流画布——宽敞全屏编辑器编排并行评测、条件门控、结论汇总与回归拦截流水线" width="100%">
</p>

---

## Android 移动工作台 · iroh 端到端加密直连（实验性）

在电脑上启动任务后，随时在 **Android 10+** 手机上通过单一端到端加密的 **iroh QUIC** 连接保持同步——无需开放公网端口，也无需把工作区上传云端。

- **下载与校验更新：** [下载最新正式版签名 APK（`oea-mobile.apk`）](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest/download/oea-mobile.apk) 并核对同版本 [`SHA256SUMS`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases)。从 4.8.0 起应用启动时自动检查 GitHub 正式版，在校验 SHA-256 与签名身份后交由 Android 完成安装。*（4.7.x 用户需先手动安装一次正式版并重新配对。）*
- **按项目授权与重启免重扫（两端均使用 OEA 4.12.0）：** 配对前可限定手机仅访问全部普通项目或指定项目，并按需开启重启后记住设备。应用私有会话与工作流内部执行保持严格隔离；电脑端随时可一键撤销配对。
- **实时流式活动与表格阅读：** 实时查看流式回复、可展开的命令输出与工具活动、公开思考摘要，横向滚动阅读宽 Markdown 表格，并可直接在手机归档或恢复会话与 Agent。
- **图片和听写** 电脑端和 Android 的群聊、Agent 对话及支持图片的第三方对话都可发送图片。Android 12 及以上设备可使用系统提供的本地识别服务听写草稿。
- **其他 Agent** 在电脑群聊或手机底部打开统一入口，选择 Codex、Antigravity、Claude Code 或已安装的可选产品。各产品使用电脑端已登录的 CLI。已登录的对话直接打开，新建或重新登录时选择群聊注册号。登出保留对话和群成员资格。
- **移动端对话** 在项目会话中打开已启用的对话插件。切换应用时保持连接，连续的工具调用可折叠，执行中可立即追加或排队。Codex 完全访问时可自动确认普通 MCP 工具调用。Antigravity 可单独新建 Turbo 对话，原有对话沿用原权限。详情见[手机端操作](mobile/README.md#conversation-controls)。
- **三种加密连接模式：** **自动**（优先点对点直连，不可达时自动经加密中继转发）、**自建中继**（填入最多 3 个自托管 HTTPS iroh 中继地址，跳过公共发现）或 **仅直连**（不经任何发现服务与中继）。

[安装与配对指南](docs/user-guide.zh-CN.md#android-手机直连) · [连接模式说明](mobile/README.md#connection-modes) · [第三方对话支持范围](mobile/README.md#provider-setup) · [4.12.0 发行说明](docs/releases/4.12.0.md)

---

## 快速开始 —— 五种使用方式

在电脑上启动一个 OEA 宿主，再按需连接浏览器、Android 手机、外部 AI 客户端、Python 程序或独立本地应用。

### 1. 浏览器工作台（本机可视化指挥中心）

支持 **Windows x64** 与 **Linux x64**，需 **Python 3.12+**。官方平台安装包（Wheel）已内置预编译原生沙箱组件，普通安装无需配置 Rust 工具链（Windows 环境需确保已安装微软官方 [Visual C++ v14 x64 运行库](docs/getting-started.md#windows-runtime)）。

从 [GitHub Releases](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases) 下载系统对应的 wheel 与同版本 `SHA256SUMS`，核对摘要后执行（Linux 用户请将 `win_amd64` 替换为 `linux_x86_64`）：

```sh
python -m pip install "./orchestrate_everything_with_agents-4.12.0-py3-none-win_amd64.whl[web,mcp,workbench]"
oea start --allow-commands
```

`oea start` 会自动启动（或复用）本机宿主（默认 `http://127.0.0.1:8890`）并直接打开已认证的浏览器工作台。*（如需分终端运行，也可在一个终端执行 `oea serve --allow-commands`，在另一个终端执行 `oea open`；普通未认证访问不会授予管理权限。）*

> **从旧版本升级到 4.12.0？** 请先停止宿主，更新平台 wheel 与已安装的客户端插件；使用 Android 工作台时同步更新 APK。控制协议 **8.0**、OAP **1.0** 保持不变。从 4.10.2 升级沿用 **Schema 17**，更早的状态需先离线升级。如旧版本包含外置私有工作目录，请在重启前先完成[离线工作区迁移](docs/migration/README.md#private-workspaces)；更早版本请按[离线状态升级](docs/migration/README.md#environment-permissions-in-460)处理。详见[安装与升级](docs/getting-started.md)。

### 2. Android 移动工作台（实验性）

1. 在电脑工作台顶栏点击 **手机直连 → 自动 → 开启直连**（按需选择全部或指定普通项目，以及是否跨重启记住设备）。
2. 在手机端点 **扫码配对** 扫描二维码（或私下复制完整配对信息后点 **粘贴配对信息**）。
3. 核对两端显示的六位核对码完全一致后，点击 **加密连接**。
4. 需要结束授权时，随时在电脑端点击 **关闭直连并撤销配对**。

### 3. 外部 AI 客户端

[下载可选插件包](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.12.0/OEA-client-plugins-4.12.0.zip) · 在「主页 → 其他 Agent」打开独立会话标签，在输入框下方选择客户端支持的权限和模型。

[4.12.0 发行说明](docs/releases/4.12.0.md) · [已发布的安装包](docs/getting-started.md#quick-install)

[从源码构建 DeepSeek Harness、Hermes Agent 和 Claude Code 插件](integrations/README.zh-CN.md)。一次构建生成三套客户端插件，以及 Harness 和 Hermes 的两个可选对话插件。Claude Code 的对话插件已随 OEA 宿主提供。

Codex 和 Antigravity 可在工作台 **构建 → 插件 → MCP → 安装客户端插件** 安装控制 MCP（`platform_guide` 和 `platform_call`）与完整 Skill，也可运行对应的命令。

```sh
oea install-integration --client codex
oea install-integration --client antigravity
```

重新加载客户端后，外部 Agent 即可按需查询并调用平台操作、核对执行回执、编排工作流，并以持久注册号加入 OEA 群聊。*（Android 直连独立配对，无需安装这些插件。）* 详见 [MCP 与客户端插件指南](docs/mcp.md)。

要让新产品支持群聊 @ 唤醒和手机对话，请参阅[第三方 Agent 插件开发指南](docs/plugins/agent-providers.zh-CN.md)。[通用模板](examples/provider-example-chat/)可直接安装，无需模型密钥。

### 4. Python SDK（在代码中嵌入与编排）

在 Python 中直接启动独立 `Agent`，或通过 `PlatformClient`、`WorkflowBuilder`、`ArchitectureClient` 驱动已运行的本机宿主：

```python
from oea import PlatformClient, WorkflowBuilder

graph = (
    WorkflowBuilder()
    .node("start", "start")
    .node("brief", "template", value={"text": "发布审计简报：{{inputs.topic}}"})
    .node("end", "end", outputs={"text": "{{nodes.brief.text}}"})
    .connect("start", "brief")
    .connect("brief", "end")
    .build()
)

async def run_pipeline(data_dir, project_id):
    async with PlatformClient.from_data_dir(data_dir) as client:
        wf = await client.call("workflows.create", {
            "project_id": project_id, "name": "发布审计流水线", "graph": graph.model_dump(mode="json"),
        })
        run = await client.call("workflows.run", {
            "workflow_id": wf["id"], "project_id": project_id,
            "inputs": {"topic": "INT8 KV-Cache 量化回归核验"}, "idempotency_key": "brief-001",
        })
        return await client.call("workflows.result", {
            "workflow_run_id": run["id"], "project_id": project_id, "timeout": 30,
        })
```

可直接运行的示例脚本见 [`examples/`](examples/workflow.py)，完整接口参考见 **[Python SDK 指南](docs/sdk.md)**。

### 5. 外部应用协议 OAP 1.0（`ApplicationClient`）

如果你正在开发自己的本地业务应用或专属界面，希望复用 OEA 中已经打磨好的沙箱 Agent 能力：在 **构建 → 应用接入** 中登记应用凭据并授权指定 Agent，即可通过 **OAP 1.0**（`/api/oap/v1`）与 `ApplicationClient` 发起会话、上传文件并流式读取事件。应用作用域拥有独立目录与上下文，绝不混入个人工作台。详见 **[应用接入与 OAP 指南](docs/applications/README.md)**。

---

## 核心工程能力一览

- **按项目隔离的个人智能体工作空间** —— 按项目统筹 Agent 定义、协作会话、持久留言板、项目私有或全局共享的 Skill 与不可变工作产物；Agent 设置内置角色模板与就地模型创建。
- **统一 API Box 模型保险箱** —— 一次配置只写加密密钥，同时原生支持 **OpenAI Chat Completions** 与 **Anthropic Messages** 双协议；主推理、上下文摘要与可选 `manager` 角色可分别绑定最合适的模型。
- **真正的操作系统级原生沙箱与受管私有工作区** —— 本地文件、结构化补丁、Python/Node 脚本与长命令会话运行在操作系统强制隔离的目录与网络策略之内；环境不支持时明确报错，诊断信息清晰区分本地文件系统路径与已分配上下文引用。
- **插件、业务 MCP 与按需工具发现** —— 全局导入插件与上游业务 MCP 服务，按 Agent 精细授权可用工具；重型工具参数默认按需发现加载，把宝贵的上下文窗口留给核心业务推理。
- **透明的上下文、缓存与成本账本** —— 清晰区分总输入窗口、缓存命中折算、供应商实报用量、在途预留与根任务共享预算，不把估算值与未决账目混为一谈。
- **MIT 开源承诺** —— 本地单宿主全部核心能力——跨产品群聊、原生 OS 沙箱、双层 LangGraph 画布、Python SDK、OAP 1.0 协议、自带密钥（BYOK）以及自建中继/仅直连移动传输——全部基于 **MIT 许可证**开源。

---

## 项目文档导航

| 主题 | 推荐阅读 |
| --- | --- |
| **新手入门** | **[中文用户指南](docs/user-guide.zh-CN.md)**（[English](docs/user-guide.md)） · **[安装与快速开始](docs/getting-started.md)** |
| **图编排与架构** | **[可编程 Agent 架构](docs/agent-architectures.md)** · **[业务工作流画布与节点](docs/workflows.md)** · **[交付要求与执行证据](docs/execution-quality.md)** |
| **模型、工具与沙箱** | **[API Box 与模型协议](docs/models/README.md)** · **[工作底座与本机工具](docs/workbench.md)** · **[原生沙箱执行](docs/native/README.md)** · **[插件体系](docs/plugins/README.md)** · **[Skill 与执行策略](docs/skills.md)** |
| **协作与移动直连** | **[多实例与跨产品群聊协作](docs/collaboration.md)** · **[Android 移动工作台](mobile/README.md)** · **[移动端直连协议](docs/mobile.md)** · **[MCP 与客户端插件](docs/mcp.md)** · **[外部应用接入（OAP 1.0）](docs/applications/README.md)** |
| **SDK 与底层设计** | **[Python SDK](docs/sdk.md)** · **[HTTP 与 RPC 接口](docs/api.md)** · **[系统架构设计](docs/architecture.md)** · **[代码模块与接口索引](docs/modules.md)** · **[离线状态升级](docs/migration/README.md)** |
| **全量索引与版本** | **[文档总目录](docs/README.md)** · **[版本发行说明](docs/releases/README.md)** · **[品牌与视觉规范](docs/brand.md)** |

---

## 参与贡献、安全与许可证

- **开发与贡献：** 环境搭建、契约测试与开源仓库卫生检查见 **[CONTRIBUTING.md](CONTRIBUTING.md)**（实际运行状态、密钥与工作目录必须存放在 Git 仓库与同步文件夹之外的本机磁盘）。
- **安全边界与报告：** 信任边界说明与敏感漏洞报告方式见 **[SECURITY.md](SECURITY.md)**。
- **开源许可：** 本项目采用 **[MIT 许可证](LICENSE)** 发布。
