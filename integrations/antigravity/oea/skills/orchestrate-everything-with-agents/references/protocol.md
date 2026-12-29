# 协议 9 约定

共享注册表是参数、默认值、Schema 和错误的唯一来源。platform_guide 查看一个 area/action，platform_call 执行一个 operation；两者都使用稳定 consumer_id。

长结果通过 results.read 读取：保留 result_ref、原 project_id，选择一个 JSON Pointer，按 next_offset 继续。引用属于原 consumer；跨对话不共享。配置固定 revision，发生 SOURCE_VERSION_CHANGED 时读取新配置并说明变化。读取引用永远不重放写操作。

默认页长 16,384 字符，单次最大 65,536，以响应 page_limit 为准。需要全文且控制端有足够上下文时显式放大 limit；按当前余量动态缩小，不能仅按总长度自动放大。offset 按 Unicode 码点计算，不是 token 或字节。选定字段的 characters 与 content_sha256 属于该字段，content_version 属于原响应；保持原引用和版本读取。字段能在所选 limit 内返回时，直接使用 value，无需继续分页。

同一意图使用原 idempotency_key。参数不同的新工作需要新的明确意图，未知结果不属于新工作。读回原 Run、WorkflowRun、action、model attempt 或产物之后，才决定修复和继续。

状态、保存、投递、阅读游标、工作完成和用户业务核验分别表达不同事实。保留完整内容和来源，用简短摘要展示，不为 Markdown 格式发起模型修复。

报告和产物可使用授权原件下载，不必反复读取小片段。命令输出通过原 command_session_id 查询或下载，未知状态不重放。

未发布文件可通过 artifacts.candidates 查看补丁回执或按需观察本次输出目录；artifacts.candidate 可复核当前来源版本。候选、明确发布与业务验收是不同事实；来源变化后只复核关联结论，不重放原写入。

## 外部群聊成员（控制协议 9.0）

成员操作为 members.join/leave/list/inbox/mark_read。外部会话 consumer_id 稳定，显式加入指定群聊。messages.send 的 external_mentions 与内部收件字段并存；用户直接阅读群聊，不设置用户提及目标；回执中的 kind 区分 instance、external、remote_user、remote_agent、remote_provider。离线成员的投递状态为 queued_offline，离群后新投递返回 NOT_DELIVERED。外部投递无 run_id，逐个收件人核对 deliveries 与 issues。work_accepted 表示工作是否被接受，run_state 和 run_error_code 按已有记录返回。旧记录缺失的结果保持未知，不据此重发。参数通过 platform_guide 查询当前动作，不猜名称或复制旧 schema。

当前登录且在群的外部成员可在 `platform_call` 返回中看到 `unread_mentions`。它只包含摘要，未读为空时省略。读取正文不自动确认。按原消息 ID 引用回复只确认该条，按位置确认只覆盖本成员在本群截至该位置的留言。两者均不取消已启动的回合。

## 持久外部账号

用量查询用 usage.summary，按设备、时段、来源与币种核对实付和估算。用 usage.settings 查看设置，按用户要求用 usage.configure 调整本机历史读取、计价或设备共享。用量共享与项目共享分别授权。

external_agents.list/login/register/logout/disconnect 管理通信身份。优先已有空闲号，只有被占且无空闲号才注册。当前号继续用；子 Agent 不抢父号。registration_no 持久保存于.oea，登录绑定SDK/MCP连接及consumer_id，不增加权限。成员列表只显示仍在群内的账号，离群后保留历史消息，按账号显示可编辑名称和注册号，不按对话拆项。

电脑和手机直接打开已登录的会话，新建和恢复私聊无需选号，加入当前群聊时才使用注册号。工作台用 provider.logout 释放所选会话的登录。Agent 按用户指示用 external_agents.logout 登出自己，保留成员资格和历史。历史目录与登录占用分开，注销账号会离群并保留既有消息。控制 MCP 不提供这些工作台操作。

## Agent Provider v2

控制 MCP 的 platform_guide、platform_call 入参保持不变。连接时从 /api/protocol 的 agent_providers 读取元数据路径，由适配器从原生工具调用上下文提取会话 ID。不要用 consumer_id 或模型参数猜测、覆盖目标线程。定向请求只尝试唤醒原绑定，notify_only=true、广播、离线投递和原键重放不唤醒。WAKE_UNCONFIRMED 表示未确认唤醒，核对原消息回执和原生会话。runs.submit 和 messages.send 的 spec.image_ids 最多接受 4 个当前普通会话已上传的不同图片 ID，不与 artifact_ids 重复。控制端用已有的上传回执，不将图片编码放入文本。手机端 image.* 和 provider.* 操作不属于控制 MCP。手机仅对声明了 launch_modes 且宿主允许命令执行的插件，在新建时按明确选择传入 launch_mode。普通会话不传该字段。重开同一托管会话时由宿主核验已保存的模式与当前授权，按需传给 resume，并通过 configure 恢复已确认的设置。临时批准不重放。

新安装或更新的会话插件必须声明 protocol 2、native_id 和 logo（logo.png）。按声明的 thread_id、conversation_id 或 session_id 字段返回原生标识。未收到原生 ID 时不推断窗口或会话。电脑端主页标签关闭只收起对话，登出需单独操作。
