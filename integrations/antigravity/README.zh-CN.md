# OEA Antigravity 插件

先安装 OEA，然后执行：

```sh
oea install-integration --client antigravity
```

命令直接把 MCP 和完整 Skill 一起装到客户端标准插件目录，不需要另装 agy CLI、执行脚本或手动复制。重新加载 Antigravity 后使用；连接时需要 OEA Host 已启动，安装本身不启动 Host 或模型。

遇到不同插件或旧的 OEA MCP/独立 Skill 时会明确报冲突。确定替换可加 `--replace`，原件会备份；其他客户端配置保留。自定义宿主使用 `--data-dir EXISTING_STATE_DIRECTORY`。完整说明见 [README](README.md)。

也可在工作台 MCP 页打开**安装客户端插件**，点击安装图标。它与 CLI 共用安装器，冲突确认后先备份再替换；客户端占用目录时先关闭，再完成安装和重新加载。
