# collaboration 模块接口

持久留言、板块读权、定向投递与明确工作协作。源码：[src/oea/collaboration/](../../src/oea/collaboration/)。

- `boards.py`：项目/会话板块、私有 inbox、显式 reader 授权及范围检查。
- `messages.py`：自由正文、原发送者、幂等保存、可选引用/提及问题、投递事实和阅读游标。
- `coordination.py`：可达成员与板块发现、获准实例创建/派发、相关结果读取、等待和沿归属取消。
- `dependencies.py`：在原 LangGraph 中断上等待真实子工作，不构造另一套推进循环。

`MessageSpec` 必需项只有 `board_id`、`content`、`idempotency_key`。有效外壳先保留正文；错误的可选成员或业务引用进入 issues，不伪造送达，也不扩大读者。无定向收件人的留言及 `notify_only=True` 不启动空闲实例。`notify_only` 默认 `False`：定向消息请求收件方处理，空闲时在保存消息的同一事务中通过既有工作接受服务创建 Run；忙碌或持久等待时沿原 inbox 在模型边界合并，不另开 Run，也不隐式恢复等待。

`mentions` 接收精确实例 ID，`agent_mentions` 接收 Agent 定义 ID。宿主在会话内选唯一可达实例，存在多个时选唯一可达的 manager。同一条消息已有该 Agent 的有效精确目标时优先使用精确目标。目标有歧义时，`issues` 返回 `RECIPIENT_AMBIGUOUS`，调用方可改为指定实例。项目板块的 Agent 发送方沿用自己的会话，控制端可用实例 ID 明确收件人。

已认证的控制 MCP 通过宿主权限收发消息。伙伴配置用于平台内 Agent 之间的协作，发送方的有效授权约束投递，收件方的有效授权约束通知自动进入模型输入。私有板块继续核验读权。

角色复用相同能力类型。新建配置默认启用 manager，填入可修改的通用提示词；`manager=None` 仍可禁用。`manager.model_ref=None` 跟随 Agent 默认模型，非空时选择独立模型；新任务固定解析结果，已有任务及恢复保留原快照。全部平台角色默认拥有派发能力，伙伴范围、项目/会话、板块读权与根归属继续校验；旧 `can_request` 字段仅为读取保存配置而保留，不再作为授权开关。收件、阅读和业务完成是不同事实。来源资料与消息不授予工具执行权。

公开操作为 `boards.create/get/list/set_reader`、`messages.send/get/list/mark_read/unread` 及注册的 coordination 能力。精确参数按单个操作发现，不在本文复制完整 Schema。定向工作的 `deliveries[].run_id` 指向实际接受的 Run；不能接受工作时保存通知和 `WORK_NOT_ACCEPTED` 问题及实际错误码，回滚该收件人的部分接受结果。原键重放只读原回执。

控制端群聊将当前会话的群聊和私聊统一按消息位置分页展示，不提供板块筛选；每条消息标明范围、实际收件人和未送达的提及。发送默认使用会话群聊板块，回复沿用原消息的板块，不因汇总展示扩大私聊读权。

`messages.list` 选择 `board_id` 或 `session_id` 其中一个范围，会话汇总页返回原板块信息及收件人名称。`messages.mark_read/unread` 使用 `board_id=None` 与 `session_id` 处理整个会话，保留按板块保存的阅读位置；批量已读不推进其它会话或其它阅读者，也不改变 Agent 的投递已读事实。执行 Agent 的 `read_messages` 仍按原板块及显式私聊读权读取。
