# OEA Codex 插件

先安装 OEA，然后执行：

```sh
oea install-integration --client codex
```

命令会一次装好 MCP 和完整 Skill，登记插件源、放置客户端安装副本并写入 OEA 插件设置。无需单独脚本、手动复制文件或再点击安装。重新加载 Codex 后使用；连接时需要 OEA Host 已启动，安装本身不启动 Host 或模型。

已有不同插件或旧的 OEA MCP/独立 Skill 时会明确报冲突。确认替换可加 `--replace`，原文件会备份，其他客户端配置保留。自定义宿主使用 `--data-dir EXISTING_STATE_DIRECTORY`。详细行为见 [README](README.md)。

也可在工作台 MCP 页打开**安装客户端插件**，点击安装图标。它与 CLI 共用安装器，冲突确认后先备份再替换；客户端占用目录时先关闭，再完成安装和重新加载。

在电脑上登录 Codex。Windows 优先使用已安装的 Codex 桌面应用，也可使用独立 CLI。Linux 需要安装 CLI。给 OEA 项目绑定目录，再从工作台配对手机。手机连接 OEA 宿主，宿主通过 Codex App Server 访问原对话。控制 MCP 的 `platform_guide` 可查询 `peers` 下的[设备与共享操作](../../docs/peer/README.md)。
