# 配置 Agent

## 创建前先确定模型与角色

新建 Agent 的首次配置沟通中，必须明确询问用户：**“manager 使用哪个模型：跟随 Agent 默认模型，还是单独选择一个 API Box 模型？”** 先按需读取 `models.list/get`，可向用户列出可用名称，不索取密钥。用户在当前任务中已明确选择或明确关闭 manager 时沿用该决定，不重复询问。尚未回答时可以只读检查和准备草稿，不保存新定义、不创建实例、不派工；界面默认开启和通用模板不能代替用户选择。

- 跟随默认模型：`manager.model_ref=null`，后续新任务跟随 Agent 默认引用，不跟随普通实例的单独覆盖。
- 独立模型：保存用户选定的 API Box 稳定引用；不得因为连接缺失而静默换回主模型。
- 明确关闭：`manager=null`。修改已有 Agent 时保留原选择，只有当前目标要求改变或选择不明时才询问。

主模型使用 `model_ref`，摘要可另设 `summary_model_ref`；manager 的摘要引用也按实际需求决定。用 `models.save` 管理接入，`model.protocol` 选择 openai（缺省）或 anthropic，base_url 为 API 基础地址；秘密仅通过 `models.set_credential` 写入 Box。普通实例使用 `instances.set_model` 选择后续任务模型，manager 无实例覆盖。

## 完善职责并保存

1. 读取目标项目和已有 `agents.get`，固定归属及修订。已有定义只修改目标字段；新定义使用准确的稳定 ID，避免重复创建。字段不明时只读 `agents.schema` 或当前操作的 `platform_guide`。
2. 按[协作模式](collaboration.md#模式与角色)确定执行入口。manager 配置开启、会话选择 collaborative、manager 实例已经创建是三个独立事实；开启配置本身不启动模型。
3. 为 main 和 manager 分别写明职责。通用 manager 模板只是起点；按目标补全何时直接工作、何时拆分独立实例、如何选择伙伴和分配材料、如何等待与核验完整结果、遇到错误或未知结果如何沿原工作处理。只在确有需要时读取[角色指令模板](../references/system-prompts.md)的对应段落，不把相同业务指令原样当成协调职责。
4. 绑定实际 local/functions/mcp 工具、插件与 Skills；Python 函数先在宿主注册。manager 的 tools、skills、workspace、execution 省略时继承 main，显式值表示覆盖，按目标核对；角色名称不剥夺系统工具，也不增加管理权限。manager 的指令、Context 和伙伴单独配置，不能假设它们也继承 main。
5. 项目提供目录、Shell 和网络默认值，Agent 可覆盖或关闭继承。原件只读，写目录与命令宿主 grant 按当前授权处理。Skill 按需加载正文，required 只用于每次都必需的内容；业务工具参数默认 deferred。MCP 与插件为全局登记，独立 Skill 可按项目私有，插件绑定的 Skill 必须全局。
6. 核对下方通信范围、模型选择、材料、原根预算和验收条件。控制端新建可用 `agents.create` 并保留原幂等键；保存或修改用 `agents.save` 和 `expected_revision`。进程或模型内的 Agent 使用[Agent 工厂](plugins.md)获准工具，不创建管理客户端。普通 `Agent(...)` SDK 构造器会保存定义，执行既有定义用 `Agent.from_saved`。
7. 读回已保存定义，再用 `agents.check` 核对 main/manager 的模型、凭据、工具、目录预览与程序查找。缺少项按实际错误处理，不能通过反复保存来开放宿主权限。检查不调用模型；用户需要连接验证时才用 `agents.probe`，manager 需协作会话，按返回 Run 读取结果及用量，不以普通业务任务冒充探测。

修订冲突后读回最新定义再合并草稿，不覆盖未展示字段。缺少秘密时提示通过本地设置填写，不在聊天索取。配置已保存、连接成功、工作已接受与业务完成分别核验。

## 通信权限

已认证外部控制 MCP 使用宿主权限。平台内 Agent 的 `communication.departments` 填可联系伙伴的 Agent ID；需要双向通信或自动进入双方上下文时，两边分别配置。manager 使用自己的 `manager.communication.departments`，不继承 main 的伙伴名单。群聊与 inbox 仍分别核对归属和私聊读权；提及不授予读权。

全部平台角色默认可向可达实例派发工作，无单独委派开关，旧 `can_request` 不再生效。运行中的伙伴授权取接受快照与当前配置的交集。使用 manager 前检查其职责、模型选择、继承或覆盖的能力与实际伙伴；再按[群聊流程](collaboration.md)创建和寻址具体实例。OAP 应用来源不使用平台群聊、manager 或委派能力。

## 删除与保留

Agent/MCP/Skill 删除使用各自 remove 操作及当前 expected_revision，保留历史与源文件，关联配置不静默改写。Agent 未结束或待核对工作先核对原事实，不自动取消。项目永久删除仅在用户精确确认后使用 `projects.delete` 的原键继续，沿既有注销契约；原件、备份及其它项目保留，不伪造未知外部结果。
