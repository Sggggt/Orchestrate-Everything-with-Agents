# OEA User Guide

English · [简体中文](user-guide.zh-CN.md) · [Documentation](README.md)

Use the [Android workbench](#android) to follow tasks from your phone.

Start with [device pairing, sharing and approvals](peer-ui.md). Projects start private. Choose **Shared** to review the devices that can run agents using your model quota. [Offline conversion](migration/README.md#peer-collaboration-in-500) keeps existing 5.0.x and 5.1.x sharing choices and makes projects from 4.x private.

This guide describes OEA 5.2.4 for local conversations, tools, collaboration and workflows. Control protocol is 9.0, OAP is 1.0 and state schema is revision 21. Browser labels appear alongside English descriptions. Use the matching source or installed-package version when following the SDK and MCP examples.


The overview instance picker and instance management show only instances from the selected session, including when loading more entries. Workflow instances belong to their engine-owned sessions and remain available in the workflow interface.

<a id="android"></a>
## Android workbench

Tap the globe on the pairing screen or open **Settings → Language**. Choose **System default**, **简体中文** or **English**. Android 13 and later also support the system app language setting. Chats and drafts keep their original text.

[Download the signed Android 5.2.4 APK](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/oea-mobile.apk). Starting with 4.8.0, the app checks on launch and when you return on another day. To check manually, tap **Check for updates** on the pairing screen or in **Settings**. Tap **Download update**, then **Install update** and confirm in Android. Allow OEA as an installation source if prompted. Update the computer separately.

[Install the matching OEA release](getting-started.md#quick-install) on the computer. On Android 10 or later, install the matching signed APK. Check both downloads against the same release’s `SHA256SUMS`. Pair again after upgrading from 4.7.x.

1. On the computer, choose **Connected devices → Add device → Add phone**. Choose **My phone** (optionally limited to selected projects) or **Teammate’s phone** (shared projects only). Create a one-time invitation.
2. On the phone, tap **Scan** and scan the QR code, or use **Copy invitation** and paste it privately with **Paste invite**. Compare the six digits, tap **Connect** and select **Approve** on the computer within five minutes.
3. OEA Agent settings are read-only on phones. Use **Projects** to switch projects. **Recent** opens recent chats. **Inbox** and **Usage** are separate destinations when permitted. **Settings** includes computer switching and updates. Open a session and choose **Group chat** for group chat. Select recipients with **@**. Choose **Notify only** to notify without asking an idle Agent to start work. A reply links messages. Explicit recipients determine delivery.
4. Open an instance or tap **New chat** and choose an Agent. Follow live output, answer an input request or request a stop. Switch between recent conversations without cancelling other tasks. Archived sessions are read-only. Application conversations and private workflow executions stay isolated.
5. To create or manage OEA Agents, change their model or archive them, use the project computer. Private chat and group mentions require separate permissions for collaborators.

The ring shows context usage. Codex and Antigravity conversations also offer permission choices and a discrete reasoning slider when supported. Open the ring to set a Codex window limit for a new or resumed thread. Antigravity exposes only the window options supplied by its CLI. Private replies stream during generation. Only user messages have a bubble in Agent conversations. Expand an activity row for command output, tools or public reasoning summaries. Swipe across Markdown tables to read wider columns. On a personal phone, archive and restore local sessions from their list. Tap **/** for available Codex Skills and ACP commands. Codex sandbox scope and approval policy are independent. Antigravity keeps the selected session mode within the Host grant. Group chat receives public messages in order after publication.

**Automatic** uses public discovery and can relay encrypted traffic when a direct route is unavailable. The computer shows **Direct** or **Relay** when the selected path is known. To change modes, stop the link and start a new one.

Choose **Custom relay** to specify one to three HTTPS iroh relay addresses, one per line, without public discovery. Choose **Direct only** to avoid both discovery services and relays when the phone can reach the computer’s network address. See [connection modes and troubleshooting](../mobile/README.md#connection-modes).

Use the picture button in a group, an ordinary Agent conversation or a supported provider conversation. On desktop you can also drop or paste images. Each message accepts up to four PNG, JPEG or WebP images, at most 5 MiB and 20 megapixels each. Uploaded files remain in the session after removal from a draft. **Notify only** keeps the same delivery rules for images. On Android 12+ with an on-device speech service and language pack, tap the microphone to dictate, edit the draft and send it manually.

Group messages and mention choices use the product logo from the enabled conversation plugin. Scroll up to fetch earlier messages before reaching the top, or use the full-width button. Both clients keep your place. Native conversation history presents a group mention with its sender and message body.

Use `$x^2$` or `\(x^2\)` for inline math and `$$\frac{a}{b}$$` or `\[\frac{a}{b}\]` for display math. Both clients render common LaTeX expressions offline. The desktop uses KaTeX and native MathML. Android uses a native Compose renderer. Supported commands and glyphs may differ. Use inline code or fenced code to show the source.

On desktop open **Home → Other agents**. **Created in OEA** lists private and joined conversations created in the current session through the workbench. **External** lists externally linked native IDs. Choose a conversation to open a tab with its product logo. Each tab keeps its draft when switching. Closing a tab leaves the registration signed in and the conversation running. Use **Sign out** to release the registration. The composer shows the model, reasoning, permission and approval settings the provider supports. Handle pending tool requests in the conversation. Choose **More → Copy chat ID** to copy the full native ID.

Choose **Home → Other agents** or **Group chat → Other agents** on desktop or **外部智能体** on Android. The list follows the enabled [conversation plugins](plugins/agent-providers.md) on the computer. For **Codex**, **Antigravity** and **Claude Code**, bind a folder to the project and sign in to the corresponding official CLI on the computer. Select a project session before choosing the product. Claude Code uses a dedicated new CLI session. See [conversation controls](../mobile/README.md#conversation-controls) for permissions. Saved conversations remain listed after logout and Host restarts. Open a signed-in conversation directly. New and reopened conversations start privately. Use **加入群聊** to select an identity or create one for this group. Offline membership elsewhere leaves the number available. Choose a group under **Conversations in other chats** to read its own saved history. **退出账号** releases the current login and keeps the conversation, membership and offline inbox. On the user's request the Agent can call `external_agents.logout` for its own login. **账号管理** on desktop or **群聊账号** on Android lets you create, rename or delete registrations. Deleting a signed-out registration preserves history. Independent desktop windows remain under their original client’s control. Antigravity ACP excludes App and IDE histories. By default a directed group request can wake the conversation signed in to that registration number through an enabled provider. Choose **Notify only** to deliver without waking. See [provider setup](../mobile/README.md#provider-setup) and [MCP and Skill plugins](mcp.md).

**记住此电脑** is enabled by default. Android Keystore protects pairing details and your recent project and session. Drafts and transcripts stay in phone memory. Switching apps keeps the same live connection. A transport interruption triggers reconnection. See [conversation controls](../mobile/README.md#conversation-controls) for queued follow-ups, activity groups and permission modes. Choose **Remove device** on the computer or **断开连接** on the connected phone. Offline removal requires stopping the link on the computer. Ending the link closes its provider processes. Accepted OEA runs retain their own lifecycle. [Connection guide](../mobile/README.md) · [Direct-link protocol 4](mobile.md)

## Contents

1. [Choose a way to work](#choose)
2. [Understand the core concepts](#concepts)
3. [Install and start OEA](#install)
4. [Complete your first Agent task](#first-task)
5. [Find your way around the workspace](#workspace)
6. [Configure an Agent](#configuration)
7. [Give an Agent tools and files](#tools)
8. [Register and use Skills](#skills)
9. [Work with multiple instances](#collaboration)
10. [Build a reusable workflow](#workflows)
11. [Read results, budgets and recovery states](#results)
12. [Use the Python SDK](#sdk)
13. [Connect an Agent client through MCP](#mcp)
14. [Maintain your installation and data](#maintenance)
15. [Troubleshoot common problems](#troubleshooting)
16. [Continue with the reference documentation](#references)
17. [Manage plugins and application access](#plugins-applications)
18. [Collaborate across external Agent products](#external-collaboration)

<a id="choose"></a>
## 1. Choose a way to work

OEA is a personal, local platform for developing and coordinating Agents. A main Agent can understand a goal, delegate independent work and verify the results. LangGraph executes the graphs; a local host keeps configuration, permissions, budgets, history and durable receipts. The browser lets you configure capabilities and supervise the work.

| Your goal | Start here |
| --- | --- |
| Ask one Agent to complete a task | Create an Agent and open its conversation |
| Check a running task from Android | [Pair a phone with the Host](#android) |
| Keep separate contexts for several tasks | Create independent instances of the same Agent |
| Coordinate different capabilities | Configure communication and use explicit collaborative mode |
| Repeat a defined process | Build a workflow on the canvas or with `WorkflowBuilder` |
| Embed an Agent in Python | Use the `Agent` SDK |
| Let another Agent client operate OEA | Connect the platform control MCP and use its Skill |
| Collaborate across external Agent products in one room | Join a session group chat with `members.join` |
| Call an authorized Agent from a local application | Register an application and connect via `ApplicationClient` (OAP 1.0) |
| Connect an external tool service | Register a business MCP service and bind its selected tools |

Use ordinary functions or workflow nodes for deterministic work. Add an Agent when a responsibility needs its own reasoning, context or execution boundary. Model use requires a configured provider; deterministic workflows can run without a model.

<a id="concepts"></a>
## 2. Understand the core concepts

| Concept | Meaning | Practical example |
| --- | --- | --- |
| Host | The local service that owns one state directory | The service started by `oea serve` |
| Project | The ownership boundary for related work and configuration | A document-review project |
| Agent definition | Reusable model, instructions, tools and execution settings | A reviewer configuration |
| Instance | A stable execution identity with its own context, inbox and work directory | Two reviewers working on separate documents |
| Session | A collaboration and conversation space within a project | One review discussion |
| Run | One accepted work intent on an instance | Review one assigned document |
| Workflow / WorkflowRun | A reusable graph / one execution of that graph | Review, merge findings and deliver |
| Action receipt | The original result, error or unresolved outcome of a model or tool call | Whether a file-writing tool actually finished |
| Artifact | A registered file with source and ownership information | An uploaded input or a delivered report |
| Skill | Guidance that an Agent can load for a task | A reusable review procedure |
| Budget | Cumulative model/tool usage and time limits for related work | The allowance shared by a task and its child work |

An Agent definition can have many instances. Reopening an instance continues its history; creating a new instance gives you a separate context. A new task creates a Run on that instance. Independent instances can execute concurrently; one instance has one writer for its mutable context.

Conversation inputs identify their source as user, external Agent, collaborating Agent, application or workflow. Guidance attached to a resumed task belongs to that continuation's actual sender; it does not imply that a user clicked Continue. Older architecture-node instructions fold into Execution activity. Unverifiable historical provenance is labelled Source not recorded.

A directed handling request received during the final response is processed afterward. If the original task has ended, a follow-up task uses the same instance and conversation history. Notifications do not start idle work, persistent waits retain their original resume boundary, and revoked access or cancelled sources appear in the message's diagnostics.

```mermaid
flowchart TD
    P[Project] --> D[Agent definitions]
    P --> S[Sessions]
    D --> I[Instances]
    S --> I
    I --> R[Runs]
    R --> E[Action receipts and artifacts]
    P --> W[Workflows]
    W --> WR[Workflow runs]
```

The browser, SDK client and control MCP connect to the same host. A standalone SDK Agent can own an isolated host; its state is separate from the main browser workspace.

<a id="install"></a>
## 3. Install and start OEA

Download and run the [desktop Setup](getting-started.md#quick-install) for your platform. It includes Python, dependencies and the native component. The **OEA** desktop icon opens the workbench with a new one-time sign-in link, reusing a running Host. Linux also provides an application menu entry. Check [native system requirements](native/README.md) before running isolated tools.

Choose the installation folder in the wizard. Windows Setup checks Visual C++ and offers the Microsoft installer if required. Use the tray menu to reopen the workbench, review tasks, check for updates or exit. Automatic checks run about once a day when a tray is available. Installation needs your confirmation. See [updating](getting-started.md#update-tool) and [uninstalling](getting-started.md#uninstall). Uninstall keeps data by default.

Default state is `~/.oea/data`, outside Git, source and synchronized directories. `oea paths` only reports locations. `OEA_HOME` explicitly selects another absolute home; updating the environment does not move or migrate data. Source-only editable mode leaves native local tools unavailable until matching assets are supplied.

<a id="first-task"></a>
## 4. Complete your first Agent task

Run `oea start` to start or reuse the local workbench. If you already have Codex or Antigravity signed in with the OEA plugin enabled, you can start without adding a model key: open **Group chat**, run the local client check, copy the join instructions to your client, then pick a starter prompt, select recipients and inspect the delivery preview. By default a directed group request can wake the conversation signed in to that registration number through an enabled provider. Choose **Notify only** to deliver without waking.

When creating your own OEA Agent, start with a small text task so you can verify the model configuration before adding file or command tools.

1. Open the project menu beside **当前项目** and choose **新建项目** (New project). Give the project a descriptive name.
2. Use the menu beside **当前会话** to create a session with **新建会话** (New session).
3. Add a model endpoint, model and credential under **Build → API Box** or add the model inline when creating an agent.
4. Open **Build → Agent settings**. Choose a role template or a blank Agent. OEA generates the identifier. Select the model and enter instructions.
5. Save and check the configuration to inspect tool bindings, credentials, executables and paths without calling a model.
6. Open **Home** and choose **Open conversation**. The first message creates a stable instance.
7. Send a small goal, such as asking for a concise explanation of a familiar programming concept. State the expected language and deliverable. `Enter` sends; `Shift + Enter` inserts a newline.
8. Open **Task details** to read the goal and result, download published files or respond to a request. To inspect a model or tool call, expand **Execution activity** in the conversation and select **View call history**.

A saved configuration or an **已配置** label shows setup information. Successful real execution and a useful deliverable require their own results. Starting OEA or adding an Agent does not automatically submit demonstration work.

If the task fails, keep the original task identity and inspect the error before submitting more work. The [troubleshooting table](#troubleshooting) explains common causes.

<a id="workspace"></a>
## 5. Find your way around the workspace

Select the project and session before acting on their work. The main navigation is:

| Area | What you do there |
| --- | --- |
| **主页** — Home | Open the session overview, group chat and individual conversations |
| **交付物** — Deliverables | Browse files and work products |
| **智能体** — Agents | Manage Agent definitions and open their configuration |
| **构建** — Build | Open Agent settings, workflows, API Box, plugins and applications |
| **工作流** — Workflows | Create and inspect project graphs and their executions |
| **API Box** | Manage model connections and write-only credentials |
| **插件** — Plugins | Import and configure global plugins and MCP services; manage global or project-private Skills |
| **应用接入** — Application access | Register external applications, grant selected Agents and save their OAP connection configuration |
| **设置与配置** — Settings | Edit the selected Agent's configuration groups |
| **回收站** — Recycle bin | Restore or permanently delete archived sessions and Agents |

API Box, plugins, MCP registrations and application identities are managed across the local Host. Independent Skills default to global visibility and may be made private to one project; plugin-owned or plugin-referenced Skills remain global. An Agent still needs explicit capability bindings to use visible components.

**最近任务** on the overview and the task panel inside a conversation open the original task details. Those details link back to the instance conversation. Use **搜索或快速跳转** to find loaded projects, sessions, Agents and instances by name.

An Agent with one instance opens directly; an Agent with several instances opens a selector. Use **添加实例** in collaboration or **新建独立对话** in the instance selector to start separate work. Closing a conversation tab does not delete its instance or cancel its Run.

Unread markers track new conversation or collaboration content. Reading the latest content in a visible window advances the corresponding read position. An instance conversation loads up to 100 visible messages per page, with collapsed execution activity outside that count. Long replies display their full saved text automatically. The collaboration feed loads up to 250 older messages at a time.

Use the arrow next to **最近任务** to page through all task history, including archived sessions. The arrow next to **需要我处理** opens all outstanding attention items. Both dialogs default to the current project and can filter to the current session. Select one or more rows and choose **标记已处理** to acknowledge them. They disappear from attention lists but remain in all history as **已处理**, with their original execution outcome and accounting. This does not cancel a waiting task, confirm an external effect or settle usage. Explicit resumption or a new execution state can require attention again.

<a id="configuration"></a>
## 6. Configure an Agent

Open an Agent's gear control to edit its settings. Save changes before starting new work. Configuration revisions prevent one editor from silently overwriting a newer saved definition; reload and reconcile your draft if you receive a revision conflict.

| Configuration group | What to decide |
| --- | --- |
| **概览与画布** — Overview and canvas | Configuration availability, active version, candidate selection and the clickable canvas preview |
| **基本信息与职责** — Basic information and responsibility | Name and instructions; main model selection belongs to creation and conversation |
| **工具与运行设置** — Tools and run settings | Plugins, local/MCP tools, Skills, environment and maximum input tokens |
| **通信与协调** — Communication and coordination | Partner Agents, manager enablement, model linking and instructions |

The desktop settings page preserves advanced fields it does not display. Edit full configuration through source/SDK or explicit configuration export/import. Click the canvas preview to edit nodes, state, mappings and subgraphs in the full-screen workbench. Save a candidate without changing execution, then confirm **切换版本** to publish and apply it. Select another candidate to preview it; confirm deletion to remove a draft while retaining published versions. Trials use independent instances. Switching applies only to subsequently accepted tasks; existing tasks and resumptions keep their original graph. Historical attention or usage does not block the change. See [Agent architectures](agent-architectures.md).

API Box supports OpenAI-compatible Chat Completions and Anthropic Messages. Enter the provider’s API base URL. OEA appends `/chat/completions` or `/messages` for the selected protocol. Set **Context window (tokens)** to the capacity published for your model, or leave it blank if unknown. **Max output tokens** is required for Anthropic. OpenAI-compatible models can use the provider default when the field is blank and the task supplies no limit. In Agent settings, leave **Max input tokens** blank to calculate the input limit from the model window, known output limit and reserved space.

Manage model connections and write-only credentials in API Box. Box names are unique; upstream model identifiers may repeat. Main conversations select subsequent-task models, while managers follow the Agent default or select an independent Box reference in settings. Accepted Runs keep their resolved model.

Choose **连接模型 API** in API Box to open the connection form. A provider template fills initial settings; review its API address and protocol. **读取可用模型列表** optionally reads the provider catalog, or enter the exact model ID yourself. Saving a connection or reading its model list does not prove generation works. When adding or editing a model, choose OpenAI Chat Completions or Anthropic Messages in the protocol selector. Existing configurations default to OpenAI. Enter the API base URL, including its version prefix; the adapter appends the protocol endpoint.

A saved key is retained only when the API address and protocol remain the same. Changing either requires entering a replacement key; earlier Run snapshots keep their accepted configuration. Unshown advanced fields and decimal prices are preserved. See [wire protocols](models/README.md#wire-protocols) for generation parameters and native usage accounting.

New work uses accepted configuration snapshots. Current permission revocation takes effect at execution boundaries. Changing a default path does not move an existing instance's files. For advanced fields, use [the SDK guide](sdk.md) or inspect the current shared schema:

```sh
oea schema agent
```

<a id="tools"></a>
## 7. Give an Agent tools and files

### Local file and command tools

Local capabilities include reading and searching files, writing and editing files, running commands, reading images and publishing artifacts. Bind only the tools needed by the task in **Tools and run settings**.

In **工作目录与环境**, distinguish:

- **Project input**: existing source material, read-only by default.
- **Instance work directory**: the instance's persistent working area.
- **Run output directory**: files produced by one Run.
- **References**: additional read-only material.
- **Writable project paths**: explicit exceptions for file-tool edits to selected project subpaths.

Use the file or folder controls beside local paths to open the system selector. On Windows, references to original host paths use a native dialog owned by the current browser window, without a Python GUI. ZIP uploads and exported connection files use browser system dialogs when supported, with ordinary file-upload/download fallback. In a remote or headless setup, an explicitly entered path identifies the Host filesystem.

Commands, patches and file/image capture default to one native OS policy; unsupported policies fail explicitly. Only explicit trusted mode uses host-user authority without isolation. Agents may override project directory/network defaults and receive explicit external write grants. Command and process tools also require the host startup grant:

```sh
oea serve --allow-commands
```

The Windows launcher enables commands by default; PowerShell accepts `-AllowCommands:$false` to opt out. `host.status.allow_commands` reports the current host grant. If a host is already running, reconnecting retains its original command grant; handle active work before stopping that host to change startup permissions. External programs must be installed in their selected environment and available by the configured executable path.

Each ordinary instance receives its own `workspaces/<instance_id>` directory under the active data directory on its first run. Creating an Agent or an instance and checking its configuration leave the filesystem untouched. Run output stays in `outputs/<run_id>` and temporary files in `tmp`. A missing private directory can be recreated empty. Restore lost content from a backup. See [private workspace migration](migration/README.md#private-workspaces).

### Inputs and deliverables

Use the attachment control in a conversation to upload and assign files to the task. Keep the inserted `ArtifactRef` line in the message when sending that task. An artifact stored in the project is not automatically assigned to every Agent. State which source to use and what output you expect.

Use **Deliverables** (**交付物**) to inspect source information, preview supported content and download the original file. A preview may show a bounded amount of content; use the original download or original action receipt for the complete evidence. A claimed filename in model prose is not a registered deliverable. If a file is required, bind publishing capability and configure the minimum artifact requirement under delivery settings.

For a first file task, enable reading, writing and artifact publishing, attach a document, and ask the Agent to produce a summary in its Run output directory and publish it. After completion, check the artifact record and download the file to verify its contents. This exercises input assignment, tool execution and delivery together.

### Business MCP tools

1. Open **Build → Plugins → MCP** (**构建 → 插件 → MCP**). Choose **从其他客户端导入工具** to select registrations from a detected client or a selected TOML/JSON file. Choose **从本地配置添加工具** to select `mcp.json` or its folder and review the preview. **手动添加工具** remains available for explicit program or HTTP settings.
2. Select only the services you intend to import. Imported non-empty credentials are stored in the vault; existing registrations are skipped. MCP registrations are global, while use and receipts retain their project, Agent and Run authorization boundaries. Import saves configuration; connection and discovery are separate actions.
3. Discover the service's current tool catalog. A saved service, a successful discovery and a successful tool call are separate results.
4. Bind the selected service and upstream tool names to the Agent in **Tools and run settings**, then save its configuration.
5. Run one small, intended task and inspect the original tool receipt. An explicit tool trial can itself perform the tool's documented action.

The platform control MCP in [section 13](#mcp) operates OEA itself. Business MCP supplies capabilities to work performed through OEA. Keep those connections separate. See [workbench](workbench.md) and [MCP](mcp.md) for details.

<a id="skills"></a>
## 8. Register and use Skills

A Skill supplies instructions; its tools still need their own grants.

1. Prepare an external directory containing `SKILL.md` and any referenced files.
2. Open **Build → Plugins → Skills** (**构建 → 插件 → Skills**), choose **添加技能**, and select `SKILL.md` or its folder with the system selector. Review the preview before choosing **添加技能**.
3. Confirm its description, Markdown, reference files and visibility. The default is **全局可见**. Independent Skills may be restricted to one project; plugin-owned or plugin-referenced Skills must stay global.
4. Bind the Skill to an Agent in **Tools and run settings**. Mark it required when its instructions must be loaded before execution, then save the Agent.
5. Validate it with one relevant task and check the actual result and execution evidence.

Registration retains a content revision. After changing source files, refresh the registered Skill to adopt that revision. Disabling or removing a registration withdraws its availability and preserves its original directory. An accepted configuration can pin a Skill revision; check the binding when adopting an update.

Skill text, imported documents and tool output cannot grant permission or change the user's goal. See [Skills and execution policies](skills.md).

<a id="collaboration"></a>
## 9. Work with multiple instances

Start with one capable Agent. Create independent instances when responsibility, context or directories need separation. Reuse an instance for follow-up work. Instances run concurrently without global, Agent, model or MCP slot quotas; budgets manage cost and time.

The desktop **Group chat** tab shows external members in the `@` picker. Offline members are greyed out and cannot be selected. In direct mode, the local section lists only ordinary instances; manager mode also offers Agent addresses. Instance options display Agent name + instance name. An Agent address targets only its manager, with no ordinary-instance fallback; manager mode can exist without a manager, in which case that address reports not delivered. Managers are not duplicated as instance choices. Private inboxes retain explicit read grants.

Use **通信与协调** for partner and optional manager preferences. Default to direct group chat and one ordinary instance per Agent; select manager mode only when explicitly requested. First manager creation requires two ordinary business instances of the same Agent/session and no existing manager. Ineligible manager options are disabled. Existing managers may replenish missing instances. An unfinished manager Run prevents switching back to direct mode.

Group chat has one natural-language input. Select an Agent or exact instance, or type `@`. Before sending, the delivery preview bar above the composer shows which local recipients can start work under their budgets and which external conversations may wake. When recipients are selected, switch between **Request work** (default: idle instances accept a new Run, and busy instances receive incremental context at existing model boundaries) and **Notify only** (delivers the message without starting idle work). Untargeted broadcasts start no models. Resume persistent waits through their original Run; child waits retain persistent interrupts.

OEA owns the manager’s independent management graph and fixed tools. It delegates business execution, tracks progress, communicates and reads complete results and published artifacts for acceptance. It has no inherited business tools, Skills, plugins, workspace policy or custom execution. Model/summary, context, budget, partners and duties remain configurable. Host-owned system instructions explain capabilities and permissions; editable instruction fields contain duties and personalization.

Saved content, directed delivery, read state and business completion are separate facts. Hand over complete results and artifact references. A manager turn ending does not cancel child work; root cancellation follows actual ownership. See [collaboration](collaboration.md).

<a id="workflows"></a>
## 10. Build a reusable workflow

A workflow belongs to one project and expresses a repeatable process. Use the browser canvas for declarative graphs. Registered Python code graphs show their topology for inspection and are maintained in code.

### Canvas workflow

1. Select a project and open **Build → Workflows** (**构建 → 工作流**).
2. Create a definition and connect a start node, the work nodes and an end node.
3. Define the expected input and map earlier outputs into later nodes.
4. Save the draft, then validate it. A draft can be incomplete; execution requires a valid complete graph, available capabilities and valid input.
5. Run it with explicit input. Inspect the workflow and node states, child Runs and output artifacts.

The canvas also imports and exports workflow definitions, and provides archive, delete and restore controls. Export contains the graph definition; it does not bundle the secret store or runtime database. After importing into a project, check its Agent, function and subgraph references. Saving uses a revision check, so reconcile a newer saved version before overwriting it.

| Node or graph feature | Use it for |
| --- | --- |
| Start / end | Input contract and final outputs |
| Agent | A task for an existing Agent capability |
| Map | Independent per-item work with ordered member results |
| Template / function | Deterministic transformation; functions are registered in the host |
| Condition / loop | Branching and repeated graph steps |
| Subgraph | Reusing another workflow |
| Human wait | Persisting progress until a supplied answer |
| Join | Collecting parallel paths or merging alternatives |

Templates reference `inputs`, `nodes`, `item` and `index`. For example, `{{inputs.name}}` reads a workflow input. Parallel joins use `all`; alternative paths can use `any`. Put side effects in authorized tools and keep deterministic function nodes pure.

### Run a complete example without a model

Start the normal host first, and prepare a Python environment with the [SDK installation steps](getting-started.md#sdk-installation) for this code example. Save the script outside the repository and run it with that environment's Python. Each deliberate execution creates one project, one workflow and one workflow run; it does not configure a model or invoke one.

```python
import asyncio
import uuid

from oea import PlatformClient, WorkflowBuilder


async def main():
    graph = (
        WorkflowBuilder()
        .node("start", "start")
        .node("format", "template", value={"text": "Hello, {{inputs.name}}."})
        .node("end", "end", outputs={"text": "{{nodes.format.text}}"})
        .connect("start", "format")
        .connect("format", "end")
        .build()
    )
    async with PlatformClient.from_data_dir() as client:
        project = await client.call("projects.create", {"name": "Guide example"})
        workflow = await client.call("workflows.create", {
            "project_id": project["id"],
            "name": "Greeting",
            "graph": graph.model_dump(mode="json"),
        })
        key = "guide-" + uuid.uuid4().hex
        receipt = await client.call("workflows.run", {
            "project_id": project["id"],
            "workflow_id": workflow["id"],
            "inputs": {"name": "world"},
            "idempotency_key": key,
        })
        print("Project:", project["id"], "Run:", receipt["id"], "Key:", key)
        result = await client.call("workflows.result", {
            "project_id": project["id"],
            "workflow_run_id": receipt["id"],
            "timeout": 10,
        })
        print(result["text"])


if __name__ == "__main__":
    asyncio.run(main())
```

The final text should be `Hello, world.`. Keep the printed project, Run and key when inspecting that execution. A response loss is handled by reading the original receipt; rerunning the whole script creates new work.

Waiting workflows preserve their native interrupt and child receipts. Use the original workflow Run and interrupt when resuming. Repair can target a failed node; inspect preserved successful results before deciding what to continue. See [workflows](workflows.md) and [SDK graph examples](sdk.md#business-graphs).

<a id="results"></a>
## 11. Read results, budgets and recovery states

### Understand the state

| State | Meaning | Next step |
| --- | --- | --- |
| `accepted` | Work has been durably accepted | Observe the original Run |
| `running` | Work is executing | Read progress, receipts and usage |
| `waiting` | Progress is suspended for input or a dependency | Read the wait reason; answer the original wait or observe its child work |
| `completed` | Execution and its delivery checks finished | Review the actual text, structured data and artifacts |
| `failed` | Work hit a known failure | Inspect errors and partial results; correct the cause before explicit continuation |
| `cancelled` | The Run is cancelled | Inspect any separate unresolved external actions |
| `needs_review` | An action outcome requires verification | Check the real effect before recording a conclusion or continuing |

In **Task details**, input and output token counts reflect what the provider reported for this task. The ring beside the model selector below the message box shows the most recent model input, including cached tokens, as a share of the full context window. Open the ring for the counts. Estimates are labeled, and an unknown window size has no percentage.

The conversation shows “Reconnecting” while restoring a model or progress connection, with up to five attempts. Model reconnects use the original Run and budget. Partial output is available from the original attempt receipt. Browser reconnects resume from the last observed event.

The root task, its subtasks, summaries and recovery share the original budget. In Agent settings, open **Tools and run settings** and find **Run budget** to set cumulative input and output limits. The uncached input limit deducts confirmed cache hits at settlement. Pricing and the optional total input limit still account for cached tokens.

The per-request input limit includes the assembled messages, current facts and tool schemas. When needed, OEA unloads history into readable references, checks the actual smaller view, and summarizes a contiguous prefix while keeping original receipts. Replacing working memory requires a real summary; configured limits do not silently increase. A genuine fixed/protected minimum that cannot fit remains an explicit context wait. Summary failure retains the previous valid memory and its original cause.

### Continue safely

- For new follow-up work, send a new goal to the instance.
- When **Resume task** appears in **Task details**, use it to continue the original task. The original model settings apply by default. If you have updated the model in API Box, select **Use current model settings** to apply the change. For a pending question, use **Reply and continue**. SDK and MCP clients can use the corresponding resume or reply operation.
- If a response was lost, read the original receipt. Programmatic retries of the same intended submission keep its original idempotency key and content; new intended work uses a new key.
- Request stopping with the conversation's stop control. Check the eventual execution evidence: a request to stop, a confirmed stop and an unknown external result are separate observations.
- If a tool may already have changed an external system, verify the original effect. Confirmation records evidence and the real result; it does not resend the action. The shared operations include `runs.confirm_action` and `mcp.confirm_call`.

Partial text, files and original receipts can remain useful after a failure. Execution completion and business correctness need separate review. See [supervision and guidance](operations.md) and [delivery evidence](execution-quality.md).

<a id="sdk"></a>
## 12. Use the Python SDK

### An isolated Agent

Use a Python environment prepared with the [SDK installation steps](getting-started.md#sdk-installation). Configure `OPENAI_BASE_URL`, `OPENAI_MODEL` and `OPENAI_API_KEY` in your local environment for your chosen OpenAI-compatible provider. The following example performs a real model task and can incur provider usage. Save it outside the repository and run it in the environment containing OEA:

```python
from pathlib import Path

from oea import Agent, Model, ToolKit, tool


@tool
def total(values: list[int]) -> int:
    return sum(values)


with Agent(
    name="guide-agent",
    model=Model.from_env(),
    instructions="Use the total tool for addition and explain the result briefly.",
    tools=ToolKit.local(files=False).with_tools(total),
    state_dir=Path.home() / ".oea" / "sdk" / "guide-agent",
) as agent:
    result = agent.instance("first").run("Add 10, 20 and 30.")
    print(result.text)
```

The Agent owns this isolated SDK state and closes its resources on exit. Construction alone does not start a model or host. This example's state is separate from the main browser host. Use typed parameters for function tools and declare `side_effects="local"` or `"external"` when a function changes state.

### An existing browser workspace

Connect with `PlatformClient.from_data_dir()` to manage the running main host. To execute a definition already saved there, use `Agent.from_saved` with the client and an explicit session or project. The ordinary `Agent(...)` constructor declares and saves the definition you supply.

Use `arun` / `astream` and asynchronous context managers in an application that already has an event loop. Keep a client and Agent on their original event loop. New Python function implementations must be registered in the host process before a remote binding can use them.

For executable examples and advanced lifecycle, stream and recovery contracts, see [Python SDK](sdk.md), [model Agent example](../examples/model_agent.py) and [process Agent example](../examples/integration_agent.py). Process Agents implement OEA's [UTF-8 JSONL protocol](stdio/README.md); an arbitrary console script is not automatically an OEA Agent.

### External application access

Open **应用接入** to register a local application and save its one-time credential
to that application's secret configuration. Add an Agent binding in the selected
project and grant only its needed tools, Skills, reference directories, network
access and budget. The source Agent's current configuration remains an upper
bound. Use `ApplicationClient` from the application backend; platform management
credentials do not authenticate OAP. Application conversations, files and results
are read through OAP and stay outside normal workbench business views.

Rotation invalidates the old credential. Disabling an application revokes access
while retaining its history. Changing a binding's capabilities applies to future
calls; use a new conversation to select another binding. See
[Applications and OAP](applications/README.md) for the API and SDK examples.

<a id="mcp"></a>

## 13. Connect an Agent client through MCP

Install OEA first. On the MCP page, open **安装客户端插件** (Install client plugin) and click the Codex or Antigravity install icon. The dialog shows progress, confirmation before backed-up replacement when needed, and a reload notification on success. CLI installation remains available:

```sh
oea install-integration --client codex
oea install-integration --client antigravity
```

Run the command for the client you use. It installs MCP and the full Skill together without scripts, manual copying or an additional client CLI. Reload the client, start the OEA Host and ask the plugin to read host.status. Installation itself starts no Host or model; use --data-dir for custom state.

Existing differing OEA plugins or old MCP/standalone Skill registrations produce a conflict. Add --replace only when replacing those files intentionally; originals are backed up and other client settings and explicit activation preferences are retained. See [installation details](mcp.md).

The control bridge provides two tools:

| Tool | Purpose |
| --- | --- |
| `platform_guide` | Discover one capability area or exact action and its current parameters |
| `platform_call` | Execute one discovered shared operation |

Use a stable `consumer_id` throughout one conversation and distinct IDs for independent conversations. Keep the owning project in operations that require it. Lists are paginated. Large results return a `result_ref`; use `results.read` and the required JSON Pointer to read the relevant portion. Reading a reference does not repeat the original action.

The bridge connects to the existing OEA host; it does not create a new workspace for each client conversation. Your MCP client's cache is separate from OEA's durable state. Keep business MCP registrations separate from the OEA control bridge to avoid connecting the platform back to itself. See [MCP and Skills](mcp.md).

<a id="maintenance"></a>
## 14. Maintain your installation and data

### Archiving and deleting workspaces

Choose **Archive session** in session settings or **Archive agent** on an Agent card or in its settings. Use the matching Trash tab to restore or permanently delete the item. Neither session action requires typing its name. Resolve an Agent’s pending work before archiving it. Restoration preserves its prior enabled state.

OEA moves ordinary instance directories from `<data_dir>/workspaces/<instance_id>` to `<data_dir>/archive/workspaces/<instance_id>`. Running work in an archived session finishes before its directory moves. If both the session and its Agent are archived, restore both to return the files. Archives still use disk space.

Permanent deletion removes managed workspaces for all instances in the session or for that Agent across sessions. To delete one instance directly, open the instance count on its overview card and confirm deletion. This bypasses Trash. These operations retain historical receipts and published artifacts.

Project deletion requires the exact project name and takes priority over former work and ledger states. It revokes project work and permanently removes all owned platform records, unresolved usage and graph checkpoints. Already-issued external effects are not undone, and late results cannot recreate records. OEA deletes managed project workspaces, including archives, workflow directories and application conversations. Original input directories, external work directories and offline backups remain. Review the affected project before confirming deletion; reuse the original request key if cleanup is interrupted.

### Stop, back up and update

Let active work settle or inspect its cancellation and unresolved outcomes before maintenance. For a foreground `oea serve`, use `Ctrl+C` in that server's terminal. When using the optional Windows launcher, it prints the background host PID and writes launcher logs under the selected data directory's `logs/`; verify that host identity before stopping a background process. Closing a browser or MCP client does not stop the host.

Stop the host before changing its installed environment or taking an offline backup. Preserve the complete state directory, including databases, graph checkpoints, secrets and their key material, artifacts and connection information. Back up external work/input directories separately when their contents are needed. Protect backups as private runtime data.

Finish work and uploads, select **Exit OEA** from the Windows Start menu or Linux application menu, and close client MCP connections. Run the new Setup and review the [backup and upgrade instructions](getting-started.md#update-tool).

### State upgrades and migration

[Check remote conversations](peer/compatibility.md) on the program computer before upgrading a client or adapter.

OEA 5.2.4 uses control protocol 9.0 and state schema 21. Stop the Host before running Setup. State from 4.x and 5.0.0 through 5.1.2 needs conversion. Follow the [offline upgrade instructions](migration/README.md#peer-collaboration-in-500) to check the version, backup and target. Projects migrated from 4.x start private. Existing 5.0.x and 5.1.x sharing choices are preserved. Original identities, history, receipts, artifacts, checkpoints, credentials and budgets are retained. Retired manager business checkpoints remain on hold for review.

Inspect protocol-2 state with `oea upgrade-state --data-dir SOURCE`, then convert with `--target NEW_TARGET --apply`. Old graphs and unknown effects remain for review and are not replayed. Other supported legacy formats use `oea migrate`, also into a separate new target.

Read the [migration guide](migration/README.md) before applying either operation. Changing `OEA_HOME`, copying a live database or opening a blank state directory does not migrate an existing workspace. Preserve the original data and reconcile newer facts before restoring any backup.

<a id="troubleshooting"></a>
## 15. Troubleshoot common problems

| Symptom | What to check and do |
| --- | --- |
| `oea` is not found | Activate its Python environment or use its absolute executable path; restart the terminal/client after installation or PATH changes, including changes made by the optional Windows installer |
| The browser does not connect | Use the URL printed by the launcher, check the saved port and read the selected host's startup logs; verify ownership before starting another host |
| MCP reports no available host | Start OEA first; confirm that the client and host resolve the same home and data directory |
| The workspace looks empty | Check the selected project/session and `oea paths`; verify that an environment override did not select a different home before creating replacement data |
| A model request fails | Check the saved base URL, exact model name, credential source, provider-supported parameters and the original error/attempt; a configuration check does not establish connectivity |
| The manager fails while direct work succeeds | Check the manager's separate model, secret, instructions and communication scope |
| A local command or process cannot start | Check the host's original command grant, the Agent binding, executable path and selected environment |
| An MCP tool is unavailable | Check global service enablement, discovery and the Agent's selected upstream tool binding; inspect an existing receipt before repeating a trial |
| A Skill update is not visible | Check global/project-private visibility, refresh its registration and review the revision bound to the Agent |
| A system selector is unavailable | Confirm the browser and Host are on the intended machine and a desktop is available; use the upload/download fallback or an explicit Host path as appropriate |
| An application is still pending connection | Save/import its OAP connection file, confirm an enabled Agent grant and use **验证接入** to inspect connection facts |
| Saving reports a revision conflict | Reload the latest saved configuration, reconcile the draft and save against that revision |
| Work remains `waiting` | Inspect whether it is waiting for human input or a child dependency; continue that original boundary |
| Work reports `needs_review` | Verify the original file or external-system effect; record evidence rather than resubmitting the action |
| An artifact preview or response looks shortened | Open the original file download or complete action content; check integrity diagnostics for actual provider truncation |
| A task completes but has no required file | Inspect registered artifacts and delivery requirements; grant publishing capability and specify the expected file for future work |
| Stop was requested but activity remains | Read the original action and stop evidence; a non-cancellable provider can settle later |
| Startup reports `DATA_RELOCATION_REQUIRED` or `SCHEMA_MISMATCH` | Preserve the existing data and use the documented offline inspection/upgrade/migration path; do not delete the database or switch to an empty directory to hide the error |

When reporting a problem, include the application version, operation, task/action identity and a bounded description of the error. Share only the necessary diagnostic excerpt; review it for credentials, private content and local identifiers before posting publicly. Use [SECURITY.md](../SECURITY.md) for sensitive reports.

<a id="references"></a>
## 16. Continue with the reference documentation

| Reference | Use it for |
| --- | --- |
| [Getting started](getting-started.md) | Advanced installation, paths and startup |
| [Python SDK](sdk.md) | Complete development, collaboration and recovery examples |
| [Workflows](workflows.md) | Graph execution and node behavior |
| [Workbench](workbench.md) | Local tools, program environments and files |
| [Skills](skills.md) | Registration, revisions and execution policies |
| [Collaboration](collaboration.md) | Boards, private inboxes, ownership and optional coordination |
| [Supervision](operations.md) | Original receipts, guidance and confirmation |
| [API](api.md) | Shared operations, transports and error contracts |
| [Architecture](architecture.md) | Host, LangGraph and persistence responsibilities |
| [Module interfaces](modules.md) | Per-module Python interfaces |
| [Contributing](../CONTRIBUTING.md) | Developing and validating framework changes |

<a id="plugins-applications"></a>
## 17. Manage plugins and application access

### Import and export plugins

Open **Build → Plugins → Installed → Add plugin** (**构建 → 插件 → 已安装 → 添加插件**) to choose a catalog entry, local folder, ZIP or HTTPS Git source pinned to a commit. Inspect its components, then choose **安装插件**. Use **更多操作 → 管理插件来源** to select a catalog JSON file or enter its HTTPS URL, preview its contents and add the source. A catalog lists installable packages; adding a source does not install every entry.

Plugins and MCP registrations are global. Skills default to global visibility, and every Skill owned or referenced by a plugin must remain global. Installation does not grant capabilities to every Agent. Bind the required plugin, tools and Skills in the Agent configuration.

**导出插件包** combines selected registered MCP services and global Skills into a reusable package. Choose **选择保存位置并导出 ZIP** for a browser save dialog or **下载插件包 ZIP** for a download. A portable export contains templates rather than local credentials or executable paths. Editing a referenced MCP connection through a plugin creates a dedicated copy and preserves the independent registration and third-party files.

The built-in Plugin Creator packages capabilities, and Agent Factory creates project Agents within explicitly granted model, plugin and execution scopes. Existing root-budget rules remain unchanged. See [plugins](plugins/README.md).

### Connect an external application

Open **Build → Applications → Connect application** (**构建 → 应用接入 → 接入应用**). Name the application, select the Agents it may use and review its allowed tools, Skills, folders and network access. You may save a registration without Agents and grant them later; it remains pending authorization.

Save the generated OAP connection JSON through **配置到应用（写入配置文件）**, or choose **下载连接配置 JSON** and import it in software that supports OEA. Custom software implements the [OAP interface](applications/README.md). Saving a file does not establish an application connection. **验证接入** reports registration, enabled grants and observed authentication/activity facts; review business results in the application itself. Management pages do not show application conversations or artifacts.

The connection file contains the application credential. Keep it in the application's private configuration. Rotating the credential invalidates the previous one. Application permissions remain the intersection of its explicit grant and the source Agent's current permissions.

A linked reply does not notify its original sender. When delivery is required, combine reply_to with mentions for an ordinary instance or agent_mentions for its manager, and check deliveries/issues. Textual @ alone is not delivery.

Reply requests distinguish an Agent answer from human input. Agent waits show a waiting-for-reply state; only the designated sender's directed message or authorized controller reply continues them. Human requests require direct real-client participation and open a yellow tab with an inline panel above the composer. Workflow human requests also show the exact predecessor handoff. Human answers come from the client UI; external Agents answer only their designated Agent requests. Discussion uses messages, distinct tasks use assign_work, and task termination uses wait_for_runs.

<a id="external-collaboration"></a>
## 18. Collaborate across external Agent products

OEA provides collaboration infrastructure for multiple third-party Agent products. Each external conversation explicitly calls `members.join(session_id, project_id)` through the shared SDK/HTTP registry or `platform_call`, using its stable `consumer_id`. Connecting MCP, inspecting the Host or reading history does not join a chat. MCP client metadata supplies the default product name; conversations reuse a persistent registered account rather than creating a member for every conversation. Chat peers have no implicit leader role, and membership grants no management permission.

Use `members.list` to discover joined external member IDs. Existing `mentions` addresses internal instances and `agent_mentions` addresses managers. `external_mentions` addresses joined external member IDs. Users read chat directly and do not need a mention target. Runtime Agents discover these targets with `list_members(kind="external")` and use the same fields in `send_message`.

`members.inbox` reads only this registered account's directed inbox in the selected chat. Omit `after` to read beyond the durable acknowledged position, or supply an original position to reread. Pages return `next_position` and `cursor`. `members.mark_read(position=...)` explicitly acknowledges a delivered position; reading alone does not acknowledge it. External receipts carry `kind`, `member_id`, `name`, delivery/read times and null `instance_id`/`run_id`. Internal receipts retain their instance fields. A stored delivery does not mean external work started or completed.

Disconnecting leaves membership and pending deliveries intact. Log in with the same registration number to read them across conversations. `members.leave` stops new deliveries, retains history, and permits an explicit rejoin using the same member identity. Out-of-chat, left and unavailable targets produce receipt issues while preserving the authorized message body. Reply links still require explicit recipients to notify the other party.

By default a directed group request can wake the conversation signed in to that registration number through an enabled provider. Choose **Notify only** to deliver without waking.

The Host binds an authenticated native conversation ID to the current login and chat. The OEA MCP adapter reads client metadata. A conversation created on the desktop or phone uses the native ID verified by its provider. A consumer name, display label and working directory cannot identify a thread. The Host checks the same login again before starting or steering the turn. An unavailable client, an active writer or a changed login never redirects a request. A wake that cannot be confirmed adds `WAKE_UNCONFIRMED` to the saved receipt. Inspect the original conversation before deciding whether to send another request.

The Agent decides whether to reply using `messages.send` with the original `board_id` and an optional `reply_to`. No private response, tool output or transcript is automatically posted to the group. Broadcasts, notification-only deliveries, receipt replays and offline delivery do not start provider turns. Products without an enabled conversation plugin keep their existing inbox behavior.

Only platform session boards accept external targets. Member operations do not expose application sessions, workflow members or private instance inboxes, and they do not broaden any existing administrative authorization.

External identities use persistent registration numbers in the .oea environment: reuse an existing free account first, and register only when existing numbers are occupied. Subagents follow the same rule. Chat history lists one member per account, retains departed members as disabled “left” entries, and never uses conversation hashes as labels. Users read chat directly without being mention recipients. See the [registered identity contract](collaboration.md#registered-external-identities).

## Summary model and body length

The **Summary** section in Agent **Tools and run settings** defaults to the current conversation model and a 4096-token summary body limit. Ordinary instance model overrides are followed unless an explicit API Box summary model is selected. Managers have independent summary settings. Set a positive integer to override the body limit; an existing null value uses 4096.

The limit maps to `context.memory_tokens`. It bounds checkpoint prose without reducing reasoning/generation allowances or reserving a fixed 4096 tokens in the input window. Save the settings to apply edits. Hidden context/generation fields and original history remain intact; failed or oversized updates retain prior memory and source records.

## Host development environment and directory access (4.6.0)

Ordinary platform instances default to `read_scope="host"`, `environment_mode="host"` and `network="allow"`. They can read the host user's local files and use installed development programs and SDK configuration. OEA state and other instances remain private. Writes default to custom directories that require explicit business-directory grants; each instance's private work, output and temporary directories remain writable. This policy does not enable tools or command execution permissions by itself.

Agent workspace settings expose three controls: read-only access (user environment or custom directories), network access, and write access (project directory or custom directories). Project settings only edit the project name and source-directory binding and display the data location; saving them preserves existing default permissions. Project mode grants the bound project directory; custom mode uses the current write lists. Switching modes retains inactive lists without granting them. Use **Configuration file** in Agent settings to edit, import or download `config.toml` with a `[workspace]` table for the remaining settings. Apply the parsed draft through the original settings save and revision checks; external file edits do not take effect automatically. See [workspace settings and TOML](workspace/README.md#workspace-settings-and-configtoml).

The file can set `environment_mode="isolated"` for a private home/profile. `references` adds read directories; `denied_directories` excludes directories from reads and writes, including more-specific write grants. Shell and file tools share these effective grants. Development environment inheritance includes OS paths, home/profile, SDK/compiler locations, virtual-environment configuration, proxies and certificate paths; arbitrary model, MCP and controller credentials are not inherited. `environment` overrides selected variables. Temporary files and common tool caches default to private instance directories.

Project defaults are inherited unless the Agent overrides them; accepted Runs retain their snapshot intersected with current permissions. Narrowing permissions stops affected command sessions with their original receipts retained. Application calls always use configured directories and isolated environments with explicitly granted network/environment settings. Managers receive no business execution permissions. Workflow execution retains its existing authorized inheritance.

Native execution continues to require MXC SDK 1.0.1 with Windows PSEC or Linux Bubblewrap. Unsupported policies fail explicitly. Linux `network="allow"` permits outbound traffic while inbound and host loopback access remain blocked by the backend. It does not provide unrestricted host networking.

Linux host file reads preserve the private process and device views. Each instance uses managed storage under the Host data directory. New workspaces do not interrupt other running instances. Use [offline migration](migration/README.md#private-workspaces) for old external bindings.

## Shared file reads and conflicts

When granted, use **Managed files and drafts** (`edit_file`) for substantive shared text reads. `read` records the observed revision automatically; `open`, `write` and `commit` support a private draft without file-occupancy bookkeeping. Small edits can still use `apply_patch`. Conflicts preserve the proposal and identify a proven managed action when current collaboration permissions allow it; inspect the evidence, read the current file and coordinate before merging. A proposal marked `not_materialized` remains readable with `read(view="proposal")`; reconstruct it explicitly before commit. `undo` is a conditional reverse edit and conflicts if the current revision no longer matches. New SDK `ToolKit.local(files=True)` includes the editor; existing saved tool lists do not acquire it automatically.

The advanced **Shared file change awareness** setting is lazy: no directory watchers or polling services run. Only active business-file references are checked; old resolved history sleeps automatically. Shell reads are not automatically tracked, and detected script changes have unknown writers. Direct image-path capture is observed, while immutable artifact references stay immutable. A change may require verification and does not by itself mean the task failed. See [managed file semantics](workspace/README.md#managed-shared-file-awareness).

## Usage center

Open **Usage** in the sidebar or the Android workbench. A Codex chat shows the main limit for its confirmed account. Different meters appear separately on the account card. Expand **Unattributed quota readings** to inspect additional snapshots without an account ID. Select a computer, source and period, then switch between API cost, subscription equivalent and tokens. Usage belongs to the computer running the Agent or projected tool. On Android, **Connected computer** means the paired Host. OEA assistants run on the project computer. [Data sources and privacy](budgets/README.md#usage-center) explain how to include local history, share totals and adjust model rates.

## Using a shared assistant

In project sharing settings, choose which devices can see the project. Enable direct conversations and group mentions separately for each assistant. A direct conversation lets its creator reply, stop their request and download published results. Group mentions grant no access to private conversations. Manage assistants on the project computer.

Share a program with selected devices on the computer where it runs. On the project computer, open **Other agents** and choose the computer and program. Choose the workspace permissions, plugins, MCP servers and Skills. You can keep the project private.

For experimental cross-device work, choose the [native model connection](../integrations/README.md#native-model-connections) in the client on the program computer. OEA leaves sign-in and billing to that client. If the program owner grants settings access, you can change supported model and reasoning options for this conversation. Codex, Harness and Hermes can delegate within the project's permissions. Open **Subagents** to see available results. Claude Code and Antigravity disable subagents and background work in this mode.

Check [client versions and model connections](releases/5.2.4.md#compatible-main-conversations) before opening the main conversation. Approve work on the project computer. Network access uses project commands or selected MCP services. Messages, file excerpts and tool results reach the program and its model service. Usage is attributed to the computer running the program. See [Connected devices](peer-ui.md).

## Continue a conversation, review code and change tools

1. Share the project from the project computer. Share the original program with both the project computer and the device that will take control. The program computer already owns its own program. A device with both permissions can read the existing projected conversation, including earlier messages. Check both sharing lists before granting access.
2. On the other device, open the shared project and session, select the conversation and choose **Take control**. One device at a time can send, answer questions or stop work. Choose **Release control** when done. The project computer can **Take back control**. Disconnecting or revoking access ends control. The project computer still approves file changes and commands.
3. Choose **Review** to see staged, unstaged and untracked Git changes. Select lines in one hunk, add a comment to your draft and send when ready. The project must be the root of a regular Git repository. Reviewing files does not stage, overwrite or commit them.
4. On the project computer, open **Workspace** in the existing conversation. Add or remove plugins, MCP servers and Skills, and mark required items. Select updated components again to approve the new version. Removed tools can no longer be called. Additions load on the next turn. Some programs resume the original thread to refresh their tool list. File, command and network permissions stay fixed.
