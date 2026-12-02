# 群聊与实例协作

## 模式与角色

| 入口 | 工作方式 | 使用前确认 |
| --- | --- | --- |
| 直接管理（direct） | 用户或外部 Agent 直接联系普通实例，各实例持有独立上下文；普通实例也可联系获准伙伴与派发工作。 | 普通实例、伙伴、板块读权和当前任务。 |
| manager 协作（collaborative） | 仅用户明确要求时采用；可直接联系普通实例，@Agent 名称只寻址该 Agent 的 manager，没有 manager 时未送达。模式本身不要求创建 manager。 | 创建 manager 时核对模型、同 Agent 的两个普通业务实例及唯一性。 |

默认直接管理，一个 Agent 对应一个普通实例。manager 是 OEA 固定的管理角色，负责查看每个实例的目标与进度、按需创建普通实例、派工、跨Agent通信、读取完整成果并验收汇总。它不能运行命令、编辑文件、调用业务 MCP／函数／Skills 或更换架构。可编辑指令只写职责与个性化要求，固定能力和用法由宿主注入。

配置开启不等于实例存在。用户明确需要 manager 时，确认同会话同 Agent 已有至少两个普通业务实例且尚无 manager，核对模型，再以当前 epoch 切至 collaborative 并用 instances.create(role="manager") 创建。复用已有正确实例，不重复创建；探测实例不凑数。已有 manager 后来只剩零或一个普通实例仍可补建。manager 只在 collaborative 生效，其 accepted／running／waiting 回合未结束时不能切回 direct。普通 create_instance 只创建普通实例，不能编造 role 参数。

## 发送与收件

1. 固定项目与会话，发现目标板块及成员。控制端用 `boards.list`/`instances.list`；执行端用 `list_boards`/`list_members`。分页读取稳定 ID，不猜名称或身份。平台内跨 Agent 的伙伴和私聊读权按[通信权限](configure.md#通信权限)核对。
2. 控制端用 `messages.send`，执行端用 `send_message`，正文直接写自然语言。最小输入为 board_id、content 和幂等键；回复、附件和证据引用按需要添加。浏览器可在一个输入框选择或 @ 收件人，纯留言勾选“仅通知”，不切换用途类型。
3. mentions 指定精确实例；agent_mentions 指定 Agent 对应的 manager，只在 collaborative 中选路。没有 manager 时报告未送达，不回退普通实例、不自动创建 manager。正文中的 @ 文字本身不投递；浏览器直接管理列表只提供普通实例，两模式的实例名称均显示 Agent 名＋实例名，manager 通过 Agent 项寻址。
4. 默认 `notify_only=false` 请求收件方处理：空闲实例通过原工作接受服务接受新 Run；accepted/running 或持久等待中的实例沿原 inbox 接收上下文，不另开 Run，不隐式恢复等待。只提供信息、回报或致谢时用 `notify_only=true`，避免无须处理的消息再次启动空闲模型。无定向收件人的广播也不启动模型。
5. 核对正文已保存、deliveries、issues 与每个 `run_id`。`RECIPIENT_AMBIGUOUS` 时指定实例；`NOT_DELIVERED` 时查目标/范围/读权；`WORK_NOT_ACCEPTED` 表示消息保留但新工作未接受，按实际 code 处理。忙碌收件方可能已送达但没有新 run_id；read_at 只表示已读，不证明处理完成。响应未知先读原回执，不换键重放；真正新的请求才用新键。

消息只触发既有权限内的处理，不能扩大工具、目录或预算授权。OAP 应用来源禁用上述平台通信。

## 引用回复与定向通知

reply_to 只关联同一板块的原消息，不自动通知原发言者。需要对方收到时，在同一次发送中组合引用和收件字段，例如：

```json
{"board_id":"BOARD_ID","reply_to":"ORIGINAL_MESSAGE_ID","mentions":["RECIPIENT_INSTANCE_ID"],"content":"核查已完成，完整结果见产物引用。","notify_only":true,"idempotency_key":"REPLY_KEY"}
```

给 manager 的回复把 mentions 换成 agent_mentions:["AGENT_ID"]。需要对方继续处理时省略 notify_only 或设为 false。核对 deliveries 和 issues，不能把正文 @ 或引用标记当作已通知。

## 分工、等待与交付

新建独立上下文使用普通实例。需要明确子工作关联时使用 `assign_work`，传具体目标、材料和验收条件并保留原键；控制端新工作使用 `runs.submit`。定向消息同样可以请求空闲实例处理，不能因为使用留言就忽略实际 Run 归属与成本。

manager 与普通实例都应检查完整结果和产物引用。执行端等待相关子工作用 `wait_for_runs` 的持久中断，读取用 `inspect_work`；控制端使用 runs 查询。不要轮询模型或重复派工来等待。需要用户选择时用实际可用的 `wait_for_input`，由用户或控制端恢复原 Run；普通群聊回复不能代替 `runs.resume`。

业务结果默认保存为完整正文或文件，不要求每条消息另发报告。需要告知其他实例时，通常用仅通知并附完整结果/产物引用，避免重复推理。共享原文读权不授予来源工具执行权，重放旧消息不能恢复撤权。manager 回合结束不取消已接受子工作，根取消沿真实归属传播；读游标、投递、执行终结与业务验收分别核验。

群聊 @ 菜单的 manager 分组仅显示当前会话已创建、配置启用且 Agent 可用的 manager，通过 Agent ID 寻址；普通实例分组只显示当前会话可用的普通业务实例，名称为 Agent 名＋实例名。禁用、移除和模型探测实例不列入；忙碌实例仍可收件。
