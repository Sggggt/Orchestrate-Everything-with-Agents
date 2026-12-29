# 配置 Agent

## 创建前先确定模型与角色

默认群聊为直接管理模式，一个 Agent 创建一个普通实例，manager=null，不询问manager模型。仅用户明确要求创建或配置 manager 时，再确认其模型跟随 Agent 默认还是使用独立 API Box 引用；已有明确选择时沿用。只切换 manager 模式不要求配置或创建 manager，也不询问其模型。需要选择时按需读取 `models.list/get`，不索取密钥，也不替用户选择。用户仅要求多个普通实例时仍保持直接管理。

- 跟随默认模型：`manager.model_ref=null`，后续新任务跟随 Agent 默认引用，不跟随普通实例的单独覆盖。
- 独立模型：保存用户选定的 API Box 稳定引用；不得因为连接缺失而静默换回主模型。
- 明确关闭：`manager=null`。修改已有 Agent 时保留原选择，只有当前目标要求改变或选择不明时才询问。

主模型使用 `model_ref`，摘要模型默认跟随当前对话模型（含普通实例覆盖），可显式设置 `summary_model_ref`。前端提供摘要模型与摘要正文长度上限，`context.memory_tokens` 默认 4096 token，旧空值沿用默认，可显式改为正整数；不得把它误作包含推理的生成额度。manager 的摘要选择独立。用 `models.save` 管理接入，`model.protocol` 选择 openai（缺省）或 anthropic，base_url 为 API 基础地址；秘密仅通过 `models.set_credential` 写入 Box。普通实例使用 `instances.set_model` 选择后续任务模型，manager 无实例覆盖。

OpenAI 接入的输出上限可留空并沿用供应商默认值；Anthropic 接入必须填写正整数输出上限。已有明确上限保持原值，具体字段按当前操作的 Schema 读取。

## 完善职责并保存

1. 新项目默认私密。开启共享前核对设备范围、运行权限和模型额度影响。读取目标项目和已有 `agents.get`，固定归属及修订。已有定义只修改目标字段；新定义使用准确的稳定 ID，避免重复创建。字段不明时只读 `agents.schema` 或当前操作的 `platform_guide`。
2. 按[协作模式](collaboration.md#模式与角色)确定执行入口。manager 配置开启、会话选择 collaborative、manager 实例已经创建是三个独立事实；开启配置本身不启动模型。
3. 编辑 main 的业务职责；需要 manager 时只写其分工、进度、伙伴沟通、成果验收和汇总职责。OEA 注入共用通用规则，并按有效配置装载权限、能力和工具说明；这些系统说明不能直接编辑，instructions 只保存职责与具体指令，不复制平台能力教程。按需读取[角色指令模板](../references/system-prompts.md)。
4. 为普通 Agent 绑定实际 local/functions/mcp 工具、插件与 Skills；Python 函数先在宿主注册。manager 的图和管理工具由 OEA 固定，不接受 tools、skills、workspace、execution 覆盖，不绑定业务插件或工厂能力。其模型、摘要、Context、budget、职责及伙伴独立配置，业务执行交给普通实例。
5. 项目提供目录、Shell、环境和网络默认值，Agent 可覆盖或关闭继承。新建普通 platform 配置默认读取宿主用户文件、使用宿主开发环境并允许出站网络；写入默认自定义目录且业务写权须显式配置，实例首次运行时由宿主在数据目录内创建私有工作区。工作、输出和临时目录默认可写，不能设置 `workspace.work`。原有外置绑定按[维护流程](maintenance.md)停机迁移。界面只提供只读环境、联网与写入环境三项；write_scope=project 授权绑定项目，configured 采用自定义写清单，模式互斥。其余工作环境通过 config.toml 入口配置；configuration.render/parse 只转换和校验草稿，仍按原保存操作与修订应用，不自动加载外部文件。这些默认值不启用工具或宿主命令 grant。OAP 仍按显式授权隔离。旧配置离线升级保留原授权，不自动扩读。Skill 按需加载正文，required 只用于每次都必需的内容；业务工具参数默认 deferred。MCP 与插件为全局登记，独立 Skill 可按项目私有，插件绑定的 Skill 必须全局。
6. 核对下方通信范围、模型选择、材料、原根预算和验收条件。控制端新建可用 `agents.create` 并保留原幂等键；保存或修改用 `agents.save` 和 `expected_revision`。进程或模型内的 Agent 使用[Agent 工厂](plugins.md)获准工具，不创建管理客户端。普通 `Agent(...)` SDK 构造器会保存定义，执行既有定义用 `Agent.from_saved`。
7. 读回定义，用 `agents.check` 核对模型和实际能力；普通实例还需核对目录及程序。缺少项按实际错误处理，不能通过反复保存开放权限。用户需要连接验证时才用 `agents.probe`；探测有独立用途，不计入业务实例数量，也不能作为 manager 或普通业务收件人。

修订冲突后读回最新定义再合并草稿，不覆盖未展示字段。缺少秘密时提示通过本地设置填写，不在聊天索取。配置已保存、连接成功、工作已接受与业务完成分别核验。

## 通信权限

已认证外部控制 MCP 使用宿主权限。平台内 Agent 的 `communication.departments` 填可联系伙伴的 Agent ID；需要双向通信或自动进入双方上下文时，两边分别配置。manager 使用自己的 `manager.communication.departments`，不继承 main 的伙伴名单。群聊与 inbox 仍分别核对归属和私聊读权；提及不授予读权。

全部平台角色可在当前权限内向可达实例派发工作，无单独委派开关，旧 can_request 不再生效。伙伴授权取接受快照与当前配置的交集。首次创建 manager 必须处于 manager 模式，同会话同 Agent 已有至少两个普通业务实例，且尚无 manager；数量后来减少时可由已有 manager 补建。OAP 应用来源不使用平台群聊、manager 或委派能力。

## 删除与保留

会话和 Agent 用 `sessions.set_archived`、`agents.set_archived` 归档或恢复。确认永久删除时只对已归档对象调用 `sessions.delete` 或 `agents.remove`，Agent 使用当前 expected_revision。实例通过 `instances.remove` 直接删除。永久删除清理对应托管工作区。项目删除经完整名称确认后用 `projects.delete` 和稳定键，保留原件、外部目录及备份。MCP 和 Skill 继续使用各自的 remove 操作。

## 共享业务文件

为需要共享文件协作的新普通 Agent 明确选择 `edit_file`；旧工具列表不自动增加权限。共享内容的实质读取及后续修改依据用受管 read/open，批量搜索仍可用 Shell，不能把脚本读集冒充已观察版本。先明确文件分工；遇到基线冲突读取当前版本和保留草稿，通过已有获准通信协调合并，不覆盖他人成果，不让 Agent 手工管理文件占用或哈希。受管动作可证明归属，脚本变化来源未知；无权查看的作者与来源未知分别呈现。接口参数按当前工具 Schema 发现。

Linux 的网络 allow 仍受后端入站与宿主 loopback 限制，宿主读取不提供宿主进程或设备视图。宿主环境继承开发配置，不整包传递模型、MCP 或控制凭据。运行环境能否实际使用须结合程序与原生能力检查。
