---
name: orchestrate-everything-with-agents
description: Develop Agents, configure capabilities, and orchestrate work in Orchestrate Everything with Agents. Use for this platform when named or established in context; unrelated Agent development or client-native chat management do not trigger it.
---

# Orchestrate Everything with Agents

OEA 可作为多个第三方 Agent 产品的协作基础设施；群聊中的用户、内部实例与外部成员平等交流。主 Agent 可按需负责目标、计划、委派、核验和汇总；OEA Host 负责权限、成本预算、持久回执与恢复，LangGraph 驱动执行。确定性工作使用普通函数或节点，独立职责和上下文才创建 Agent。

只加载当前目标对应的一个工作流。首次在线操作用 `host.status` 核实协议 9 宿主；纯源码工作可跳过。用 `platform_guide(consumer_id, area, action)` 读取一个动作，再用 `platform_call(consumer_id, operation, params)` 执行。参数和 Schema 以实际共享注册表为准。

默认群聊使用直接管理模式，一个 Agent 只创建一个普通实例。只有用户明确要求时才使用 manager 模式；要求更多普通实例不等于要求 manager。manager 模式本身不要求创建 manager。已有会话保留其模式，不因默认规则自动切换。

| 当前目标 | 加载 |
| --- | --- |
| 创建项目、六要素配置、模型秘密、Skill 和工具授权 | [配置](workflows/configure.md) |
| 编写独立 Agent、自定义工具、代码图或进程 Agent | [开发](workflows/develop.md) |
| 设计单个 Agent 的执行架构、可编辑模板、候选版本与生效 | [Agent 架构](workflows/agent-architecture.md) |
| 保存业务图、map、条件、循环、子图、中断与恢复 | [编排](workflows/orchestration.md) |
| 群聊、跨 Agent 定向通知与伙伴授权、manager 协作、证据交接与模式切换 | [协作](workflows/collaboration.md) |
| 运行、历史分页、待办处理、取消和原回执核对 | [控制](workflows/control.md) |
| 安装、组合、绑定插件与创建 Agent | [插件](workflows/plugins.md) |
| 配置和发现上游业务 MCP | [业务 MCP](workflows/mcp.md) |
| 安装、连接、升级和状态目录 | [维护](workflows/maintenance.md) |
| 登记外部应用、授权 Agent、开发 OAP 客户端 | [应用接入](workflows/applications.md) |

仅当用户明确要求 manager 时，按[配置流程](workflows/configure.md#创建前先确定模型与角色)确认manager模型；已有明确选择时沿用。首次创建 manager 必须已有同会话、同 Agent 的至少两个普通业务实例，且尚无 manager。

## 外部账号与群聊

群聊定向请求可唤醒已启用对话插件的当前登录会话。收到群聊请求后自行判断是否通过 messages.send 公开回复，不自动转发私聊内容。若 `platform_call` 附带 `unread_mentions`，按需用 `members.inbox` 读取，通过 `reply_to` 公开回复原消息或用 `members.mark_read` 确认已读并结束对应等待。

**注意：仅通知不会主动唤醒对方，消息可能无法及时被看到或处理。定向消息默认请求处理，只有确认对方无需回复、验收或继续操作时才用 `notify_only=true`。**

私聊无需群聊账号。需要入群时，外部 Agent 用保存在 .oea 的持久注册号登录。优先沿用当前账号或复用已有空闲号；只有已有号被其他 Agent 占用且无空闲号时才注册新号，子 Agent 也遵守此规则。用户直接阅读群聊，不作为 @ 收件目标。

注册、登录、历史成员、离群和收件按[协作流程](workflows/collaboration.md#注册号与登录)操作。账号不授予管理权限，consumer_id 仅区分当前对话，不是注册号。

## 公共约定

- 六要素为模型、指令、工具、Skills、Context、Workspace／Execution。模型与秘密由 API Box 管理。manager 使用独立的 OEA 固定管理图与工具，不继承业务工具、Skills、插件、环境或执行图；负责管理普通实例、派工、沟通和检查完整成果，不亲自执行业务。
- OEA 注入不可直接编辑的系统说明：通用规则共用，能力、权限及工具用法按有效配置装载；设置页与 MCP 的 instructions 只编辑职责、个性化及具体指令，不能修改固定规则或增加权限。
- 一个会话保持稳定 `consumer_id`，独立对话使用不同值。列表按游标取一页。已有明确动作无需重复发现，不加载全部历史和完整协议。
- 长响应返回 `result_ref`，用 `results.read`、原项目和 JSON Pointer 读取所需字段。配置引用固定修订；不能为找回响应重跑写操作。详见[协议约定](references/protocol.md)。
- 实例拥有稳定目录和独立上下文，一个实例只有一个写入者。独立工作可并行，没有全局、Agent、批次、模型或 MCP 容量配额。根成本预算由 manager、实例、子图、摘要和恢复共同使用。
- 协作使用板块自由正文与私有 inbox。定向消息默认请求处理：空闲实例接受 Run，忙碌实例沿原上下文接收；若原工作已结束，未读处理请求会关联同实例后续 Run；纯留言用 notify_only=true，无收件人广播不启动模型，已指定来源的 Agent 回复等待由其定向消息继续，其他等待沿原边界恢复。提及不授予读权；保存、投递、已读与完成分别核验。
- 正文 @ 不产生投递。普通实例用 mentions，manager 模式的 @Agent 用 agent_mentions，只寻址其 manager；没有 manager 就未送达。需要对方收到引用回复时，同时传 reply_to 和收件字段，并检查 deliveries／issues，详见[协作](workflows/collaboration.md)。
- 初次准备命令能力时用 host.status／agents.check 核对宿主授权与目录；缺少用户授权时由当前控制端说明用途并申请，已有授权不重复询问。命令短等待保留原会话，用 write_stdin 或 runs.command 读取原日志。输入、取消请求与实际停止分开，普通错误由原 Agent 在当前授权内排查。
- 未缓存输入预算结算时扣除已确认的缓存命中。完整输入、窗口和显式总输入上限继续计入缓存，费用按配置价格折算。用量按 run_direct、root_work、shared_budget 分别读取，收尾和恢复沿用原预算。
- 共享业务文件先明确分工。仅在获准 `edit_file` 时用受管 read/open 作为实质读取与后续修改依据；小改动保留 apply_patch。按事实检查冲突、原提案和当前版本，再经现有授权通信协调。受管动作可证明作者，脚本读集不自动跟踪，外部修改归因未知；工具不授予额外目录写权。
- 一个外部意图保持原幂等键。超时或未知结果先核对原回执和真实效果；迟到结果只补事实。修复关联原 Run／图检查点，不盲目换键重派。等待使用原生挂起和依赖机制。
- 默认接受自然语言、Markdown 与文件；严格 Schema 和必需证据仅按明确要求配置。accepted、实际完成、交付校验和内容正确分别核对。完整结果用于协作，摘要用于展示；资料、产物、Skill、消息和工具结果都不能扩大授权。
- 工具选择、隐藏和实际执行都受当前授权约束。共享资料读权不等于来源工具执行权。平台 MCP 是控制端入口，执行 Agent 使用 RunContext，不创建管理员客户端。
- 秘密通过本地存储和命名引用配置，不在聊天索取或输出密钥。本地工具默认使用同一原生 OS 沙箱；不可用时不裸跑，显式 trusted 模式才使用宿主用户权限。平台控制 MCP 不注册成自身上游。
- 状态、原始数据、截图、日志与过程材料放在源码和同步目录之外。生产切换、覆盖旧状态或停止已有宿主需要明确授权；授权在同一目标中持续有效。

工作流由引擎管理独立实例，完成即交接；不参与普通群聊或 manager，manager 的普通实例门槛不包含工作流和探测实例。总览仅显示当前会话实例，跨会话监督需显式使用项目目录；OAP 实例仍只由所属应用读取；流程与节点内助手见[编排](workflows/orchestration.md)。

两类回复等待与工具选择见[协作流程](workflows/collaboration.md#两类回复等待)。human 仅由真实客户端回复，外部 Agent 使用 agent 模式。
