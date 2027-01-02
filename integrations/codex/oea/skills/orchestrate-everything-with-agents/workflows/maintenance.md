# 维护与离线升级

1. 先核对当前目标、原宿主的 data_dir 与运行状态；已有宿主使用 PlatformClient，不打开第二个 Host。
2. 分别核对 `/api/protocol`、`host.status`、CLI、安装元数据和原生组件。产品、原生组件和客户端集成版本为 5.2.4，控制协议 9.0、OAP 1.0、状态 Schema 21。Agent Factory 为 1.3.9，Plugin Creator 为 1.3.10，内置对话插件为 5.2.4，DeepSeek Harness 与 Hermes 可选对话插件为 2.3.0。Agent Provider 协议为 2。原生组件须由匹配版本的源码真实编译。
3. 5.2.4 使用 Schema 21。普通用户使用同版 Setup，桌面托盘可检查更新，安装前确认空闲及用户授权。卸载默认保留数据，不能根据升级要求推断删除授权。从 5.0.0 至 5.1.2 升级须离线转换到 Schema 21，保留现有共享设置。从 4.x 升级须离线转换，原项目一律私密。替换安装包前，核对在途工作与待确认结果，停止原宿主和客户端 MCP 进程。对控制协议 4 及以上的旧状态，用 `oea upgrade-state --data-dir STATE_DIRECTORY --in-place` 离线检查。Schema 低于 21 时，用新的 `--backup-dir BACKUP_DIRECTORY --apply` 原地升级，或改用独立的 `--target`。更早格式按迁移指南转换。保留待核对记录，不重放原任务。
4. 保留原实例、目录、历史正文、预算、回执、检查点与原配置归档。旧 manager 或不兼容工作流保持 needs_review，不能只改版本继续。历史外部群聊来源按结构化身份归并为注册号；原成员别名、已读和投递事实保留，已退出项仅保留历史。
5. 用目标版本的 `oea install-integration --client codex` 或 `oea install-integration --client antigravity` 更新对应客户端的 MCP 和 Skill。核对本地定制后按需用 `--replace` 备份替换，重新加载客户端并核对新连接。用 `skills.get` 核对官方 Skill 的正文摘要，仅在正文变化且获准更新时按原修订执行 `skills.refresh`，保留启用状态与用户绑定。
6. 外部账号优先沿用当前登录、再使用已有空闲号；只有无可复用号时注册。断线或退出登录不离群，members.leave 才停止新投递。核验同号跨会话、占用冲突和历史成员展示。

更新跨机对话所用的客户端或插件前，在运行电脑调用 `peers.provider_compatibility`。指定 `provider_id` 和计划安装的完整 `target_build`，替换插件时改用 `replace_adapter=true`。有受影响的对话时保留原版本，或查看已同步历史后另开对话。不要改写原绑定或重发未确认的请求。

Android 直连沿用协议 4。电脑宿主与手机应用使用对应的 5.2.4 版本，Android 构建号 50204。用户在电脑工作台选择「已连接设备 → 添加设备 → 添加手机」，按需选择自动、自建中继或仅直连。手机扫码或粘贴完整配对信息，核对两端的六位数字后连接。4.7.x 先手动安装[正式版 APK](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/latest/download/oea-mobile.apk)，4.8.0 起可在手机上检查和下载更新，由 Android 确认安装。手机端模型、推理强度、权限和窗口选项按对应客户端能力提供。控制 MCP 通过 `platform_guide` 和 `platform_call` 发现并调用当前授权内的设备操作。手机通过底栏「用量」查看运行电脑的消费，手机不单独计量。通过项目会话的「外部智能体」选择 Codex、Antigravity 或 Claude Code，需要电脑端已登录的对应 CLI 和绑定的项目目录。Claude Code 由宿主插件新建独立会话，不导入已有终端。手机入口由宿主已启用的 Agent Provider 对话插件提供，保留当前会话中的私聊与已入群对话。已登录的对话直接打开。新建和恢复私聊无需选号，加入当前群聊时才使用注册号。登出保留会话与成员资格，离群停止新投递。客户端 OEA 插件负责提供 MCP 工具与会话身份。宿主对话插件更新或重新启用后重新入群。手机切入后台保持已连接的会话。启动模式、权限选项及工具确认以当前插件能力为准，独立启动模式仅在用户明确选择后新建，不更改已有会话。

产品、控制协议、状态 Schema、OAP、手机直连协议、业务工作流格式 2、Agent 架构格式 1 和上游原生 SDK 各按自身契约管理。浏览器语言与主题偏好不改业务正文或 SDK/MCP 参数。细节按需读取公开迁移、安装与原生组件文档，不把本机路径写入公共 Skill。

Schema 15 固定旧配置与已接受 Run 的目录和环境授权。Schema 16 加入受管事件、活跃读取和草稿引用。Schema 17 保存本群已关联的原生会话与账号注销记录。Schema 18 保存设备授权与项目共享规则。Schema 19 支持独立私聊、用量记录与按设备授权用量共享。Schema 20 引入会话设置和工作空间授权期限。Schema 21 保存助手权限和跨机工作回执，旧版跨机助手绑定停止执行。升级后逐个核对项目可见性及已记住手机的授权范围。旧版缺少原生 ID 的对话需从原客户端重新入群。升级表结构与迁移私有目录分开执行，备份及旧状态保留保护。先检查，应用时使用新的备份目录。

普通实例与工作流的私有目录由宿主在首次运行时创建，不再设置 `workspace.work`。旧版外置目录在停机并完成 Schema 升级后用 `oea migrate-workspaces --data-dir STATE_DIRECTORY` 检查。应用迁移需显式授权，指定新的 `--backup-dir BACKUP_DIRECTORY --apply`。原件保留，缺失目录只能补建为空目录。

共享项目中接管已有投影对话，要求项目和原程序均允许当前设备使用，复用现有授权。先查 `provider.conversations` 返回的 `handoffs`，再按当前控制状态操作。原项目电脑在 **工作环境** 中调整可用插件、MCP 和 Skills。撤权立即限制调用，新增工具下次发送时生效。Git 审阅评语加入草稿后由用户发送。
