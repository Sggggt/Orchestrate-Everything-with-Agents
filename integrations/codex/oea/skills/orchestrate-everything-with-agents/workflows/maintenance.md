# 安装与宿主连接

1. 安装匹配平台的预编译 wheel 与需要的 web/mcp/workbench extras；普通安装不需要编译器，核对 oea --version。虚拟环境、状态和构建输出放在源码外。
2. 新状态用 `oea serve --allow-commands` 开放已绑定的命令和进程能力；不需要命令时省略该参数。Windows 的 Start-Workspace 启动脚本默认携带它，PowerShell 可用 `-AllowCommands:$false` 关闭。用 `oea open` 或启动器取得一次性浏览器登录链接；直接打开回环地址不会取得管理权限。
3. 已有宿主用 PlatformClient.from_data_dir；MCP 用 `oea mcp`。它只连接已有宿主，不创建第二个 Host。
4. 首先核对 /api/protocol 或 host.status，并分别核对 CLI、安装元数据和原生组件版本。当前源码 4.3.0 使用控制协议 6.0、Schema 11；两个官方插件为 1.2.1。可编辑源码版本不能替代完整安装核验，版本不符停止混用，不增加兼容开关。
5. 升级先核对在途工作、未决结果和状态 Schema。宿主停止后备份状态与秘密材料。Schema 相同时使用原数据目录。需要转换时，在新目录离线转换并校验，再按用户授权切换。
6. 原数据和工作目录不擅自移动、清空或覆盖。新版产生工作后，回滚也先核对新增事实，不能用旧库抹去新结果。

`host.status.allow_commands=false` 或 `agents.check` 的 `*:host_grant` 表示宿主授权未开放；Agent 配置保存成功不改变它。命令拒绝中的 `continuation=request_user_authorization` 提醒 Codex 核对已有授权；缺少授权时向用户说明命令用途、所需目录和重启影响并申请。已有明确授权无需重复询问。复用宿主不更新启动授权，先核对活动工作和未决动作，再在已授权范围内安排重启；不停止仍有工作的宿主，不另开同状态目录的 Host。

本机路径、实例 ID、业务连接和迁移清单留在本地配置与私有过程目录，不写入公共 Skill。

协议 2 或 OAP 之前的已识别状态用 `oea upgrade-state --data-dir SOURCE` 检查，停止宿主后用 `--target NEW_TARGET --apply` 转换到新目录。OAP 升级保留原工作目录绑定、事实和图检查点，托管产物绑定到新状态副本，目标控制凭据轮换；重新打开浏览器登录链接。协议 2 的旧总输入上限保留原口径，旧图与未知效果保留供核对；不重放旧执行，不原地升级。遗留 schema 29 使用 `oea migrate --source SOURCE`。

4.3.0 使用控制协议 6.0、Schema 11。协议四或五状态必须先停止宿主，以 oea upgrade-state --in-place 检查，再指定新的 --backup-dir --apply 原子迁移；更早格式使用独立目标。保留实例身份、历史、旧配置归档、原回执、预算和检查点，旧 manager 业务回合保持待复核，不硬套新图或重放。刷新外部插件及两个官方 Skill 的登记修订，分别核验源码、安装与运行版本。

客户端安装统一在 OEA 本体安装完成后执行 `oea install-integration --client codex`，一次安装 MCP 与完整 Skill，重新加载客户端后使用。无需单独脚本或手工复制。已有 OEA 插件/旧登记冲突时先读错误，用户确定替换可用 --replace 备份转换；保留其他服务和用户设置。安装、客户端加载、MCP 连接成功与业务执行分别核验。

工作台 MCP 页的“安装客户端插件”可直接点击图标安装，与上述 CLI 共用服务。不同原件仍须明确确认备份替换；目录被客户端占用时先关闭客户端再重试。

Schema 11 增加工作流执行域与稳定成员身份。先 dry-run，使用独立目标或明确备份的原地升级；保留普通 Run 与原预算、回执、目录。旧工作流未证明作用域与图状态相容时保留原执行版本并保持 needs_review，不只改版本号续跑。客户端协议 6、产品/原生 4.3.0、业务工作流格式 2、Agent 架构格式 1、OAP 1.0 分别核验。
