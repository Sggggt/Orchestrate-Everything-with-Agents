# 第三方 Agent 对话插件开发指南

适用于 OEA 5.2.4 的 **Agent Provider v2**。按下面的任务选择起点，桌面和 Android 共用一套适配器。只想给 OEA 智能体增加工具或指令，请读[工具与 Skill 插件开发指南](packages.zh-CN.md)。

| 要完成的任务 | 模板和说明 |
| --- | --- |
| 第一次接入，先验证身份、私聊和群聊 | [Example Chat](../../examples/provider-example-chat/) · [打包和安装](#打包和安装) · [修改清单](#修改清单) |
| 用真实客户端替换回显，接入已有对话 | [会话方法](#实现会话方法) · [原生 ID](#从哪里取得会话-id) · [定向唤醒](#一条消息如何到达插件) |
| 增加控件、图片、审批、停止或子对话 | [Text Review](../../examples/provider-text-review/) · [试用六项可选能力](#试用六项可选能力) · [启动模式](#声明独立启动模式) |
| 显示生成进度和成本 | [历史和实时事件](#历史和实时事件) · [用量事件](#可选用量事件) |
| 排查失败、升级远程程序 | [错误处理](#按错误码处理) · [升级与恢复](#升级与恢复) · [受信工作环境](#项目工作环境) |

完整实现与安装步骤见 [DeepSeek Harness、Hermes Agent 和 Claude Code 插件源码](../../integrations/README.zh-CN.md)。

[English](agent-providers.md) · [Python 接口](../../src/oea/plugins/providers/api.py) · [Codex 实现](../../integrations/codex/provider/provider.py) · [Antigravity 实现](../../integrations/antigravity/provider/provider.py)

## 1. 先跑通模板

模板名为 **Example Chat**。它只在当前插件进程中保存消息，不调用模型、不需要 API 密钥。进程关闭后，示例对话随之清空。用它可以先验证 OEA 把消息交给了哪个会话，再接入真实客户端。

1. 在电脑上启动 OEA 宿主，给一个普通项目绑定可用的本地目录。在电脑就能完成下面的检查。需要手机时，再使用配套 Android 客户端[连接并授权该项目](../user-guide.zh-CN.md#android-手机直连)。
2. 打开电脑工作台的 **构建 → 插件 → 已安装 → 添加插件**。选择 [`provider-example-chat` 文件夹](../../examples/provider-example-chat/)或打包后的 ZIP，核对预览并安装。确认插件已启用。
3. 打开该项目的一个未归档会话，在「外部智能体」中选择 **Example Chat** 并新建对话。测试群聊前点 **加入群聊**，新增或选择可用账号，记下注册号。
4. 依次完成下表中的操作。群聊里要从 `@` 菜单选中对应注册号，单独输入文字 `@Example Chat` 不会定向投递。

| 操作 | 在哪里检查 | 应看到的结果 |
| --- | --- | --- |
| 在 Example Chat 私聊里发送一条消息 | 原私聊 | 输入正文和 `[demo] private` |
| 在同一群聊 @ 该注册号，选择“请求处理” | 原私聊 | 群消息正文和 `[demo] group mention` |
| 再 @ 一次，选择“仅通知” | 群聊回执和原私聊 | 群里记录投递，私聊没有新增回显 |
| 打开私聊菜单，选择“退出当前群聊” | 外部智能体入口 | 旧绑定释放，托管对话回到私聊，历史条目保留 |

已登录的对话直接打开。新建和恢复私聊无需选号，加入当前群聊时才使用注册号。登出保留历史条目和群聊成员。插件可实现 `resume(thread_id)` 恢复由它创建的对话，默认调用 `resolve(thread_id)`。示例不会把回显发回群聊。

选用注册号与登出由宿主处理。对话执行中登出时，插件通过 `resolve` 如实报告回合状态，结束时发送 `provider` 事件，以便宿主回收独立进程。已有 v1 登记可继续运行。新安装和更新时需要升级到 v2。

## 2. 可直接复制的通用模板

将以下两个 UTF-8 文件与产品图标 `logo.png` 放在同一目录。示例可直接使用[回显插件](../../examples/provider-example-chat/)中的图标和授权文件。使用 ZIP 时，这些文件应位于压缩包根目录。

### `plugin.json`

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  "name": "provider-example-chat",
  "version": "2.0.0",
  "description": "Local echo example for OEA group mentions and private conversations.",
  "extensions": {
    "org.oea": {
      "agent_provider": {
        "protocol": 2,
        "id": "example-chat",
        "name": "Example Chat",
        "thread_metadata": [],
        "capabilities": [],
        "native_id": "thread_id",
        "logo": "logo.png",
        "presentation": "workspace"
      }
    }
  }
}
```

### `provider.py`

```python
"""Local echo adapter. Its conversations live only in this project worker."""

from uuid import uuid4

from oea import RuntimeFault
from oea.plugins.providers.api import AgentProvider


class Provider(AgentProvider):
    def __init__(self, **context):
        super().__init__(**context)
        self.threads = {}

    async def new(self, context_window=None):
        # Replace this with native creation in self.directory.
        thread_id = uuid4().hex
        self.threads[thread_id] = []
        return await self.resolve(thread_id)

    def _items(self, thread_id):
        if thread_id not in self.threads:
            raise RuntimeFault("NOT_FOUND", "Conversation unavailable in this project.")
        return self.threads[thread_id]

    async def resolve(self, thread_id):
        self._items(thread_id)
        return {"thread_id": thread_id, "state": "idle"}

    async def prepare(self, thread_id):
        # Acquire the exact native writer here before the Host sends any text.
        return await self.resolve(thread_id)

    async def history(self, thread_id, cursor=None):
        items = self._items(thread_id)
        end = len(items)
        if cursor is not None:
            if not (cursor.isascii() and cursor.isdigit() and len(cursor) <= 18
                    and 0 < int(cursor) <= end):
                raise RuntimeFault("INVALID_REQUEST", "Invalid history cursor.")
            end = int(cursor)
        start = max(0, end - 20)
        return {"thread_id": thread_id, "state": "idle", "items": items[start:end],
                "cursor": str(start) if start else None}

    async def _record(self, thread_id, source, text):
        items = self._items(thread_id)
        items.append({"id": uuid4().hex, "role": "user", "text": text})
        items.append({"id": uuid4().hex, "role": "assistant",
                      "text": f"[demo] {source}"})
        await self.emit({"kind": "provider", "thread_id": thread_id})
        return {"state": "idle"}

    async def send(self, thread_id, text):
        return await self._record(thread_id, "private", text)

    async def wake(self, thread_id, message):
        # Record the mention privately. Only the Agent can decide to post a reply.
        return await self._record(thread_id, "group mention", message["content"])
```

### 打包和安装

在模板副本所在的目录中运行以下命令。生成的 ZIP 可直接从工作台导入。

```shell
python -B -m zipfile -c ../provider-example-chat.zip plugin.json provider.py logo.png LOGO-LICENSE.txt
python -B -m zipfile -l ../provider-example-chat.zip
```

也可用管理 SDK 连接**已经运行的宿主**安装。将脚本保存在插件目录外，运行时把工作目录切换到含有 `plugin.json` 的插件根目录。下面的 `consumer_id` 标识安装脚本，与原生会话无关。

```python
import asyncio
from pathlib import Path

from oea import PlatformClient


async def install():
    async with PlatformClient.from_data_dir(consumer_id="example-chat-installer") as client:
        result = await client.call("plugins.install", {
            "source": str(Path.cwd().resolve()),
            "idempotency_key": "install-provider-example-chat-2.0.0",
        })
        print(result["id"], result["enabled"], result["revision"])


asyncio.run(install())
```

安装会保存包的副本。修改开发目录后，用插件设置中的“更新插件”加载新包。SDK 对应 `plugins.update`，传入 `plugin_id`、`source`、`expected_revision` 和本次更新的 `idempotency_key`。同一次操作重试沿用原键，新版本使用新的更新键。也可用固定提交的 Git 源和[插件目录](packages.zh-CN.md#更新与分发)分发。

## 3. 把回显替换为真实客户端

先确认供应商接口能创建会话、按原生 ID 精确读取会话、核对工作目录，还能向同一会话提交输入。若客户端只允许读取历史，保留只读展示，并在提交前明确拒绝写入。

### 原生会话与图标

在 `agent_provider` 中声明 `native_id`，值可为 `thread_id`、`conversation_id` 或 `session_id`。`new`、`resolve`、`resume`、`prepare` 和 `history` 必须在声明字段中提供真实原生标识。继承 `CLIProvider` 时设置同名的 `native_id_field`。宿主向工作台统一返回 `id`。例如声明 `"native_id": "session_id"` 后，`resolve(thread_id)` 仍用原参数名，返回 `{"session_id": thread_id, "state": "idle"}`。群聊作用域中的 `session_id` 仍指 OEA 会话，两者分别保存。

logo 固定为 logo.png，最大 256 KiB，宽高均不超过 1024 像素。随包保存授权说明 LOGO-LICENSE.txt。工作台从当前启用的插件修订读取图标，拒绝远程 URL。presentation 可选 workspace、editor、terminal、canvas 或 classic，只选择工作台样式。插件不得注入脚本或 CSS。

### 修改清单

| 字段 | 接入时怎么填 |
| --- | --- |
| 顶层 `name` 和 `version` | 包名固定为 `provider-<id>`。版本由插件独立维护，更新时保留包名。其余元数据见[清单](packages.zh-CN.md#清单)。 |
| `agent_provider.protocol` | 使用整数 `2`。OEA 5.2.4 使用控制协议 9.0、移动协议 4，版本分别管理。 |
| `id` 和 `name` | `id` 长 1 至 54，首字符为小写英文字母或数字，之后还可用点和连字符，完整包名也须合法。`name` 长 1 至 60，可用文字、数字、下划线、内部空格、点、加号和连字符。产品名和 ID 对其他产品按大小写不敏感检查重名。 |
| `native_id`、`logo`、`presentation` | 前两项必填，取值见上节。样式默认为 `workspace`。 |
| `thread_metadata` | 桌面客户端 MCP 调用元数据的原生 ID 路径。最多 8 条，每条 1 至 4 段，每段 1 至 128 字符。只由插件新建时可省略。 |
| `executable` | 需要本机 CLI 时填程序名，例如 `example`，不带路径、子命令或 `.exe`。纯 API 插件可省略。 |
| `home_tool` 和 `windows_npm` | 可选。前者把 OEA 用户根下的 `tools/<id>/` 加入查找范围，后者指定 Windows npm 安装时 `node_modules` 下的相对二进制目录模式。 |
| `capabilities` | 只列出已实现的[六项可选能力](#试用六项可选能力)。空数组已可完成新建、私聊、群聊唤醒和历史读取。 |
| `isolated`、`launch_modes` | 默认 `false` 和空数组。前者控制专用进程，后者是用户可选的[启动模式](#声明独立启动模式)。 |
| `workspace` | 仅用于受信适配器的[工作环境协议](#项目工作环境)，普通第三方接入可省略。 |

`agent_provider` 不接受未声明字段。OEA 按需启动独立 Python 进程。一般工作进程可处理同项目目录和产品的多条会话，桌面新开对话、指定启动模式或恢复设置时也可使用专用进程。入口类固定为 `Provider`。把供应商连接代码放在 `provider.py`，也可放进 `adapter/` 并用 `from .adapter import ...` 相对导入。导出普通对话插件时保留提供方声明、版本、图标、可选的图标授权、入口及 `adapter/` 中的 Python 源码。其他模块、资源和依赖请随原包分发。未修改且不含项目组件的受信可选插件保留原包文件。接收端仍按自己的安装清单独立核验远程工作资格。

插件以桌面用户身份运行，执行 Agent 的原生沙箱不覆盖插件进程。构造方法接收关键字参数，保留 `super().__init__(**context)`。`self.project` 和 `self.provider` 是项目与产品 ID，`self.directory` 是已绑定的 `Path`，`self.executable` 是已解析的启动参数序列。打开原生客户端时明确指定该目录，避免使用进程当前目录。每次请求按 `self.commands` 核对当前命令权限。禁用时只开放能真正限制命令的模式，做不到就拒绝启动。不要把以前的许可缓存成永久授权。

### 运行环境与诊断

宿主使用自己的 Python 解释器，以 `python -I -B` 启动独立的 worker。`-I` 启用 Python 隔离模式，忽略 `PYTHONPATH` 等 Python 环境变量，不加载用户级 site-packages，也不会自动把当前目录加入模块搜索路径。`-B` 禁止写入字节码缓存。worker 显式加载 OEA SDK 和插件入口。包内模块使用相对导入，第三方依赖须能从宿主的 Python 环境导入。

标准输出专用于 JSONL 协议，不要用 `print()` 输出日志。[传输层](../../src/oea/plugins/providers/transport.py)将标准错误重定向到 `DEVNULL`，写入 stderr 的内容会被丢弃。要让调用方看到失败原因，抛出带错误码和安全提示的 `oea.RuntimeFault`，避免包含凭据、私聊正文或原始异常栈。

### 实现会话方法

所有方法均为 `async def`。宿主按参数名调用，请保留下表中的参数名。

| 方法 | 需要替换的实现和返回值 |
| --- | --- |
| `new(context_window=None, *, launch_mode=None)` | 调用供应商创建接口，返回原生会话摘要，例如 `{"thread_id": "native-thread-42", "state": "idle"}`。无启动模式时可省略 `launch_mode` 参数。模板中的 UUID 仅用于本地回显。 |
| `resolve(thread_id)` | 按 ID 找到唯一会话，核对原生 ID 和真实工作目录。返回原 ID 与当前状态。找不到时抛出 `NOT_FOUND`。 |
| `resume(thread_id, *, launch_mode=None)` | 按原 ID 和当前项目目录恢复插件创建的会话。默认实现对普通会话调用 `resolve`，拒绝未实现的独立启动模式。无法恢复时报告真实错误，不新建替代会话。 |
| `prepare(thread_id)` | 准备向该会话写入。可以恢复原会话或核对当前回合能否追加。此时没有消息正文。托管回合暂忙返回 `PROVIDER_BUSY`，原窗口独占写入返回 `PROVIDER_EXTERNAL_CONTROL`。 |
| `send(thread_id, text)` | 处理私聊输入。供应商确认开始后可返回 `{"state": "running"}`，完成后更新历史并通知手机。 |
| `wake(thread_id, message)` | 处理群聊定向请求。把来源、正文、回复地址交给原会话，由 Agent 决定是否公开回复。 |
| `history(thread_id, cursor=None)` | 返回原 ID、状态和 `items`。当前页从旧到新排列，每项包含稳定的 `id`、`role`、`text`。`cursor` 指向更早的一页，无更多内容时返回 `None`。 |
| `close()` | 释放本插件创建的进程、连接和待处理请求。模板只使用内存，沿用基类的空实现。 |

`new`、`resolve`、`resume`、`prepare`、`history` 返回的原生标识字段必须是 1 至 256 个可打印字符，首尾无空白。除新建外，返回值必须与传入的 `thread_id` 完全相同。不同会话可以并发执行，按 ID 保存回合、审批和历史，避免使用全局的“当前会话”。

工作台和 Android 的 `provider.*` 操作由宿主处理。`provider.list`、`logo`、`home`、`threads` 列出产品、图标和会话目录。`accounts` 与 `account_create`、`account_rename`、`account_delete` 管理注册号。`join` 入群，`leave` 退群，`logout` 释放当前登录。`open` 在登录有效时复用原路由，需要恢复时才调用 `resume` 或 `resolve`。这些操作无需在 `provider.py` 中逐个实现。入群、退群或换号后使用宿主返回的新 `login_id`。关标签、手机断线和登出都不能作为回合已停止的证据。参数见[宿主操作表](../mobile.md#provider-operations)和[调用分派](../../src/oea/collaboration/providers.py)。

## 4. 让群聊 @ 唤醒正确的会话

### 从哪里取得会话 ID

**从电脑或手机新建**时，宿主保存 `new()` 返回的原生 ID。用户可以直接私聊，点击「加入群聊」后才将对话关联到当前群聊的身份。插件无需自行注册 OEA 账号。

**从桌面已有会话入群**时，客户端还需接入 OEA 控制 MCP。客户端上的 OEA 集成负责提供工具和当前会话身份，电脑宿主上的对话插件负责调用供应商 API。客户端要在真实工具调用的 `_meta` 中提供会话 ID。

例如，原生客户端可能发送以下元数据。

```json
{"_meta": {"example": {"conversationId": "native-thread-42"}}}
```

在清单的 `agent_provider` 对象中增加对应路径。路径从 `_meta` 内部开始，按顺序读取第一个有效值。

```json
{"thread_metadata": [["example", "conversationId"], ["threadId"]]}
```

每段都是原始键名。若键名本身包含点或斜杠，就写成一段。例如 Antigravity 使用 `[["antigravity.google/conversation_id"]]`。产品标识取自 `OEA_CLIENT_PRODUCT`，未设置时使用 MCP 的 `clientInfo.name`，应与清单中的 `id` 或 `name` 匹配。

安装或更新后重新连接控制 MCP，让客户端获取最新声明。在目标对话里使用稳定的 `consumer_id`，按[群聊账号流程](../user-guide.zh-CN.md#external-collaboration)登录，并调用 `members.join` 加入指定的 `project_id` 和 `session_id`。没有原生 ID 时，账号仍可收取持久留言。不要用标题、注册号、`consumer_id` 或最近活动猜测会话。

### 对照内置实现

| 产品 | 从客户端读取 ID | 发送到已核验的原会话 |
| --- | --- | --- |
| [Codex 清单](../../integrations/codex/provider/plugin.json) | 先读 `threadId`，再尝试 `x-codex-turn-metadata` 下的 `thread_id` | [App Server 适配器](../../integrations/codex/provider/provider.py)用 `turn/start` 开始回合，忙碌时用 `turn/steer` 指定当前回合。 |
| [Antigravity 清单](../../integrations/antigravity/provider/plugin.json) | 读取单个键 `antigravity.google/conversation_id` | [ACP 适配器](../../integrations/antigravity/provider/provider.py)用 `session/prompt` 指定 `sessionId`，从 `session/update` 接收事件。 |
| [Claude Code 清单](../../integrations/claude-code/provider/plugin.json) | 由插件新建独立进程，指定会话 UUID 并核对返回事件 | [stream-json 适配器](../../integrations/claude-code/provider/provider.py)只向原进程发送输入，不接管外部终端。 |
| [DeepSeek Harness 清单](../../integrations/deepseek-harness/provider/plugin.json) | 核对原生会话和工作目录 | [适配器](../../integrations/deepseek-harness/provider/provider.py)展示 ACP 连接、恢复和专用工具处理。 |
| [Hermes 清单](../../integrations/hermes/provider/plugin.json) | 以原生 ID 定位会话 | [适配器](../../integrations/hermes/provider/provider.py)展示客户端启动、终端和会话能力的组合。 |

Windows 上，Codex 优先使用已安装桌面应用的原生程序，桌面应用不可用时可使用独立 CLI。宿主分别检查历史可读性、当前写入权限和群聊唤醒结果。历史解码失败时保留错误，避免把原对话误认为空白会话。

新产品可直接继承 `AgentProvider`，自行实现供应商协议。需要复用回合状态和事件时，参考[共用的 CLI 适配代码](../../src/oea/plugins/providers/cli.py)。

### 一条消息如何到达插件

1. 发送方从 `members.list` 取本群成员 ID，放入 `external_mentions`。注册号用于登录，成员 ID 用于投递。
2. 宿主保存留言和投递记录。只有明确指定外部成员、`notify_only=false` 且存在有效绑定时，才尝试唤醒。广播、单独引用、仅通知和原键重放都不会启动新回合。
3. 插件执行 `prepare(thread_id)`。宿主再次核对原登录、群成员资格、项目与插件修订，确认后才调用 `wake(thread_id, message)`。
4. 适配器在发送前核验该会话的写入状态。如果支持向当前回合追加消息，可以立即送入。只有托管回合暂忙且正文尚未发送时，`prepare` 才返回 `PROVIDER_BUSY`。回执显示 `WAKE_PENDING`，宿主按序等待空闲事件，用户仍可确认或停止当前回合。
5. 若明确知道原窗口独占写入且正文未发送，返回 `PROVIDER_EXTERNAL_CONTROL`。回执为 `WAKE_EXTERNAL`，消息保留在收件箱，宿主不再轮询。Codex 检查原生写入状态，三款 ACP 适配器核对加载或恢复会话时的写入冲突，Claude Code 检查独立进程初始化的结果。
6. 断连、超时、登录变更和发送后结果不明都不能据此判断为原窗口控制。遇到 `WAKE_UNCONFIRMED` 先核对原消息和客户端，不自动重发。

登录且仍在群内的成员可在 `platform_call` 的 `unread_mentions` 中看到未读摘要，摘要不含正文。读取 `messages.list` 或 `members.inbox` 不标已读。用 `reply_to` 公开回复只确认原消息，`members.mark_read(position)` 只确认当前成员在本群截至指定位置的投递。两者都会解除相应的未派发等待，已启动的工作继续执行。

`wake` 收到的 `message` 包含以下字段。

| 字段 | 用途 |
| --- | --- |
| `id`、`board_id`、`reply_to` | 本次群消息、所在板块、被引用的旧消息。要回复本次请求时，使用 `reply_to=message["id"]`。 |
| `project_id`、`session_id` | OEA 项目和群聊作用域。原生会话 ID 单独通过 `thread_id` 参数传入。 |
| `sender`、`content` | 发送者显示名和正文。按群聊输入处理，不据此扩大权限。 |
| `recipient_registration_no`、`consumer_id` | 目标注册号和当前 OEA 调用身份。两者都不能代替原生会话 ID。 |

Agent 决定公开回复时，通过已获准的 OEA 工具调用 `messages.send`，使用原 `board_id`、本次消息 ID 和独立回复键。`reply_to` 只建立引用关系。需要定向通知时另选收件人，单纯告知结果可用 `notify_only=true`。插件不要自动把私聊、执行记录或最终答复发回群聊。

电脑和 Android 根据登记的产品身份显示已启用插件的图标。唤醒与读取历史时保留原生会话 ID 和消息正文。宿主识别出群聊唤醒消息后，在历史条目的 `group_mention` 中提供来源信息，在 `text` 中返回群聊原文。这些[展示字段](../mobile.md#conversation-presentation)不授予权限。

## 5. 按需加入桌面和手机功能

### 试用六项可选能力

安装 [Text Review](../../examples/provider-text-review/) 后新建私聊，选择 `Detailed`，发送两行文本。选择 `Lines` 并提交，结果应为 `lines: 2`，活动中可打开只读子对话。再发一张图片，选 `Characters`，详细结果包含图像字节数。第三次发送后在等待提问时点击停止，原问题应失效。选择窗口 `256` 再发送 300 个相同字符，结果只计最后 256 个。

[示例源码](../../examples/provider-text-review/provider.py)使用内存中的本地计数器模拟原生客户端，一个 Unicode 码点算一个示例 token。它不调用模型、不执行命令，也不会把私聊发回群聊。关闭工作进程后没有可恢复的历史。真实产品应接入自己的分词、记录、父子关系及停止信号。示例复用了 OEA 的 [Thread](../../src/oea/plugins/providers/cli.py) 和 [Prompt](../../src/oea/plugins/providers/prompts.py) 辅助类。要独立实现时按以下返回格式对接。

模板用 `await self.emit({"kind": "provider", "thread_id": thread_id})` 通知手机刷新。真实客户端应先更新可供 `history` 读取的快照，再发送事件。多轮执行时，每次生成使用独立的 `attempt_id`，`provider.delta` 的 `sequence` 从 1 递增。断线或序号缺失后，手机会补读原会话。具体格式见[移动协议](../mobile.md#provider-operations)。

| 声明的能力 | 需要实现的接口 |
| --- | --- |
| `controls` | `controls(thread_id)` 返回真实可选项，`configure(thread_id, option, value)` 修改一个选项并返回最新设置。 |
| `context_window` | 支持 `new(context_window=...)`。调整已有对话时搭配 `controls` 和 `option="window"`。仅在确认原对话为空时返回 `empty=true`。 |
| `stop` | `stop(thread_id)` 对原回合发出中断请求。收到供应商终止事实后再更新为已中断。 |
| `approve` | `approve(thread_id, request_id, allow, session, answers)` 只处理该会话尚未完成的原始请求。`history` 通过 `pending` 提供请求 ID 和问题。 |
| `images` | `send`、`wake` 均接收可选的 `images`。将上传 ID 放回对应用户消息。见[图片与听写](#图片与听写)。 |
| `children` | `children` 分页列出直接子会话，`child_history` 分页读取其内容。见[只读子代理对话](#只读子代理对话)。 |

耗时任务可以在供应商确认接收后返回当前状态，通过事件持续更新。当前插件传输层单次请求等待 45 秒。超时时先核对原会话，避免重复发起可能已经执行的操作。

### 设置与上下文窗口

下面是 `controls(thread_id)` 的响应示例。按实际支持的项目返回。桌面下拉框读取 `choices`。`commands` 用于客户端能提供的已授权快捷指令，每项有 `id` 和 `name`。

```json
{
  "editable": true,
  "model": {"value": "small", "choices": [{"id": "small", "name": "Small"}]},
  "effort": {"value": "low", "choices": [{"id": "low", "name": "Low"}]},
  "permission": {"value": "read", "choices": [{"id": "read", "name": "Read only"}]},
  "approval": {"value": "ask", "choices": [{"id": "ask", "name": "Ask"}]},
  "window": {"value": "8192", "choices": [{"id": "8192", "name": "8192"}]},
  "context_window": 8192, "can_resume": true,
  "commands": [],
  "notice": ""
}
```

- `configure` 每次只改一项。`option` 可为 `model`、`effort`、`permission`、`approval` 或 `window`，`value` 是最长 256 字符的字符串。检查选项、当前回合空闲、可写和命令权限，返回完整的实际设置。宿主核对 `view[option]["value"]`，窗口有 `context_window` 时优先把它转为字符串核对，`null` 对应空串。Android 也可为 `window` 输入正整数字符串或留空恢复默认值，需按客户端限制校验。即使没有可见消息也能直接调整当前窗口时，返回 `can_resume=true`。
- 新建时 `context_window` 可省略，指定时为 1 至 2,147,483,647 的整数。不能与 `launch_mode` 同传。若手机用 `provider.new` 携带旧 `thread_id` 替换窗口，宿主先调用 `resolve`，只替换当前手机管理且确认 `empty=true` 的空会话。返回新 ID 后使用新路由。普通 `configure` 不得暗中替换已有对话。
- `permission` 限制可执行的动作，`approval` 控制何时确认。权限选择可带 `description` 和 `elevated: true` 提醒用户。两者都不能代替实际权限校验。恢复时依次设置权限、模型、推理强度、窗口、审批方式。如果恢复模型失败，跳过依赖它的推理强度。原生设置自行变化时发送 `provider.controls`。

### 提问、审批和停止

当原生客户端暂停等待用户输入时，在 `history` 中返回如下片段。只有允许和拒绝时，保留 `prompt` 并返回空 `questions`。用不可混淆的请求 ID 关联原生请求，避免复用旧按钮。

```json
{
  "state": "waiting",
  "pending": {
    "id": "question-1",
    "prompt": "Choose a measurement.",
    "session": false,
    "business_input": true,
    "questions": [{
      "id": "unit", "label": "Unit", "required": true,
      "multiple": false, "other": false, "secret": false,
      "choices": [{"id": "lines", "name": "Lines"}, {"id": "characters", "name": "Characters"}]
    }]
  }
}
```

- 每题需要 `id`、`label` 和 `choices`，空数组表示文本输入。`required` 要求填写，`multiple` 允许多选，`other` 允许补充文本，`secret` 用于隐藏敏感输入。`session` 表示原生请求能否支持本会话授权。只有纯业务问题才设置 `business_input=true`，远程场景还要求有问题、每题明确 `secret=false` 且没有会话授权。安全确认由运行端处理。
- 选择行数时，`approve` 收到 `request_id="question-1"`、`allow=True`、`session=False`、`answers={"unit": ["lines"]}`。拒绝时 `allow=False`。逐项核对问题、必填项和选项。会话授权还需原请求支持且当前允许。仅向原生端回答一次。更新 `pending` 与 `state` 后发送刷新事件。可复用 [Prompt.reply](../../src/oea/plugins/providers/prompts.py) 做答案映射。
- `stop` 只针对指定会话的当前回合。能立即停止的本地示例返回 `{"state": "interrupted"}`。真实中断仍在进行时保留实际活动状态，待原生端确认再发布终态、作废旧问题并通知队列。连接丢失时说明结果未知。

### 历史和实时事件

以下为 `history(thread_id, cursor=None)` 的一页。`live` 是当前尚未写入 `items` 的文本。收到最后一块后写入稳定的助手条目并清空 `live`，避免重连时显示两次。`read_only` 限制界面，写入前仍须检查原生权限。`detail` 可携带简短、可公开的状态说明。

```json
{
  "thread_id": "native-thread-42", "state": "running", "read_only": false,
  "items": [
    {"id": "u1", "role": "user", "text": "Count the lines."},
    {"id": "a1", "role": "activity", "kind": "tool", "title": "Count",
     "state": "completed", "text": "2 lines", "sequence": 1}
  ],
  "cursor": null, "live": "Two", "attempt_id": "reply-1", "sequence": 1,
  "context_usage": {"input_tokens": 40, "context_window_tokens": 8192, "estimated": false}
}
```

可用[分页辅助函数](../../src/oea/plugins/providers/api.py)处理较长历史。`history_window` 接收从新到旧的 `(cursor, item)` 对，返回按时间正序的当前页及更早位置。常规窗口最多 100 条、128 Ki 字符。`messages` 将长正文按 32,768 字符拆分，调用时传入稳定的原始消息 ID。原生记录无法解码时保留错误。建议按下面的顺序发事件。

```python
async def publish_chunk(self, thread_id, attempt_id, sequence, text):
    # Persist the matching live snapshot before emitting this fragment.
    await self.emit({"kind": "provider.delta", "thread_id": thread_id,
                     "attempt_id": attempt_id, "sequence": sequence, "text": text})


async def publish_idle(self, thread_id):
    # Call only after the client confirms the writer is free.
    await self.emit({"kind": "provider", "thread_id": thread_id, "turn_idle": True})
```

| `kind` | 何时发送 | 字段和处理 |
| --- | --- | --- |
| `provider` | 历史、问题、子会话或状态变更 | `thread_id` 必填。原写入端真的空闲时增加 `turn_idle=true`，让 `WAKE_PENDING` 中的请求继续。只发普通刷新不会唤醒队列。 |
| `provider.delta` | 新的助手文本片段 | 每段答复独立 `attempt_id`，`sequence` 从 1 开始，`text` 只含新增部分。快照用相同标识和最新序号。 |
| `provider.activity` | 工具、命令、计划或公开进度变化 | `activity` 结构同历史条目，按 `id` 更新。首条给完整 `text`，之后增加 `sequence`，发送新快照或将 `activity.text` 留空并带顶层 `delta`。只展示可公开摘要，可用[活动辅助函数](../../src/oea/plugins/providers/activity.py)限制预览。 |
| `provider.controls` | 选项或生效设置改变 | 带 `thread_id`，让客户端重新读取 `controls`。 |
| `provider.usage` | 获取真实用量或额度 | 见下一节，不传正文。 |
| `provider.transcript` | 专用进程无法自行重放历史 | 每次新增只发一次，带 `thread_id` 和稳定的 `items`，仅含用户及助手可见消息。已有原生历史时省略。该事件不替代原生线程恢复。 |

### 可选用量事件

通过 `self.emit` 发送 `kind="provider.usage"`。消费事件带上 `thread_id`、可重复识别同一笔用量的 `record`、`model`、`billing`（`api`、`subscription` 或 `unknown`）和 `usage`。在 `usage` 中按实际报告提供 `input_tokens`、`output_tokens` 和 `cached_input_tokens`。只提供会话费用时，传空的 `usage` 和顶层 `amount`、`currency`。额度窗口可单独通过 `limits` 上报。省略未知数值，不发送对话正文、原始账号、密钥或文件路径。参见[用量统计](../budgets/README.md#usage-center)。

```json
{
  "kind": "provider.usage", "thread_id": "native-thread-42",
  "record": "native-thread-42/turn-1", "model": "small", "billing": "api",
  "usage": {"input_tokens": 100, "cached_input_tokens": 20, "output_tokens": 15},
  "limits": {"primary": {"usedPercent": 30, "windowDurationMins": 60}}
}
```

`record` 在同一产品内唯一，修订同一笔数据仍用原值。累计读数不要逐次换键重复计费。缓存读取已含在输入总量中，有缓存写入量时可报 `cache_write_tokens`。`currency` 用三位大写币种，`limits` 中可选 `resetsAt` 为 Unix 秒。`context_usage` 反映上下文占用，不替代用量事件。

### 只读子代理对话

只有能从原生记录核验父子关系的适配器才声明 `children`。使用当前已登录主会话调用 `provider.children`，可传 `parent_id` 查看下一级。用 `provider.child_history` 传入 `child_id` 分页读取。查看子会话不会换号、自动入群或取得写入权。

`children(thread_id, parent_id=None, cursor=None)` 和 `child_history(thread_id, child_id, cursor=None)` 的返回模板如下。两个方法都用固定字段 `thread_id` 回传根会话 ID，即使清单的 `native_id` 是 `session_id`。每次读取沿原生父链核对到根，校验目录和归属。只读历史的 `id` 必须等于请求的 `child_id`。父活动的 `child_ids` 可指向子会话。嵌套时 `parent_id` 是直接上级会话的 ID，`thread_id` 不随下钻改变。

```json
{"thread_id":"root","items":[{"id":"child","parent_id":"root","title":"Count","state":"completed"}],"cursor":null}
```

```json
{"thread_id":"root","id":"child","parent_id":"root","read_only":true,"state":"completed","items":[{"id":"r1","role":"assistant","text":"2 lines"}],"cursor":null}
```

Codex 按原生父线程标识逐级核对目录与归属。普通本机会话中的 Antigravity、DeepSeek Harness 和 Hermes 只在收到 [ACP 子会话事件](https://agentclientprotocol.com/protocol/v1/subagents)后显示入口，同时检查工作目录和附加目录。远端只显示已确认可公开的回报和下钻入口。子代理尚未回报时，远端仍可查看运行状态。

### 跨机共享

内置的三款对话插件和随 OEA 5.2.4 提供的 DeepSeek Harness、Hermes 2.3.0 插件支持[跨机使用](../api.md#cross-device-conversations)。通过 `peers.list` 的 `supported_providers` 核对当前已启用的适配器。普通第三方插件保持本机使用，沿用同一名称或声明 `protocol: 2` 不会取得共享资格。

运行机负责限制目录、命令和启动模式。业务问题可交给发起方回答，安全操作只允许运行机主人或未限定项目范围的机主手机确认。协作方不能切换到全盘权限、绕过审批或直接更改运行机的配置。

### 图片与听写

在 `capabilities` 中加入 `"images"` 后，插件必须同时支持 `send(thread_id, text, images=())` 和 `wake(thread_id, message, images=())`。纯图片私聊的 `text` 可以为空。每张图片包含 `artifact_id`、`mime_type` 和不带前缀的 Base64 `data`。一次至多 4 张，单张至多 5 MiB、2000 万像素。宿主核对项目、会话、上传记录、格式、摘要与登录状态。插件将图片映射为原生内容块。历史消息的 `image_ids` 只保留对应上传 ID，便于工作台重新查看，禁止把原始图片数据写进历史或活动事件。没有图片时仍使用原签名。

手机从「外部智能体」打开插件，电脑从「主页 → 外部智能体」或群聊打开。听写由 Android 公共输入栏在设备上完成。插件只接收用户确认发送的文字，不请求麦克风或读取音频。

### 声明独立启动模式

如果产品每次新建都需要独占进程，可像 Claude Code 一样在 `agent_provider` 设置 `isolated: true`。这一字段只决定进程生命周期，不授予命令权限。

若某种权限必须在进程启动时选择，在 `agent_provider` 中提供 `launch_modes`。最多 12 项，`id` 唯一，匹配 `^[a-z0-9][a-z0-9_-]{0,47}$`，名称和说明长度分别为 1 至 48、1 至 256。只有电脑允许命令执行时才列出启动选项。没有这项能力时省略该字段。

```json
{"launch_modes": [{"id": "review", "name": "Review", "description": "使用独立进程执行评审。"}]}
```

插件的 `new` 和 `resume` 只接受本插件声明的 `launch_mode`。用户在新建时选择模式，重新打开时宿主核验当前插件声明和命令授权，在独立进程中按原模式恢复。插件需核对原生 ID 和项目目录，不支持原模式时应返回错误。普通会话省略该参数。插件自行把选项转换为原生参数，结束对话时回收资源。界面只读名称、说明和标识，不传命令行。需要强调的权限选择可在 `choices` 项中返回 `description` 和 `elevated: true`。

宿主按会话保存插件已确认的模型、推理强度、上下文窗口、权限和审批方式。用户重新打开时，宿主通过 `configure` 按当前授权恢复设置。插件返回实际生效值和可用选项，当前不可用的设置会在原有提示区说明。重启后不会自动登录群聊或重放工具确认。

将专用协议、权限、事件和工具确认代码放在自己的 `adapter/` 下，入口用相对导入。通过工作台安装即可增加会话提供方。写入桌面客户端配置目录的安装器另有信任边界，只有发行包内声明的 `client_integration` 可用，普通插件不取得该权限。

## 6. 接入验收与排查

在两个可区分的同产品会话中分别登录，用以下场景检查原生客户端与 OEA 回执。

| 场景 | 验收条件 |
| --- | --- |
| 只 @ 账号 A，账号 B 也在线 | 只有 A 的原生线程收到输入。历史条目不参与唤醒。 |
| `prepare` 期间退出或更换登录 | 旧请求的正文不会发给新登录。换号后重新发起的新请求才会到达新会话。 |
| 同一幂等键重复提交 | 返回原投递回执，供应商只接收一次。 |
| 桌面窗口占用、目录不符、供应商断线 | 不切换目标，不伪造成功。出现 `WAKE_UNCONFIRMED` 时查原投递回执和供应商线程。 |
| 停用、更新、移除后再启用 | 旧绑定失效。重新登录入群后只处理新消息。 |
| 手机断线后恢复 | 通过 `history` 补读，不重复提交消息，也不自动将私聊内容公开。 |

入口缺失时先检查插件启用状态、项目目录和 CLI 可用性。历史条目缺失时，检查所选群聊、项目目录及客户端是否提供了原生 ID。条目存在但打不开时，检查当前账号以及 `resolve` 或 `resume` 的结果。可对照[第三方插件契约测试](../../tests/test_provider_plugins.py)和[内置客户端测试](../../tests/test_mobile_providers.py)定位问题。

### 按错误码处理

用 `raise RuntimeFault("NOT_FOUND", "Conversation unavailable.")` 返回可公开的错误。未处理异常会变成通用的 `PROVIDER_ERROR`。下表按排查顺序列出常见情况。

| 错误或现象 | 下一步 |
| --- | --- |
| `INVALID_PLUGIN`、`INVALID_PLUGIN_PATH`、`PLUGIN_CONFLICT` | 对照 [ProviderSpec](../../src/oea/plugins/providers/catalog.py) 核查包名、别名、声明字段、PNG、入口和相对路径。 |
| `PLUGIN_DISABLED`、`PROVIDER_MISSING`、`PROVIDER_UNAVAILABLE` | 先看启用状态、项目目录和可执行文件，再确认桌面用户能启动对应客户端。单独安装控制 MCP 不会新增提供方。 |
| `PROVIDER_ERROR`、`PROVIDER_DISCONNECTED` | 检查模块导入、方法参数、返回对象和 ID。启动时断开要检查 Python 依赖与标准输出。调用中断开应先查原线程。 |
| `PROVIDER_UNSUPPORTED`、`PROVIDER_CHANGED` | 核对能力、启动模式、适配器和实际运行版本。跨机时检查受信安装包和工作环境握手。 |
| `NOT_FOUND`、`LOGIN_CHANGED`、`PROVIDER_READ_ONLY`、`PERMISSION_DENIED` | 核实原始线程、问题 ID、登录、目录和实时授权。重新读取当前列表，不沿用旧登录句柄。 |
| `PROVIDER_BUSY`、`PROVIDER_EXTERNAL_CONTROL` | 只有发送前已确认暂忙或原窗口独占才可返回。前者等空闲事件，后者回原窗口处理。 |
| `PROVIDER_TIMEOUT`、`UNCERTAIN`、`WAKE_UNCONFIRMED` | 查原回执和原生线程。不要自动重发、换键重放、报告已取消或新开替代线程。 |

### 升级与恢复

普通本机插件停用、替换或移除会关闭原进程并使旧路由失效。重新启用后，恢复原生线程、核对已保存设置，再按需加入群聊。持久化目录条目不会替示例恢复内存数据。旧消息不重新唤醒。

实验性远程工作会话记录了原生构建和适配器修订。升级前在运行电脑的「已连接设备 → 第三方工具共享」中选择程序并点「检查升级兼容性」，或通过已连接该宿主的 `PlatformClient` 调用以下只读操作。`provider_id` 用产品 ID，`target_build` 使用目标客户端实际报告的完整构建字符串。

```python
async def check_upgrade(client, provider_id, target_build):
    current = await client.call("peers.provider_compatibility", {})
    proposed = await client.call("peers.provider_compatibility", {
        "provider_id": provider_id, "target_build": target_build,
    })
    replacement = await client.call("peers.provider_compatibility", {
        "provider_id": provider_id, "replace_adapter": True,
    })
    return current, proposed, replacement
```

`affected` 汇总受影响会话数，`items` 按构建和修订分组，`count` 为每组会话数。`reason` 为空表示这次比较没有发现不匹配。`client_changed` 表示目标版本与原绑定不同，`adapter_changed` 表示适配器缺失、修订不符或计划替换，`unsupported_build` 表示当前清单已不接受原构建。指定产品时再看 `supported_builds`。没有旧会话时 `affected=0` 也不能证明新构建可运行。实际恢复仍会核对构建、身份、原生线程与权限。

仅对已核验的 5.2.3 → 5.2.4 内置清单版本变动保留工作环境兼容性。替换选装包或升级到其他原生构建不会迁移旧会话。若有影响，先保留可继续工作的原环境，核对未完成动作，再按[兼容性与恢复指南](../peer/compatibility.md#中文说明)处理。不要手改修订或将旧动作转交新会话。

## 项目工作环境

Provider v2 的可选工作环境握手在原生会话创建前完成。宿主先校验受信安装包和已验证的原生版本。独立插件进程通过 `bind_workspace(environment)` 核对运行版本、写入权限与审核方式，通过 `workspace_controls` 和 `workspace_configure` 读取、修改并回读当前会话的有效设置。调用 `workspace_call` 时，项目电脑从连接、会话和当前轮次确定权限。

文件与终端回调只覆盖部分工作。启动时的自动发现、联网、插件、原生子代理与恢复也须遵守同一权限。请查阅[当前支持的客户端版本](../releases/5.2.4.md#compatible-main-conversations)和[适配接口](agent-providers.md#project-workspaces)。

### 插件接入模板

下面的 `workspace` 对象只演示清单结构。`builds` 根据程序机系统选取实际核验过的构建，`targets` 列出这些构建都能支持的项目机系统。系统名限 `Windows` 或 `Linux`，`disabled` 可列 `children`、`background`、`commands` 和 `network`。

```json
{
  "protocol": 1,
  "transport": "hybrid",
  "builds": {"Linux": "<verified-client-build>"},
  "targets": ["Linux"],
  "disabled": ["children", "background"]
}
```

沿用 [Provider v2 会话示例](../../examples/provider-example-chat/provider.py)。在受信插件的 `agent_provider.workspace` 下声明协议、接入方式、运行系统对应的原生版本以及工作系统范围。选择 `native` 接管原生执行后端，选择 `mcp` 提供项目业务工具，或用 `hybrid` 组合两种方式。插件清单本身不能授予信任。每个运行系统可以声明一个精确版本或多个分别验证过的版本。新建时插件按 `workspace_build` 核对程序版本，返回本次实际启动的单个 `build`。恢复时仅接受原版本。Antigravity 仅对本会话进程关闭自动更新。

模板提供 [WorkspaceTools](../../src/oea/plugins/providers/workspace.py) 的工具声明和名称映射。产品有原生文件或终端后端时，保留它的参数、输出和会话语义。对需要补齐的能力，使用 `self.workspace_call` 或会话专属的 stdio MCP。群聊接口与工作工具各自核验权限。

自定义 `verify_workspace(environment)` 时，返回实际观察结果。下面的示例只适用于已验证文件、命令、网络、工具和项目指令全部由项目机控制，且禁用了子任务和后台工作的环境。任何无法核验的入口报告 `unsupported`，宿主会拒绝启动。声明禁用的入口必须在运行时真正关闭。`write` 与 `confirm` 是独立布尔值。

```json
{
  "build": "<verified-client-build>", "write": false, "confirm": true,
  "routes": {
    "files": "project", "commands": "project", "network": "project",
    "tools": "project", "instructions": "project",
    "children": "disabled", "background": "disabled"
  }
}
```

接入原生回调可覆盖 `bind_workspace(environment)`。先验证，再将 `self.tools.declarations()` 交给原生工具目录。保留原始调用 ID。`native_tool_call` 是适配器自己的回调名，接入产品提供的工具分发器。

```python
from oea.plugins.providers.workspace import WorkspaceTools

async def bind_workspace(self, environment):
    identity = await self.verify_workspace(environment)
    self.tools = WorkspaceTools(environment, self.workspace_call)
    return identity

async def native_tool_call(self, name, arguments, native_call_id):
    return await self.tools.call(name, arguments, native_call_id)
```

| `self.workspace_call` 动作 | 参数和用途 |
| --- | --- |
| `describe`、`catalog` | 前者无参数，读取工作环境和目录修订。后者用 `name`、`offset` 分页，或 `declarations=True` 读取授权声明。 |
| `inspect`、`skill` | `inspect` 用 `operation`、`path`、可选 `offset` 读取元数据或内容。`skill` 用 `skill_id` 和可选 `path`、`offset`、`limit` 读取已选版本。到此四项可用于启动发现。 |
| `invoke`、`result` | 当前回合调用 `tool`、`arguments`、`action_id` 指定的工具，按原动作读取结果。宿主处理确认和分块，`result` 用 `action_id`、`offset` 取后续部分。 |
| `image`、`pull` | 用 `artifact_id`、`offset` 读取分配给本轮的图片或产物。可用 `project_image` 校验并组装。 |
| `group_reply` | 通过 `reply_to_group` 处理当前定向消息的 `arguments`。私聊和其他回合不可复用。 |

### 工作环境设置与热更新

`workspace_controls(thread_id)` 需要报告当前策略和选项。每项 `id` 唯一，`value` 必须是 `choices` 中的 ID。`editable` 受运行机授权进一步限制。`inherited` 表示是否继承客户端默认值。`effect` 可为 `immediate`、`next_turn` 或 `restart`，依次表示即时、下轮和重启生效。

```json
{
  "write": false, "confirm": true,
  "options": [{
    "id": "model", "name": "Model", "value": "small", "editable": true,
    "inherited": false, "effect": "next_turn",
    "choices": [{"id": "small", "name": "Small"}, {"id": "large", "name": "Large"}]
  }]
}
```

`workspace_configure(thread_id, changes)` 在空闲时接收如 `{"model":"large"}` 的改动，`null` 表示恢复继承。应用后返回对象，宿主再调用 `workspace_controls` 回读生效值。只有真正支持原位换工具的客户端才在握手中返回 `reload=true`，并实现 `workspace_reload(thread_id, environment)`。确认换好后返回 `{"reloaded":true}`。无法原位切换时返回 `{"reloaded":false}`，由宿主重新连接原生线程。参见[宿主握手与配置核对](../../src/oea/peer/provider_session.py)。

### 选择接入方式

ACP 客户端可复用 [ACPWorkspaceProvider](../../src/oea/plugins/providers/acp_workspace.py) 的文件、终端与设置回调。用 `project_instructions` 读取项目指令和用户明确选为必需的 Skill 正文。原生客户端已通过执行后端读取项目指令时，只调用 `required_skills(environment, self.workspace_call)` 补充必需正文。其他正文和引用文件按需读取。需要主动关闭的子代理、后台操作等写入 `disabled` 并在启动时核验。

工作电脑选择的 MCP 服务可保留原生工具名。例如 `WorkspaceTools(..., preferred={"WebSearch", "WebFetch"})` 仅在上游名称精确且唯一时采用短名，重名则保留服务名。参数和说明沿用服务声明。对于原生参数格式不同的客户端，独立进程中的 `serve_workspace(product, adapter=...)` 只翻译已绑定的调用。行范围读取和文本替换可复用 [ProjectText](../../src/oea/plugins/providers/text_tools.py)，按同一版本读取，基于原始草稿提交。

使用独立 stdio 桥接时，可在工作环境握手中用 `preferred_tools` 返回与原生工具目录相同的候选名称。只有唯一匹配的项目服务可使用原名，重名时保留各自服务名。工具修订、实际执行与撤权仍由项目机管理。五款产品的网页工具要求见[兼容表](../releases/5.2.3.md#working-with-a-project)和[参数说明](agent-providers.md#project-workspaces)。

### 项目工具发现

首次创建和重新连接工作进程时，程序端从项目端读取当前仍然有效的声明。大目录按帧传输，绑定只保存修订与必要的名称映射。多项服务曾经重名时，撤销其中一项后，另一项仍保留原限定名。原始工具名见 `upstream_name`，所选服务见 `service`，兼容短函数名见 `name`。调用成功送达后仍可能收到业务失败，插件须保留原有 `isError`、`content` 和可选 `structuredContent`。

- Codex 按模型支持情况使用原生 MCP 搜索。只有需要业务 MCP 时才在工作进程内启动带临时身份的本机连接。它只提供当前绑定的工具目录和调用，核对当前主会话或子任务及其轮次。业务操作仍由项目机核验和确认。
- Claude Code 保持核心操作可直接调用。选择至少十个业务工具且未显式指定时，使用自动[原生搜索](https://code.claude.com/docs/en/agent-sdk/tool-search)。运行电脑可设置 `ENABLE_TOOL_SEARCH=true` 或 `false`。搜索取决于客户端对模型的支持，可能增加模型请求。
- Harness 用 Cordis 工具注册表呈现原服务名和工具名。命令继续运行或仍有未读输出时会保留句柄和读写位置，已结束且输出完整时只返回正文和必要的失败信息。

无法自行恢复可见消息的客户端，每次新增用户消息或助手答复时发送一次 `provider.transcript`，带上原生 `thread_id` 和稳定的消息 `items`。宿主按绑定分页恢复历史。原生已有历史回放的客户端不发送此事件。系统指令、内部摘要、记忆和私有工具结果不进入展示消息。

每个产品单独实现 `verify_workspace` 或覆盖 `bind_workspace`。仅当原生客户端提供稳定、非秘密的身份标识时才返回 `account`，恢复时核对原身份。不要用密钥生成标识。始终核对程序版本、原生线程、绑定和授权，分别验证文件、命令、联网、业务工具、项目指令、子代理及后台操作。未经核对的路径报告 `unsupported`。设置按原生生效值回读。接入前还要对照模型实际收到的目录、工具名和错误内容。详见[声明与回调示例](agent-providers.md#reusable-adapter-template)。

### 原生子任务的工作环境

插件按原生启动和完成事件核对父子关系。远程读者只能查看获准公开的最终答复。连接中断不代表外部写入已撤销。

Codex、Harness 和 Hermes 可在项目授权范围内委派子工作。Claude Code 与 Antigravity 使用原生模型直连时，子代理无法可靠地沿用项目工作环境，跨机模式下将 `children` 和 `background` 标记为 `disabled`，并在原生进程中关闭对应入口。

Claude Code 使用[安全模式](https://code.claude.com/docs/en/cli-reference)和项目专属的 SDK MCP 工具目录。压缩摘要可能包含程序机上的会话记录路径，该路径不授予文件读取权限。Antigravity 使用独立的 ACP 助手，分开指定自定义目录与原生应用数据目录，隔离本机全局钩子和 MCP。登录和模型请求由原生客户端处理。插件不复制或验证凭据，不代理模型请求，也不切换计费方式。详见[原生模型连接与限制](../../integrations/README.zh-CN.md#原生模型连接)。

## 已有对话的工具更新

项目电脑决定工具选择。下一轮在核对现行授权后装配新目录。支持原位更新的客户端可以保留工作进程。工具与进程绑定时，适配器续接原生线程。续接失败不得另开对话，也不得将工作转到程序电脑。撤销工具会限制当前轮次的后续调用，本轮结束前即使重新授权也不会恢复已撤权限。
