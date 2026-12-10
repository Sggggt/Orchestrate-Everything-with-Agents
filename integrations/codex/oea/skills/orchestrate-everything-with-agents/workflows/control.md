# 运行与核验

1. 首次在线用 `host.status` 确认版本与宿主。`runs.list` 按项目分页读取全部历史；需要当前会话时传 session_id，待处理用 view=attention。保留返回游标和实际 ID。
2. 独立上下文用 instances.create；追加到既有实例使用 runs.submit，携带原意图幂等键。一个实例只有一个写入者，独立实例可并行。
3. `runs.get` 看状态，`runs.inspect` 看动作、预算和产物。完整结果用 runs.result；大输出通过 results.read，模型历史用 runs.attempts 和固定 attempt_id 的 runs.action。
4. 输入先用 inputs.list/get 查原请求，指定外部 Agent 用 inputs.reply 回答 agent 请求；human 由真实客户端回复。任务/失败恢复沿原 runs.resume。失败先看错误、检查点和动作。工具反复报错时看 `runs.inspect` 的 `activity.blocker`。证据含 `action_id` 时用 `runs.action` 读取原回执。派发前被拒绝的调用看 `rejections` 的字段诊断。根据阶段和具体原因调整方法，结果未知时沿原动作核对。修复配置后显式继续；默认刷新能力，模型只在显式 refresh_model 时刷新。
5. `runs.cancel` 表示请求取消；核对 cancellation、stopped_at 和原动作，区分已停止和 needs_review。晚到结果保留在原 action，不自动重派。
6. 连接中断时，用 `events.list` 按持久游标补读原 Run。看到 `model.reconnecting` 时继续观察原 Run，宿主会有限重连。重连结束后用 `runs.get` 核对终态，需要部分正文时按原 `attempt_id` 读取回执。
7. 独立核对产物内容、来源和实际业务效果。报告实际完成、真实调用量和未验证范围，不把配置成功或状态绿色当作业务正确。

用户明确要求标记待办时，使用 `runs.mark_handled`，传项目和选中任务原页的 updated_at；每批至多 100 项。核对 items/conflicts，重复请求不增加处理事件。handled 仅结束用户待办，不改执行结果、停止事实或账目；不要用它替代 runs.confirm_action、cancel 或 resume。

查看实例对话用 `instances.history` 分页。需要单条长消息时，用 `instances.message` 沿该条目的 next_offset 读取原正文。

只查状态用 runs.get，查完整动作与诊断时才用 runs.inspect。读取长引用先选择所需 JSON Pointer；配置更新一般选择 `/definition`，不要展开全部包络。results.read 默认 16,384 字符，上限由返回的 page_limit 指示（当前 65,536）；当前输出与上下文余量充足、确实要读长正文时可一次请求 32,768 或 65,536，余量不足时缩小 limit，按原 next_offset 继续。报告正文优先 runs.response，文件使用授权产物下载，不为拿全文遍历完整运行包络。页长由控制端按当前任务和余量选择，不额外调用模型规划分页。

排查旧判断时定位固定 attempt_id 的请求元数据、context 选择和 memory_ref，结合原历史及来源版本核对新材料的正文/引用、读取回执及消息注入位置。输入指纹不能替代请求正文；证据不足时不宣称已确认每段实际发送。材料已保存或消息已读不等于模型已拿到全文；已确认注入的新证据仍被忽视属于模型判断问题，丢失通知、错版本或压缩遗漏则沿平台链路修复。结论保持可复核，不把缺资料、尚未读取和当前无权访问混为一谈。

实例目录使用 instances.directory；需要当前会话时传 session_id，分页保持相同项目、会话和 Agent 筛选。省略 session_id 才是显式项目级监督，不将它作为当前会话实例列表。工作流实例仍在其引擎会话中，由工作流入口监督。

共享文件事实可通过 `workspace.changes` 按当前 Run 读取；受管操作走 `workspace.edit` 并沿用原幂等键。变更提示不等于业务失败；确认实际 writer/动作证据和当前读写权，再让执行 Agent 读现状、检查草稿并协调合并。Shell/外部修改标为未知，不按命令时间猜作者；不要为检查状态重放写入或无条件恢复旧文件。

冲突提案未形成可提交候选时，按返回的原提案读取入口找回，显式重建后再提交；不能把空改动当作已应用。关闭 shared_changes 只停止新的补充核验，不解决旧未决事实。上下文先引用卸载、核验真实大小，再按需摘要；输入上限、原预算和回执不因此改变。真实 fixed/保护视图超限或摘要失败时保留原原因与有效记忆，不用扩大上限掩盖失败。缓存核验读取供应商实报的完整输入及缓存读写，区分冷启动与暖前缀；缺字段保持 unknown，不按零处理。
