# Connected devices and shared projects · 已连接设备与共享项目

**OEA 5.2.4** · Remote work and remote collaboration are experimental. 远程工作和远程协作均为实验性功能。

## Connect a device · 连接设备

On the computer you want to reach, open **Connected devices → Add device**. Choose a computer or phone. Use **Automatic** for a direct connection when available, **Local network only** to avoid relays, or **Custom relay** to use your own. Paste the one-time invitation on the other computer or scan it with the phone. Check the six digits and select **Approve** on the inviting computer within five minutes. Keep the invitation private.

在被连接的电脑上打开 **已连接设备 → 添加设备**，选择电脑或手机。**自动** 优先直连，**仅局域网直连** 不使用中继，**自建中继** 使用你指定的服务。把一次性邀请粘贴到另一台电脑，或用手机扫码。核对六位数字，在五分钟内回到发出邀请的电脑上点 **同意连接**。请妥善保管邀请。

| Device · 设备 | Access granted by the computer · 电脑授予的权限 |
| --- | --- |
| **My phone · 我的手机** (default · 默认) | Personal access, including private projects and the approval inbox. You can limit access to specific projects. 本人使用，可以访问私密项目和审批收件箱，可限定项目范围。 |
| **Teammate’s phone · 协作手机** | Shared projects and the Agent interactions enabled by their owners. 仅访问获准的共享项目，按项目设置与已有助手对话或在群聊中 @ 它。 |
| **Computer · 协作电脑** | Only the projects and tools shared with that computer. 只可访问对它开放的项目与工具。 |

Use the device list to rename, disconnect, reconnect or remove a device. Disconnecting keeps the pairing and pauses automatic connections. **Pause all connections** applies to the whole computer. Unblocking a device requires pairing it again. On Android, name and switch between saved computers. Each computer supplies its own projects, conversations and actions. Phones cannot connect to one another.

在设备列表中可以改备注、断开、重新连接或移除设备。主动断开会保留配对并停止自动连接。**暂停全部连接** 对整台电脑生效。解除拉黑后需要重新配对。Android 可以给已保存的电脑改备注、切换电脑，各台电脑分别提供自己的项目、对话和操作。手机之间不能互连。

## Choose who can see a project · 选择项目的可见范围

New projects start as **Private (Only me)**. Choose **Shared (Team)** to review which collaborators can view the project. Projects migrated from 4.x start private. With no connected devices, nothing is sent. In **Project settings → Device collaboration**, a shared project offers **All connected devices**, **Only selected devices** and **Everyone except selected**. Changing visibility leaves the device pairing intact.

新项目默认 **私密（仅自己可见）**。选择 **共享（团队可见）** 时，请核对哪些设备可以查看项目。从 4.x 迁移的项目默认私密。没有连接设备时不会发送内容。在 **项目设置 → 多机协作** 中，共享项目可选 **全部已连接设备**、**仅指定设备可见** 或 **除指定设备外均可看**。调整可见范围会保留设备配对。

Under **Agent access**, choose **Chat** and **Group @** independently for each assistant. Both start off. Chat lets a teammate open a conversation and see their own requests. Group @ lets them call an existing group member. The project computer runs the assistant and uses its model quota.

在 **助手权限** 中，逐个勾选 **允许对话** 或 **允许群聊 @**。两项默认都关闭，可以同时开启。对话权限让协作者新开对话并查看自己的请求。群聊权限允许他们在群里 @ 已加入的助手。助手在项目所属电脑上运行，消耗这台电脑的模型额度。

**Ask before renaming this project or starting a third-party chat here** starts on. In **Inbox → Needs my attention**, review the device, project and changed fields before approving or declining. Ordinary conversations and runs can continue. A separate amber request shows the file or command an assistant is waiting to use. **Allow once** covers only that action. The computer and an authorized personal phone share the same decision.

**项目改名或在本机新建第三方对话需我同意** 默认开启。到 **收件箱 → 待我处理** 查看来源设备、项目和字段改动，再同意或拒绝。正常对话和运行不受影响。琥珀色的即时请求会显示助手正等着写入的文件或执行的命令。**允许本次** 仅对这一步有效。电脑和获准的个人手机共用同一处理结果。

## Work across computers · 跨电脑协作

- **Devices.** A colored device badge identifies where an Agent runs. In a group, open the badge to see the device and contact options. Sharing a group grants no access to other projects or private conversations. Offline members are dimmed. A saved message alone does not confirm delivery, reading or the start of work.
- **OEA Agents.** In a shared project, choose **New conversation** and select an available assistant. Create, configure or remove assistants directly on the project computer. Both phone roles use the models configured there.
- **Other Agents.** Tools start as **Only me**. Share them with all, selected or all except selected devices. When shared tools are available, choose the device first, then the tool. Check the program and project computer names. Choose project permissions and tools for the conversation. Work runs on the project computer. The program and its model service receive the messages, file excerpts and results needed for the task.
- **Interruptions.** During reconnection, keep typing. After six failed attempts, choose **Reconnect** when ready. Previously synced content stays read-only while offline. Loss of access removes the saved view when the change arrives or on reconnection. If a result is unconfirmed, refresh before trying again.

- **设备**　彩色设备标记表示 Agent 在哪台电脑上运行。点群里的标记可查看来源设备和联系选项。同群成员看不到彼此的其他项目或私聊。离线成员会变灰。消息已保存、已送达、已读和关联任务分别显示。
- **OEA 智能体**　在共享项目中点 **新建对话**，选择可用的助手。要创建、配置或删除助手，请直接在项目所属电脑上操作。个人手机和协作手机都沿用该电脑设置的模型。
- **外部智能体**　工具默认 **仅自己使用**，可共享给全部、指定或指定以外的设备。有共享工具时先选运行设备，再选工具。核对运行电脑和工作电脑，选择本次对话可用的权限和工具。文件与命令由项目电脑处理，任务所需的消息、文件片段和结果会交给运行电脑上的程序及其模型服务。
- **断线**　重连期间可以继续输入。连续六次失败后可点 **重新连接**。离线时已同步内容只读。失去访问权限后，收到变更通知或重连核对时会清除已保存的视图。操作结果暂时无法确认时，请先刷新查看。

## Join a group · 加入群聊

Select a sender’s avatar in group chat to open the corresponding authorized conversation. If only group access is available, use the group reply or device contact option. Returning to the group preserves the draft and reading position.

点击群聊成员头像可打开获准查看的原会话。若只有群聊访问权，可在群内回复或使用设备联系入口。返回群聊时保留草稿和阅读位置。

Open a shared project and choose a session. Opening its group chat for the first time joins the group. If you leave, choose **Rejoin group** to return. Type **@** and choose an available member. A group mention does not grant access to other people's conversations.

打开共享项目并选择会话，首次打开群聊时会加入该群。主动退出后，点 **重新加入群聊** 才会再次进入。输入 **@** 后选择可用成员。即使能在群聊中 @ 助手，也无法打开别人的私聊。

After an upgrade, ask the project owner to select the assistants you can use. The project computer keeps old messages and receipts. Earlier requests to edit an assistant expire, and copied cross-device Agents can no longer start work.

升级后，请项目所有者选择允许协作的助手。项目所属电脑保留历史消息和回执。旧的助手修改申请会失效，跨机复制的助手不能再启动新任务。

Before updating, [check saved conversations](peer/compatibility.md) in **Connected devices → Tool sharing**. 升级前在运行电脑的「已连接设备 → 第三方工具共享」中选择程序，点「检查升级兼容性」。

Check the [build and native connection](releases/5.2.4.md#compatible-main-conversations) on the program computer. Use that client's usual sign-in or API settings. The project can stay private. The project computer handles work approvals.

在运行电脑核对[程序版本和原生模型连接](../integrations/README.zh-CN.md#原生模型连接)，沿用客户端自身的登录或 API 配置。项目可以保持私密。项目电脑负责工作确认。

## Review access on a personal phone · 个人手机审批范围

An unrestricted personal phone can approve local actions requested by a shared tool. A personal phone limited to selected projects can only review those projects. Other computers’ shared projects, direct messages outside those projects and computer-wide permissions are unavailable.

未限定项目的个人手机可以处理共享工具在本机发起的操作确认。限定项目的个人手机仅能查看和审批所选项目，无法接收其他电脑共享的项目、非项目私信或整机授权请求。

OEA includes Codex, Antigravity and Claude Code adapters. DeepSeek Harness and Hermes use [optional adapters](../integrations/README.md#conversation-providers). Only tools that support sharing on the connected computer can be selected. Other tools are marked **Local only**.

OEA 内置 Codex、Antigravity 和 Claude Code 对话插件。DeepSeek Harness 和 Hermes 使用[可选插件](../integrations/README.zh-CN.md)。共享设置只允许选择当前电脑支持共享的工具。其余工具标为 **仅限本机使用**。

## Read conversations without losing your place · 保持阅读位置

In a supported conversation, open **Subagents** in the header or **View subagent** on an activity. The read-only dialog shows available messages and activities. Select an earlier level to return from a nested conversation. Shared conversations expose only content the host has made available. Closing the dialog preserves the original conversation and draft.

在支持的会话中，通过顶栏 **子代理** 或活动上的 **查看子代理** 打开只读弹窗。可查看获准展示的消息和活动，进入下一级后点上方路径返回。共享对话只显示对方电脑允许查看的内容。关闭弹窗后，原对话和草稿保留。

When you scroll up, incoming messages leave your reading position intact. Choose **Jump to latest** to follow new messages again. This interaction follows the [Stream Chat message list](https://getstream.io/chat/docs/sdk/react/component-reference/message-list/virtualizedmessagelist/) and [Virtuoso message list](https://virtuoso.dev/message-list/tutorial/receive-messages/) guidance.

向上翻阅时，新消息不会打断阅读。点 **回到最新** 可继续跟随新消息。这项交互参考了 [Stream Chat 消息列表](https://getstream.io/chat/docs/sdk/react/component-reference/message-list/virtualizedmessagelist/) 和 [Virtuoso 消息列表](https://virtuoso.dev/message-list/tutorial/receive-messages/) 的阅读位置处理方式。

## Continuing a conversation · 接管已有对话

In a shared project, select the session and an existing projected conversation. **Take control** lets you continue the same native thread. The project computer can reclaim it, and the holder can release it. The program must still be shared with the project computer. Only devices allowed to use both this project and this program can see the thread. A third computer needs a direct grant from the program owner. Review [the steps for handoff, Git review and tools](user-guide.md#continue-a-conversation-review-code-and-change-tools).

在共享项目里选择会话和已有投影对话，点 **接管对话** 即可续聊。项目电脑可以收回控制，接管设备也可主动交还。原程序仍须对项目电脑开放。只有同时获准访问项目和使用该程序的设备能看到原对话。第三台电脑须直接获得运行电脑的程序授权。[查看接管、审阅与工具管理操作](user-guide.zh-CN.md#接管对话审阅改动和调整工具)。
