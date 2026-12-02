# 插件与 Agent 创建

1. 插件全局可见，不包含 `project_id`；用 `plugins.list`/`get` 查看插件、组件归属及实际操作。用 `platform_guide` 只发现当前动作，不加载完整协议。
2. `plugins.install` 接受目录、ZIP、固定提交的 Git 来源或官方 source；绑定到插件的 Skill 必须保持全局可见。保留原幂等键，未知结果先读取原登记。安装成功不等于已连接或已授予 Agent。
3. 用 plugins.bind 绑定能力；Agent 工厂另需 creation.enabled、允许的 model_refs、plugins 和显式 recursive 授权。创建默认采用直接管理、单 Agent 单普通实例；只有用户明确要求创建 manager 时，才按[配置流程](configure.md#创建前先确定模型与角色)确认其模型、实例数量和唯一性。核对能力并细化职责。执行端先读 plugin_options 和已绑定的 agent-factory Skill，再依次 create_agent、核对定义、按需 create_instance、assign_work 并核验 Run；只要求配置时不创建实例或派工。等待用户选择用 wait_for_input，普通群聊留言不恢复等待；沿原根预算，不增加预算机制。
4. 官方插件创建器先读 plugin_options，再用 build_plugin 组合已获准 MCP 和全局 Skill，得到本机引用包而非可移植包；不修改源配置。执行工具没有 portable 参数。控制端可用 plugins.build 或在安装引用包后用 plugins.export 生成可移植模板；接收方补全连接和凭据。密钥、原路径、业务数据和过程材料不得加入包。
5. 编辑插件引用的 MCP 使用 plugins.configure_component，首次保存自动另建专用连接。独立登记通过原 mcp 操作管理。卸载保留第三方原件与历史。
6. 外部控制 MCP 配置在外部宿主，使用已认证的共享平台操作；不得作为 OEA 内部上游自注册。OAP 应用不因此取得管理或协作权限。

两个官方插件的源码 Skill 更新后，平台登记需通过 skills.refresh 采用新正文修订；更新源文件不自动替换已接受 Run 的 Skill 版本。先读取实际 Skill ID 和修订，保留启用状态、归属与现有绑定，不删除重建登记。
