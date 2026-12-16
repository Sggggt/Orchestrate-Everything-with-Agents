<p align="center">
  <img src="src/oea/web/static/mark.svg" width="96" height="96" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center"><strong>让一个更强大的 Agent 掌管全局 · 原生系统级沙箱 · 跨产品的本机多智能体协作枢纽</strong></p>

<p align="center">
  <a href="README.md">English</a> · 简体中文 · <a href="docs/user-guide.zh-CN.md">中文用户指南</a> · <a href="docs/getting-started.md">安装与启动</a> · <a href="docs/README.md">文档目录</a>
</p>

---

**Orchestrate Everything with Agents（`OEA`）** 是一款面向个人的轻量化、本地优先多智能体开发与协作平台——为真正需要深度产出的科研人员、开发者与创作者打造。在你的电脑上，把自己的 Agent、模型连接、本地工具、代码脚本与可复用工作流汇聚到同一个可掌控的工作空间。

你可以从一次单人对话起步，在真正需要隔离上下文时并行拉起多个独立实例，在可视化画布上白盒定制单个 Agent 的思考回路或跨步骤业务流水线，甚至邀请 **Codex**、**Antigravity** 等外部 AI 客户端以平等成员身份进入同一个持久群聊协同攻坚。

### Android 移动工作台（实验性）· 4.7.1 新增六位码公网直连

**电脑和手机均使用 4.7.1** 时，在 Android 10 及以上手机输入电脑显示的六位配对码，即可尝试跨网络直连。配对一次后，手机可以切换这台电脑上的全部普通项目与会话，查看流式回复、在群聊中 `@` 成员、回答提问或请求停止。

**[下载 OEA 4.7.1](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.7.1)**

**[Android 签名 APK](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/oea-mobile-4.7.1.apk)** · [Windows x64](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/orchestrate_everything_with_agents-4.7.1-py3-none-win_amd64.whl) · [Linux x64](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/orchestrate_everything_with_agents-4.7.1-py3-none-linux_x86_64.whl) · [SHA256SUMS](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/SHA256SUMS) · [配对指南](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/blob/v4.7.1/docs/user-guide.zh-CN.md#android-手机直连)

手机上的 **Codex** 和 **Antigravity** 标签通过电脑上已登录的官方 CLI 访问绑定项目目录中的可用对话。可新建或继续对话，按提示确认操作。独立桌面窗口仍由原客户端控制，Antigravity 只显示 CLI 支持的会话。

<p align="center">
  <img src="docs/assets/workbench-overview-zh.png" alt="OEA 会话总览——统一管理科研细分 Agent、独立实例、任务记录与可溯源研究产物" width="100%">
</p>
<p align="center"><em>OEA 合成科研场景演示：绑定不同前沿模型的专业 Agent、独立上下文实例、执行回执与带来源归属的研究产物——纯本地静态直出，零前端构建依赖。</em></p>

---

## 为什么选择 OEA？

市面上的多智能体工具往往走向两个极端：要么是把提示词包装成热闹的“角色扮演剧场”，文件还没动就先在礼貌寒暄里烧掉大量 Token；要么是封闭的云端流程图平台，把你的数据、密钥与执行环境锁在远程服务器里。OEA 选择了一条更克制、也更有战斗力的工程路线：

- **拒绝形式主义群聊，先把单兵 Agent 做到极致。** OEA 从不强迫你为了跑通一件事先搭一套虚拟组织架构。单个 OEA Agent 默认就拥有原生操作系统级隔离沙箱（Windows **ProcessContainer/PSEC**、Linux **Bubblewrap**）、可组合的文件/补丁/命令/媒体工具、有界上下文记忆以及自主排障能力。确定性工作直接交给普通函数或图节点；只有当职责或上下文确实需要独立时，才按需增加并行实例或可选的 `manager` 协调角色。
- **双层白盒图编排，拒绝不可控的黑盒提示词循环。** 既能向内打开 **Agent 架构画布**，像搭电路一样可视化改写*单个 Agent* 的推理、工具调用、反思自检与上下文恢复结构；也能向外打开 **业务工作流画布**，把多文献并行提取、质量门控与统计汇总固化为可复用的*多节点工作流*——双层画布统一由 **LangGraph** 驱动。
- **打破产品孤岛，做所有第三方 Agent 的本机协作底座。** OEA 不是又一个封闭花园。你在 **Codex**、**Antigravity** 等客户端中的对话可以直接以持久注册身份加入 OEA 群聊，与平台内部实例或其他外部 Agent 互相 `@` 定向投递与核对；离线期间依然保留持久定向收件箱，而你可以直接阅读群聊全局进展，无需作为 `@` 目标被反复打扰。
- **100% 本机掌控，用工程回执替代“盲猜重试”。** 单一轻量本机宿主（`127.0.0.1`）配合位于 Git 与云同步目录之外的 SQLite 状态库，将配置与持久状态保存在本机；模型调用和外部工具按已配置接口与授权范围访问网络。每一次模型调用、终端命令会话、工具动作与产物发布都绑定幂等键与持久回执——断线、超时或结果未知会如实标记待核对，绝不伪造成功或盲目重放副作用。

---

## 核心界面一览

截图来自独立的合成演示工作区。名称、消息和数值仅用于展示界面，不代表真实研究结果或模型能力验证。

### 1. 跨产品协作群聊 —— 内部实例与 Codex / Antigravity 同处一室

把本地精细配置的领域 Agent 与你日常顺手的外部 AI 客户端拉进同一个会话空间。输入 `@` 即可定向投递给指定实例或已入群的外部伙伴（如 `Codex`、`Antigravity`），支持默认请求处理或勾选“仅通知”，直接围绕带溯源引用的真实产物展开交叉核验。

<p align="center">
  <img src="docs/assets/group-chat-zh.png" alt="OEA 协作群聊——研究者、内部科研 Agent 与外部 Codex、Antigravity 在同一群聊协同核验" width="100%">
</p>

### 2. 可编程 Agent 架构工作台 —— 白盒定制单个 Agent 的思考方式

走进单个 Agent 的内部控制流。从 **ReAct**、**Plan-and-Execute**、**Reflexion** 模板起步，或使用 13 种原生节点原语自由组合带类型的图状态、归约器、条件分支、循环、嵌套子图与独立试运行。候选草稿保存与正式生效版本严格分离，切换新版本绝不干扰在途运行。

<p align="center">
  <img src="docs/assets/agent-canvas-zh.png" alt="OEA Agent 架构画布——全屏可视化编辑 15 节点科研假设推演与复现自检回路" width="100%">
</p>

### 3. 可视化业务工作流画布 —— 把高价值经验沉淀为可复用流水线

当一次探索跑通了值得反复执行的SOP——例如对数十篇论文并行提取实验条件、自动筛查对照组样本量、再交由计算 Agent 汇总拟合并生成简报——即可在 **工作流画布** 或 Python `WorkflowBuilder` 中将其连成版本化工作流，随时一键复跑。

<p align="center">
  <img src="docs/assets/workflow-canvas-zh.png" alt="OEA 业务工作流画布——编排多文献并行提取、条件门控与动力学荟萃统计流水线" width="100%">
</p>

---

## 你可以用 OEA 做什么

- **按项目隔离的个人智能体工作空间** —— 按项目统筹 Agent 定义、协作会话、持久留言板、项目私有或全局共享的 Skill，以及完整记录来源归属的不可变工作产物。
- **统一 API Box 模型保险箱** —— 一次配置只写加密密钥，同时原生支持 **OpenAI Chat Completions** 与 **Anthropic Messages** 双协议；主推理、上下文摘要与可选的 `manager` 角色可各自绑定最合适的模型。
- **真正的操作系统级原生沙箱** —— 本地读写搜索、结构化补丁、Python/Node 科学计算与长命令会话统一运行在受限目录与网络策略之内；环境不支持时明确报错，绝不静默降级裸跑。
- **插件、业务 MCP 与按需工具发现** —— 全局导入插件与上游业务 MCP 服务，按 Agent 精细授权可用工具；复杂工具参数默认按需发现加载，把宝贵的上下文窗口留给真正的业务推理。
- **透明的上下文、缓存与成本账本** —— 清晰区分总输入窗口、缓存命中折算、供应商实报用量、在途预留与根任务共享预算，不把估算值与未决账目混为一谈。

---

## 五种使用方式

在电脑上启动一个 OEA 宿主，再按需连接浏览器、手机、外部客户端、Python 程序或独立应用。

### 1. 浏览器工作台（本机可视化指挥中心）

支持 **Windows x64** 与 **Linux x64**，需 **Python 3.12+**。官方平台安装包（Wheel）已内置预编译原生沙箱组件，普通安装无需配置 Rust 编译链（Windows 环境需先确保安装微软官方 [Visual C++ v14 x64 运行库](docs/getting-started.md#windows-runtime)）。

从 [v4.7.1 发行页](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.7.1) 下载系统对应的 wheel 和 `SHA256SUMS`，核对文件摘要。[发行说明](docs/releases/4.7.1.md) · [安装和升级](docs/getting-started.md)

在下载目录执行以下命令。Linux 用户请将文件名末尾的 `win_amd64` 换为 `linux_x86_64`。

```sh
python -m pip install "./orchestrate_everything_with_agents-4.7.1-py3-none-win_amd64.whl[web,mcp,workbench]"
oea serve --allow-commands
```

在另一个终端打开已认证的浏览器工作台（默认地址 `http://127.0.0.1:8890`，普通未认证访问不会授予管理权限）：

```sh
oea open
```

> **升级到 4.7.1** 请先停止宿主，更新 wheel 和已安装的客户端插件。使用 Android 工作台时，请同步更新 APK 并重新配对。控制协议 **8.0**、OAP **1.0**、状态 Schema **16** 保持不变。已有 Schema 16 无需转换，更早的状态请按[离线升级](docs/migration/README.md#environment-permissions-in-460)处理。

### 2. Android 移动工作台（实验性）

在 4.7.1 电脑工作台顶栏选择 **手机直连 → 公网直连 → 开启直连**。手机输入六位配对码或扫码，点击 **加密连接**。消息经 WebRTC 在两端直接传输。网络限制直连时，可以更换网络，或改用 **IP 直连** 并填写可访问的地址和端口。每次只授权一台手机，应用私有会话与工作流内部执行保持隔离。要撤销授权，在电脑上点 **关闭直连并撤销配对**。[安装与配对](docs/user-guide.zh-CN.md#android-手机直连) · [第三方对话支持范围](mobile/README.md#provider-setup)

### 3. 外部 AI 客户端（Codex 与 Antigravity 插件）

只需在工作台 **插件 → MCP → 安装客户端插件** 中点击对应图标，或运行一行命令，即可将精简双工具控制 MCP（`platform_guide` + `platform_call`）与配套完整 Skill 一次性装入 **Codex** 或 **Antigravity**：

```sh
oea install-integration --client codex
oea install-integration --client antigravity
```

重新加载客户端后，MCP 提供操作查询与调用，Skill 指引外部 Agent 选择工作流、核对回执和参与群聊。Android 直连独立配对，无需安装这些插件。详见 [MCP 与客户端插件指南](docs/mcp.md)。

### 4. Python SDK（在代码中嵌入与编排）

在你的 Python 环境中直接创建独立 `Agent`，或通过 `PlatformClient`、`WorkflowBuilder`、`ArchitectureClient` 连接已有本机宿主完成自动化编排：

```python
from oea import PlatformClient, WorkflowBuilder

graph = (
    WorkflowBuilder()
    .node("start", "start")
    .node("brief", "template", value={"text": "研究专题简报：{{inputs.topic}}"})
    .node("end", "end", outputs={"text": "{{nodes.brief.text}}"})
    .connect("start", "brief")
    .connect("brief", "end")
    .build()
)

async def run_pipeline(data_dir, project_id):
    async with PlatformClient.from_data_dir(data_dir) as client:
        wf = await client.call("workflows.create", {
            "project_id": project_id, "name": "专题简报流水线", "graph": graph.model_dump(mode="json"),
        })
        run = await client.call("workflows.run", {
            "workflow_id": wf["id"], "project_id": project_id,
            "inputs": {"topic": "钙钛矿叠层电池 85 °C 湿热稳定性"}, "idempotency_key": "brief-001",
        })
        return await client.call("workflows.result", {
            "workflow_run_id": run["id"], "project_id": project_id, "timeout": 30,
        })
```

可直接运行的示例脚本见 [`examples/`](examples/workflow.py)，完整接口说明见 **[Python SDK 指南](docs/sdk.md)**。

### 5. 外部应用协议 OAP 1.0（`ApplicationClient`）

如果你正在开发自己的本地业务应用或专属前端，希望调用 OEA 中已经打磨好的 Agent 能力：在工作台 **应用接入** 页登记独立应用凭据并授权指定 Agent，即可通过 **OAP 1.0**（`/api/oap/v1`）与 `ApplicationClient` 发起会话、上传文件与流式读取事件。应用作用域拥有独立目录与上下文，业务记录不会混入你的个人工作台。详见 **[应用接入与 OAP 指南](docs/applications/README.md)**。

---

## 项目文档导航

README 聚焦产品全貌与快速入口；完整的配置细节、执行契约、协议边界与排障手册由下方专题文档承载：

| 主题 | 推荐阅读 |
| --- | --- |
| **新手入门** | **[中文用户指南](docs/user-guide.zh-CN.md)**（[English](docs/user-guide.md)） · **[安装与快速开始](docs/getting-started.md)** |
| **图编排与架构** | **[可编程 Agent 架构](docs/agent-architectures.md)** · **[业务工作流画布与节点](docs/workflows.md)** · **[交付要求与执行证据](docs/execution-quality.md)** |
| **模型、工具与沙箱** | **[API Box 与模型协议](docs/models/README.md)** · **[工作底座与本机工具](docs/workbench.md)** · **[原生沙箱执行](docs/native/README.md)** · **[插件体系](docs/plugins/README.md)** · **[Skill 与执行策略](docs/skills.md)** |
| **协作与外部接入** | **[多实例与跨产品群聊协作](docs/collaboration.md)** · **[MCP 与客户端插件](docs/mcp.md)** · **[外部应用接入（OAP 1.0）](docs/applications/README.md)** |
| **SDK 与底层设计** | **[Python SDK](docs/sdk.md)** · **[HTTP 与 RPC 接口](docs/api.md)** · **[系统架构设计](docs/architecture.md)** · **[代码模块与接口索引](docs/modules.md)** · **[离线状态升级](docs/migration/README.md)** |
| **全量索引与版本** | **[文档总目录](docs/README.md)** · **[版本发行说明](docs/releases/README.md)** · **[品牌与视觉规范](docs/brand.md)** |

---

## 参与贡献、安全与许可证

- **开发与贡献：** 环境搭建、契约测试与开源仓库卫生检查见 **[CONTRIBUTING.md](CONTRIBUTING.md)**（实际运行状态、密钥与工作目录必须存放在 Git 仓库与同步文件夹之外的本机磁盘）。
- **安全边界与报告：** 信任边界说明与敏感漏洞报告方式见 **[SECURITY.md](SECURITY.md)**。
- **开源许可：** 本项目采用 **[MIT 许可证](LICENSE)** 发布。
