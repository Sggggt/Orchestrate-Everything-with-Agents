# 业务工作流

1. 固定项目、输入、预算和交付条件，使用 workflows.schema/node_types 查看格式 2。保留 start、agent、map、condition、template、function、subgraph、wait、end；业务流程与 Agent 架构格式 1 分开。
2. agent/map 复用普通 Agent 的全部有效设置；配置 task、handoff 和输入映射，不能指定 manager。保存与运行统一走 workflows.create/update/run，使用 expected_revision 和稳定意图键；不传普通 session_id，执行域和实例由引擎创建。
3. 同一工作流可多次并行，分支与助手也可并行；不同运行与节点上下文独立，同节点返工延续历史。没有全局或 Agent 并发名额，同实例仍只有一个写入者。
4. Agent 完成即交接，正文与产物由原回执保存，并真实授权下游读取。长结果按来源引用读取，不靠群聊或额外模型总结搬运。业务检查否决可正常完成，由 condition 读取明确字段走返工边；严格 JSON 只按明确交付需求配置。
5. map 使用 Send 与有序结果；item_key（例如 {{item.id}}）标识跨轮同一业务项，item_label 只显示。稳定键重复在派工前报错；无键时每次激活的成员独立，恢复沿原回执，不按序号或内容哈希猜业务身份。
6. 条件使用 true/false，固定边使用 default；并行汇合 join=all，替代路径与循环入口 join=any。函数保持确定性，副作用进入 Agent 获准工具。
7. 已授权工厂可创建本节点助手；助手与工作流实例都不参与普通群聊，manager 看不到且创建门槛不计入它们。父子派工、等待与必要私信只在实际节点归属内进行；私信只通知，新增助手任务用 assign_work，收齐所需成果且辅助执行真实结束后交接。
8. 用 get_run/inspect/node_result/members/instances 读取真实状态和完整证据；总览通过 instances.directory 提供用户监督，不能据此给 manager 授权。继续排除 OAP 实例。输入请求用 inputs.list/get/reply 沿原边界处理，human 由真实客户端回复，agent 由指定外部控制 Agent 回复；取消与实际停止分别核对，未知动作保留 needs_review，不从 start 重建重放。

固定系统规则与按配置装载的权限用法不可外改；节点任务和交接要求是可编辑内容，上游正文始终是带来源版本的输入证据。整体运行、节点、激活、工具尝试和业务验收分别读取。

wait 节点提供 human/agent 两种模式；human 须真实客户端已启动或回复本次运行，展示前驱交接与内联回复面板；agent 默认联系原外部发起方，可指定 recipient_consumer_id，不进入普通群聊。

声明式 Agent 架构的 wait 节点也可选择 human/agent，agent 默认联系外部控制端（OAP 则返回所属应用）。工作流节点内的普通私信仍仅通知；wait_for_input 向空闲助手请求回答时，在既有工厂/委派授权及原预算内接受答复工作，未授权则返回错误，不创建越权任务。指定对象的反问同样可以继续原等待。固定说明保留工具选择和权限规则，重复的协作工具目录改为名称索引，参数仍通过 tool_guide 按需读取。
