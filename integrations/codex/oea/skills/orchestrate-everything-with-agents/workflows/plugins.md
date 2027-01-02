# 插件与 Agent 创建

1. 插件全局可见。用 `plugins.list` 和 `plugins.get` 查看插件、组件归属及实际操作，这两项查询无需 `project_id`。用 `platform_guide` 只发现当前动作。
2. `plugins.install` 接受目录、ZIP、固定提交的 Git 来源或官方 source；绑定到插件的 Skill 必须保持全局可见。保留原幂等键，未知结果先读取原登记。安装成功不等于已连接或已授予 Agent。
3. 用 `plugins.bind` 绑定插件，指定当前项目 `project_id` 和目标 Agent 的修订 `expected_revision`。使用 Agent 工厂时启用 `creation.enabled`，按需指定 `creation.model_refs` 和 `creation.plugins`。仅在明确授权子 Agent 继续创建 Agent 时启用 `creation.recursive`，默认关闭。
   - 默认直接管理，每个 Agent 对应一个普通实例。只有用户明确要求 manager 时才按[配置流程](configure.md#创建前先确定模型与角色)核对模型、实例数量和唯一性。
   - 执行端先读 `plugin_options` 和已绑定的 Agent Factory Skill，再用 `create_agent` 创建并核对定义。仅要求配置时到此为止。按需用 `create_instance` 创建实例，派工时用 `assign_work` 并核验 Run。等待回复按[协作流程](collaboration.md#两类回复等待)使用 `wait_for_input`，沿用原根预算。
4. 官方插件创建器先读 plugin_options，再用 build_plugin 组合已获准 MCP 和全局 Skill，得到本机引用包而非可移植包；不修改源配置。执行工具没有 portable 参数。控制端可用 plugins.build 或在安装引用包后用 plugins.export 生成可移植模板；接收方补全连接和凭据。密钥、原路径、业务数据和过程材料不得加入包。
5. 编辑插件引用的 MCP 使用 plugins.configure_component，首次保存自动另建专用连接。独立登记通过原 mcp 操作管理。卸载保留第三方原件与历史。
6. 外部控制 MCP 配置在外部宿主，使用已认证的共享平台操作；不得作为 OEA 内部上游自注册。OAP 应用不因此取得管理或协作权限。

协作设备发起的工作及其派生工作不能调用 plugin_options、create_agent 或 build_plugin。已有助手的私聊和群聊 @ 独立授权，助手创建、模型和工作目录由项目电脑管理。自定义 Provider 仅限本机。远程工作（实验性）要求受信版本、登录和工作环境均通过核验，项目操作只在工作电脑执行，断线不能改到程序运行电脑执行。

Agent Factory 和 Plugin Creator 升版后，宿主启动时更新对应的官方 Skill。保留原启用状态、移除状态及绑定。用 skills.get 核对实际修订，按需用 skills.refresh 刷新已授权的源变更。已接受 Run 保留原快照。

## 第三方对话插件

Agent Provider v2 由插件根目录的 plugin.json 声明 extensions.org.oea.agent_provider，provider.py 实现原生会话操作。协议、权限和事件转换放在包内 adapter/ 模块，使用相对导入。可选的 launch_modes 只用于显式新建独立会话。每个新登录都需要专属进程时用 isolated=true。声明 images 的插件要同时处理私聊发送和群聊唤醒的图片，历史只返回 image_ids，不能保存 Base64。桌面客户端安装配置只从随包的 client_integration 声明读取。

宿主内置的 Codex、Antigravity 和 Claude Code 对话插件随 OEA 更新。DeepSeek Harness 和 Hermes Agent 的可选对话插件在发行包的 `packages/` 中。本版可选插件为 2.3.0。项目与程序分属两台电脑时，远程工作为实验性功能。核对 `peers.catalog` 返回的 `workspace_protocol`、`available`、`targets` 和 `disabled`。原生客户端沿用自己的模型和认证，OEA 不代管密钥、不代理模型请求、不自动切换计费方式。文件、命令和工作工具由项目电脑执行。跨机模式下仅 Codex、Harness 和 Hermes 可使用原生子代理。通过 `peers.list` 的 `supported_providers` 核对已启用且支持共享的工具，按需用 `peers.provider_sharing` 核对可见范围。升级原生客户端或替换对话插件前，在程序电脑调用 `peers.provider_compatibility`，传 `provider_id` 和目标 `target_build` 或 `replace_adapter=true`。若有受影响的对话，先核对能否保留原版本。用 `plugins.install` 安装第三方包，更新已有登记时用 `plugins.update`，传入当前 `expected_revision` 和稳定的幂等键。用 `plugins.set_enabled` 启停，`plugins.remove` 移除。`plugins.build` 只组合已有 MCP 和 Skill。客户端 OEA 集成另行安装。更新后重新加载控制 MCP，在目标会话重新登录并核对成员资格、原生会话绑定和实际唤醒结果。

新安装或更新的会话插件必须声明 protocol 2、native_id 和 logo（logo.png）。按声明的 thread_id、conversation_id 或 session_id 字段返回原生标识。未收到原生 ID 时不推断窗口或会话。电脑端主页标签关闭只收起对话，登出需单独操作。
