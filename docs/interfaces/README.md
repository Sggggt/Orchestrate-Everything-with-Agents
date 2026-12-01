# interfaces 模块接口

CLI、已有宿主客户端、控制 MCP 和类型化操作注册。

源码：[src/oea/interfaces/](../../src/oea/interfaces/)

## Python 接口

- `interfaces/cli.py`：`parser()`
- `interfaces/cli.py`：`async request(args)`
- `interfaces/cli.py`：`main(argv=None)`
- `interfaces/launch.py`：`serve(data_dir=None, *, host="127.0.0.1", port=None, allow_commands=False)`
- `interfaces/client.py`：`PlatformClient`
  - `from_data_dir(cls, data_dir=None, **options)`
  - `async call(self, operation, params=None, *, compact=False, consumer_id=None, agent_name=None)`
  - `async events(self, run_id, *, after=0)`
  - `async browser_url(self)`：签发一次性本机浏览器登录链接，不把长期控制凭据放入 URL。
  - `async upload_artifact(self, source, *, project_id, idempotency_key, session_id=None, name=None)`
  - `async aclose(self)`
- `interfaces/mcp.py`：`create_server(data_dir=None, *, client_factory=None)`
- `interfaces/mcp.py`：`run_server(data_dir=None)`
- `interfaces/integration.py`：内置原生插件资源及安装暂存，不提供拆分 Skill 的安装路径。
- `interfaces/clients.py`：`install_integration(client, data_dir=None, replace=False)`，安装完整客户端插件，保护原设置，提供冲突、备份、幂等及写失败回滚。
- `interfaces/registry.py`：`OperationRegistry`
  - `register(self, name, handler, *, read_only=False)`
  - `async call(self, name, params=None, *, correlation_id=None, causation_id=None, consumer_id=None, agent_name=None, user_initiated=False)`
  - `describe(self, name)`
  - `guide(self, area, action=None)`

## 依赖与边界

`oea serve`、`oea mcp`、`oea request` 默认使用 `~/.oea/data`；`oea paths` 只读显示实际布局。服务启动先核验保存的本机端点并复用已有宿主，离线重启沿用保存端口；连接超时或认证失败不触发另一个宿主。MCP 与管理客户端只读取连接材料，不因目录缺失创建数据库。

`oea open` 使用已有宿主和本机控制凭据打开授权工作台；`--print-url` 返回短时、单次使用的登录链接。普通首页访问不创建管理会话。

`oea install-integration --client codex|antigravity` 是唯一客户端插件安装入口：先安装 OEA，再由其 CLI 写入原生插件目录/缓存与专属设置。默认不覆盖不同原件，--replace 明确备份替换；不需要额外客户端 CLI。旧导出安装命令、插件批处理脚本和 Web 配置写入接口已删除。

依赖模块：artifacts、contracts、migration、models、storage、web、workspace。

跨模块调用使用明确的 Python 对象和注入的服务；HTTP、MCP 可调用操作以共享操作注册表为准。执行权限由实际服务边界校验。

`host.status.allow_commands` 报告当前宿主的命令授权；Agent 绑定不改变该值。Windows 便捷启动脚本默认启用此授权，`oea serve` 仍由显式 `--allow-commands` 控制；复用宿主不修改授权。命令拒绝保留 `PERMISSION_DENIED`，并用 `continuation=request_user_authorization` 和 `details.required_host_option` 提示控制端核对授权及安排空闲后的重启。
