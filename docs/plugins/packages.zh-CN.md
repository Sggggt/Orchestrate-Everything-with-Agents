# 第三方工具与 Skill 插件开发指南

[English](packages.md) · [插件总览](README.md) · [对话插件](agent-providers.zh-CN.md) · [可安装的 Text Count 示例](../../examples/plugin-text-count/)

想给 OEA 智能体增加业务工具，用 `mcp.json`。想传授操作方法，放入 `skills/`。两种能力可以分开使用，也可以在同一个插件里发布。要让用户直接打开某款产品的原生对话、查看历史或在群里 @ 它，请接入 [Agent Provider v2](agent-providers.zh-CN.md)。外部程序调用获准的 OEA 智能体可用 [OAP](../applications/README.md)。

[试用模板](#试用模板) · [清单](#清单) · [连接](#连接) · [Skill](#skill) · [安装与授权](#安装与授权) · [更新与分发](#更新与分发) · [操作索引](#操作索引) · [排查](#排查)

## 试用模板

[Text Count](../../examples/plugin-text-count/) 在本机统计文本的 Unicode 码点数和行数，无需模型或密钥。插件带有四个文件。

| 文件 | 作用 | 改成自己的插件时要修改什么 |
| --- | --- | --- |
| [plugin.json](../../examples/plugin-text-count/plugin.json) | 确定安装、更新和绑定的身份 | 使用自己的包名、版本和说明 |
| [mcp.json](../../examples/plugin-text-count/mcp.json) | 注册可启动的工具服务 | 替换连接名字、命令与参数 |
| [server.py](../../examples/plugin-text-count/server.py) | 通过 stdio 提供 `count_text(text)` | 替换函数、参数类型、工具说明和返回值 |
| [SKILL.md](../../examples/plugin-text-count/skills/text-count/SKILL.md) | 告诉智能体何时调用工具、如何解释结果 | 说明输入选择、计数口径、成功和失败的处理 |

1. 将示例目录复制到宿主状态目录以外的开发位置。用单独的 Python 3.12+ 环境运行 `python -m pip install "mcp>=1.30,<2"`。确认 OEA 启动的 `python` 能导入 `mcp.server.fastmcp`。若解释器不同，在安装后的插件设置里选用该环境的解释器。无需修改 OEA 的私有 Python。
2. 在电脑打开「构建 → 插件 → 已安装 → 添加插件」，选择含 `plugin.json` 的目录。预览中应有一个 MCP 和一个 Skill。安装后点插件名称查看组件。
3. 在本机发现工具，确认有 `count_text`。用下方脚本或已授权的工具测试功能传入两行文本 `AB` 和 `C`，中间一个 LF。期望得到 `characters=4`、`lines=2`。此步骤可独立于模型完成。
4. 要让智能体使用它，再在目标智能体的工具设置中选择此插件，保存后开启新任务。检查该任务实际使用的工具和结果。只装 Skill 时可直接检查正文加载，不需要运行 MCP。

## 清单

OEA 使用 Agent Plugins 1.0.0。文件以 UTF-8 保存。目录或 ZIP 的根必须直接包含 `plugin.json`。

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  "name": "example-text-count",
  "version": "1.0.0",
  "description": "Count text locally with a stdio MCP tool and a companion Skill."
}
```

| 字段 | 规则与用途 |
| --- | --- |
| `$schema`、`name` | 必填，使用上面的固定 Schema。包名长 1 至 64 个字符，首尾是小写英文字母或数字，中间还可用 `.` 和 `-`，不得含 `..` 或 `--`。内置名称保留。 |
| `version`、`description` | 字符串，分别是对外版本和功能摘要。省略版本时登记为 `0.0.0`。宿主并发更新使用自己的整数 `revision`。 |
| `author`、`homepage`、`repository`、`license`、`keywords` | 可选。作者对象只含字符串 `name`、`email`、`url` 中需要的项。主页、仓库和许可证为字符串，关键词为字符串数组。 |
| `extensions.org.oea` | OEA 扩展对象。以下字段按需组合。其他顶层字段不会变成可执行入口。 |

本机已有连接或全局 Skill 时，可在清单中加入下面的 `extensions`，替换示例 ID。单一组件不要再以同名文件重复声明。

```json
{
  "extensions": {
    "org.oea": {
      "mcp_refs": ["existing-server"],
      "skill_refs": ["existing-skill"],
      "operations": ["projects.list"]
    }
  }
}
```

- `mcp_refs` 和 `skill_refs` 引用当前宿主已有登记。项目私有 Skill 不能直接打包。通过插件首次编辑引用的 MCP 时，OEA 创建插件自己的副本，原登记和其他使用者保持不变。
- `operations` 只能列出当前 SDK 已登记的操作名。它用于声明依赖，无法注册新代码、提供管理权限或让普通智能体自动获得这些工具。自定义业务动作由 MCP 实现。控制 MCP 及其 `platform_guide`、`platform_call` 不能回接为业务服务。
- `configuration_required` 控制哪些连接初装时保持停用，见下节。`agent_provider` 为[原生对话声明](agent-providers.zh-CN.md)。`client_integration` 仅由随产品发行的受信清单用于写入客户端。普通包没有任意宿主代码或 Hook 入口。

## 连接

`mcp.json` 顶层只有固定的 `$schema` 和 `mcpServers`。每个键是稳定的连接名。已安装组件 ID 为 `mcp:<连接名>`，实际 `server_id` 从 `plugins.get` 的 `components` 获取。以下模板任选其一或组合。

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
  "mcpServers": {
    "text-count": {
      "type": "stdio",
      "command": "python",
      "args": ["-B", "${PLUGIN_ROOT}/server.py"],
      "cwd": "${PLUGIN_ROOT}",
      "env": {"DATA_DIR": "${PLUGIN_DATA}"}
    },
    "service": {
      "type": "streamable-http",
      "url": "https://example.invalid/mcp",
      "headers": {"Accept-Language": "zh-CN"}
    }
  }
}
```

- **stdio** 只接受 `type`、`command`、`args`、`cwd` 和 `env`。命令用程序名或包内 `./` 开头的可执行文件路径。每个参数单独写成字符串，不拼接 Shell 命令。环境键值都为字符串。宿主把 `${PLUGIN_ROOT}` 展开为当前包副本，把 `${PLUGIN_DATA}` 展开为该插件和连接的稳定数据目录。两者适用于参数、工作目录和环境值，保留变量不可覆盖。`cwd` 默认是包根，也可选上述两个根内的路径。把可变数据写入数据目录。
- **Streamable HTTP** 只接受 `type`、`url` 和可选的字符串映射 `headers`。远程地址必须使用 HTTPS。明文 HTTP 限 `localhost`、`127.0.0.1` 或 `::1`。不要在 URL 中包含用户名、密码、令牌或片段。`Authorization`、`Proxy-Authorization`、`Cookie`、`X-API-Key` 和 `API-Key` 等认证头通过安装后的凭据设置绑定。
- **首次配置** 时，如保留上面的占位地址，在 `extensions.org.oea` 设置 `"configuration_required": {"mcp:service": ["url", "headers", "credentials"]}`。键名决定停用哪个组件，列表说明接收方要补什么。填写真实连接、绑定本机凭据再启用和发现。只用本地计数器时直接删掉 `service`。

包格式的 `streamable-http` 在已安装的 [MCPServer](../../src/oea/mcp/upstream.py) 中写作 `streamable_http`。已安装定义用 `command` 数组、`environment`、`environment_refs`、`header_refs`。用 `allowed_tools` 限定工具，`expose_to_controller` 控制管理端试调，`session_scope` 默认按调用者分开，只有有意共享时才选 `shared`。`timeout_seconds` 默认 120 秒。更新定义时从原值精确修改，保留未改设置。详见 [MCP 使用指南](../mcp.md)。

## Skill

每项能力占一个直接子目录 `skills/<名称>/`，主文件为 `SKILL.md`。只有 Skill 的包只需保留 `plugin.json` 和该目录。可复制以下正文。

```markdown
---
name: text-count
description: 当用户要求统计指定文本的字符数或行数时使用。
---

读取已授权的 count_text 工具说明。保留用户选择的原文、空格和换行。
返回字符数与行数，说明字符按 Unicode 码点计，换行也计入字符。
如果连接不可用，说明失败原因，不编造数值。
```

主文件最多 64 KiB。YAML 头要求 `name`、`description` 为非空字符串，建议分别不超过 80 和 640 字符。`license`、`compatibility`、`allowed-tools` 可选且为字符串。工具权限由宿主核验。较长的分支步骤放在 `workflows/`，协议细节和模板放在 `references/`，主文件说明何时读取。路径必须位于这个 Skill 目录内。[Skill 读取与版本](../skills.md)

## 安装与授权

安装 Text Count 后，从已安装 OEA SDK 的环境运行下列脚本，连接已经启动的本机测试宿主。环境变量 `PROJECT_ID` 取当前测试项目 ID。脚本只试调本地计数器。首次安装也可改用 `plugins.install`，见后面的索引。

```python
import asyncio
import os
from oea import PlatformClient


async def check():
    async with PlatformClient.from_data_dir(consumer_id="text-count-check") as client:
        plugin = await client.call("plugins.get", {"plugin_id": "example-text-count"})
        print(plugin["manifest"]["extensions"]["org.oea"].get("issues", []))
        component = next(c for c in plugin["components"] if c["id"] == "mcp:text-count")
        server = component["server_id"]
        catalog = await client.call("mcp.discover", {"server_id": server})
        assert any(t["upstream_name"] == "count_text" for t in catalog["tools"])
        receipt = await client.call("mcp.call", {
            "server_id": server, "tool_name": "count_text", "project_id": os.environ["PROJECT_ID"],
            "arguments": {"text": "AB\nC"}, "idempotency_key": "text-count-check-1",
        })
        print(receipt["state"], receipt.get("result"), receipt.get("error"))


asyncio.run(check())
```

相同请求重试沿用同一 `consumer_id` 和幂等键。修改输入或需要重新实测时换新键。核对 `state`、`result.isError`、`result.structured_content` 或 `content`。未知结果先查询原 `mcp.call_result`，避免重复调用。

安装为全局登记。普通智能体通过 `plugins.bind` 或自身配置选择插件。该操作需要**智能体**修订。已接受的 Run 固定组件身份，新任务读取更新后的组件。停用或撤权会限制后续调用。单独授权的服务仍按自己的权限工作。管理角色不继承业务插件，OAP 应用调用也不继承普通实例的插件授权。

## 更新与分发

- **更新**。修改源文件后，保留包名和同一连接名，递增包版本，在插件设置中选择「更新插件」。OEA 会把用户修改与旧默认值比较，将修改保留到新默认值上。冲突时检查原设置。用同一操作显式载入保留的旧包即可尝试回退，组件数据和外部服务状态需单独核对。
- **分发原包**。从 Text Count 副本根运行 `python -B -m zipfile -c ../text-count.zip plugin.json mcp.json server.py skills`，用 `python -B -m zipfile -l ../text-count.zip` 核对清单。所有源码、授权文件和运行依赖说明随包提供。不要加入凭据、私有路径、日志和状态。ZIP 解压后最多 5,000 项、200 MiB。禁止符号链接、目录联接和越界路径。也可用不含凭据和查询串的 HTTPS Git 仓库地址，末尾加 `#` 和完整的 40 位小写十六进制提交号。
- **导出已安装组件**。`plugins.build` 默认创建仅适用于当前宿主的引用包。管理端可指定 `portable=true` 或使用 `plugins.export` 生成可移植模板，复制 Skill 内容、将 MCP 替换为待配置连接。它不会打包 Text Count 的 `server.py` 等任意服务文件。要分发完整实现，请使用上一步的原包。对话插件的[导出范围](agent-providers.zh-CN.md#修改清单)另有规定。
- **发布目录**。可在 `plugin-text-count/` 旁新建如下 JSON 文件。目录的 `id` 建议与实际包名一致，让安装状态对应正确。添加目录只缓存条目，刷新、安装和更新分别执行。移除来源保留已安装插件。

```json
{
  "name": "Local examples",
  "plugins": [
    {"id": "example-text-count", "name": "Text Count", "version": "1.0.0", "source": "plugin-text-count"}
  ]
}
```

目录文件上限 2 MiB、1,000 条。每项需要字符串 `name` 与 `source`，可加 `id`、`description` 和 `version`。本地文件放在宿主状态之外，包路径相对目录文件且不能越界。HTTPS 目录地址不可带认证、查询串或片段，条目只可使用固定提交的 HTTPS Git 地址或已有的 `official:<id>`。

## 操作索引

下表列出 [管理端注册的全部插件操作](../../src/oea/runtime/host.py)。调用方式为 `await client.call("plugins.<操作>", {...})`。可在控制 MCP 中用 `platform_guide` 查询对应操作的参数。`?` 表示可省略。

| 操作 | 参数 | 作用 |
| --- | --- | --- |
| `list`、`get` | `cursor?, limit?` 或 `plugin_id` | 分页查看登记或读取当前修订、启停、组件及问题 |
| `install` | `source, idempotency_key` | 从本地目录、ZIP 路径或固定 Git 提交安装受管副本 |
| `update` | `plugin_id, source, expected_revision, idempotency_key` | 在原包身份下加载新内容，需要插件修订 |
| `set_enabled`、`remove` | `plugin_id, expected_revision`，启停另传 `enabled` | 切换可用性或移除登记，保留源文件和独立组件 |
| `configure_component` | `plugin_id, component_id, definition, expected_revision` | 以插件修订保存完整 MCP 定义。`component_id` 取 `components[].id` |
| `bind` | `project_id, agent_id, plugin_id, enabled, expected_revision` | 用智能体修订授权或解除授权 |
| `build` | `name, server_ids, skill_ids, idempotency_key, portable?` | 从已有组件生成包，两个 ID 数组都需传入，可为空 |
| `export` | `plugin_id, idempotency_key` | 导出可移植模板，返回 `path` 及配置要求 |
| `catalog`、`sources` | `cursor?, limit?` 或无参数 | 列出可安装项或来源。`catalog` 和 `list` 每页 1 至 100 条，默认 25，沿用返回的 `cursor` |
| `add_source` | `source, name` | 读取并保存本地或 HTTPS 目录 |
| `refresh_source`、`remove_source` | `source_id` | 重新读取或移除指定来源 |

## 排查

| 现象 | 检查与处理 |
| --- | --- |
| `INVALID_PLUGIN`、`INVALID_PLUGIN_PATH`、`INVALID_PLUGIN_SOURCE` | 核对包根、Schema、文件路径、链接和 Git 提交号。`PLUGIN_CONFLICT` 时检查包名和提供方别名。 |
| 安装成功但组件缺失 | 查看 `manifest.extensions.org.oea.issues`。`INVALID_MCP_CONFIGURATION` 查整个文件，`INVALID_MCP_ENTRY` 查单项，`INVALID_SKILL` 查文件头与大小，`CONFIGURATION_REQUIRED` 查连接配置。 |
| `PLUGIN_SECRET`、`PLUGIN_CREDENTIAL_REQUIRED` | 删除包内凭据与认证头，在安装后的宿主绑定凭据。 |
| `PLUGIN_COMPONENT_UNSUPPORTED`、`PERMISSION_DENIED` | 核对传输类型、登记操作、全局 Skill、当前绑定和调用者权限。 |
| `REVISION_CONFLICT`、`PLUGIN_CONFIGURATION_CONFLICT` | 重新读取目标对象，检查差异后再应用所需字段。冲突时保留原包。 |
| `IDEMPOTENCY_CONFLICT` | 先找回原回执，确认是否在旧键下更换了参数。新操作使用独立键。 |
| `MCP_CATALOG_CHANGED`、工具不可用 | 检查解释器、依赖、连接启停和允许列表。工具声明变更后保存新服务修订再发现。 |

进一步核对可读[包解析与导出](../../src/oea/plugins/packages.py)、[组件注册](../../src/oea/plugins/service.py)、[目录解析](../../src/oea/plugins/catalog.py)和[契约测试](../../tests/test_api_box_plugins.py)。
