<p align="center">
  <img src="src/oea/web/static/mark.svg" width="88" height="88" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center">
  <strong>One local workbench for every Agent you use, share, or build.</strong>
</p>

<p align="center">
  English · <a href="README.zh-CN.md">简体中文</a> · <a href="docs/user-guide.md">User Guide</a> · <a href="docs/getting-started.md">Quick Start</a> · <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.2.4">Releases (v5.2.4)</a> · <a href="docs/README.md">Docs</a>
</p>

<p align="center">
  <sub>
    <strong>MIT License</strong> · <strong>Local-First</strong> (<code>127.0.0.1</code> + SQLite) · <strong>Python included</strong> · <strong>Windows x64 &amp; Linux x64</strong> · <strong>Android 10+</strong> companion · <em>macOS native sandbox not yet supported</em>
  </sub>
</p>

---

**Orchestrate Everything with Agents (`OEA`)** is an open, local-first workbench and collaboration layer for AI Agents.

Your project is on a laptop. Codex is signed in on a workstation. A teammate wants your code reviewer to check a patch. OEA lets you choose where the work happens and who can reach each assistant.

- **One desk for every Agent** — Run Codex, Claude Code, Antigravity, DeepSeek Harness, Hermes Agent, native OS-sandboxed OEA Agents, or your own custom product side by side in browser-style tabs. Start privately with zero group setup, or click **Join group** when a task needs teamwork.
- **Remote work (experimental)** — Borrow a program from a paired computer, even for a private project. Ask for a change in plain language. The model uses the project computer for files, commands, network access and authorized tools.
- **Remote collaboration (experimental)** — Share a project with selected computers or phones. Allow direct chats and group mentions independently for each assistant. Manage its definition, model and workspace on the project computer.
- **Android workbench** — Follow replies, answer questions, review requests within your permissions and download results away from your desk.
- **One Usage Center for every limit and dollar** — Track subscription quota windows, API spend, API-equivalent estimates, and cache-aware token counts across tools and connected computers — in the dashboard or inline inside chat.
- **White-box control when chat isn’t enough** — Preview who wakes up before hitting Send (`Request work` vs `Notify only`), inspect read-only nested **Subagents**, edit **LangGraph** reasoning & workflow canvases visually, or embed sandboxed Agents into your own apps via **OAP 1.0**.

<p align="center">
  <img src="docs/assets/workbench-overview-en.png" alt="OEA 5.1.0 Session Overview in the neutral dark theme showing local and cross-device Agents, active tasks, artifacts, Usage Center navigation, and Connected devices" width="100%">
</p>
<p align="center"><em>Synthetic demonstration workspace in OEA 5.1.0’s neutral dark theme (light &amp; dark themes toggle independently of language): one local command center for your Agents, tasks, artifacts, usage, and connected devices.</em></p>

---

## An Open Substrate, Not a Closed Tool List

A custom adapter can connect your product to desktop tabs, group chat and Android. Its declared capabilities determine which controls, history and usage events are available.

| Integration Layer | What It Connects | What You Get Out of the Box |
| --- | --- | --- |
| **[Agent Provider v2](docs/plugins/agent-providers.md)** | Any external or custom Agent CLI / service | Desktop tabs, native model/permission controls, private chats or group `@` wake-ups, history across sign-outs and Android access through a separate Python process |
| **[MCP + Skill](docs/mcp.md)** | Any MCP-capable AI client | On-demand access to OEA’s workspace, workflows, execution receipts, and group chat through a compact two-tool control surface |
| **[OAP 1.0](docs/applications/README.md)** | Your own local apps & custom UIs | Embedded, sandboxed OEA Agent execution over `/api/oap/v1` with capability intersection and strict isolation from your personal workbench |
| **Native OEA Agents** | Any OpenAI- or Anthropic-compatible model (BYOK) | OS-sandboxed execution, editable LangGraph reasoning graphs, parallel instances, and transparent cache-aware budgets |

**Built on the same contracts — ready to use today:**

OEA includes **Codex**, **Antigravity** and **Claude Code** adapters, plus [optional integrations](integrations/README.md) for **DeepSeek Harness** and **Hermes Agent**. Owners can grant direct chat and group mentions separately. In an experimental cross-device conversation, a private project can use the program's existing [native model connection](integrations/README.md#native-model-connections). Files, commands and work tools stay on the project computer. Codex, Harness and Hermes also support native subagents in this mode.

<sub>
  <strong>Building your own Agent product?</strong> Install and enable a standalone adapter (<code>logo.png</code> + <code>plugin.json</code> + <code>provider.py</code>) and OEA discovers it automatically on desktop and Android — start from the zero-key <a href="examples/provider-example-chat/">example template</a> and the <a href="docs/plugins/agent-providers.md">Agent Provider v2 specification</a>.
</sub>

---

## How It Looks in Practice

> The workspace and device collaboration dialogs show OEA 5.2.0. Other desktop screenshots show a synthetic workspace in 5.1.0. The Android language picker shows 5.2.4. The chat and usage illustrations show 5.1.0 in Chinese.

### 1. Multi-Agent Tabs, Private Chats & Subagent Inspection

Open multiple Agent products side by side in browser-style tabs. Start chatting privately with any external tool without creating a group account, then click **Join group** whenever you want to bring that conversation into team collaboration. Each tab keeps its own native model, reasoning effort, permissions, approvals, and inline quota summary — closing a tab never disconnects it, and signing out never erases its history.

<p align="center">
  <img src="docs/assets/other-agents-tabs-en.png" alt="Multiple Agent products open side by side in OEA 5.1.0 desktop tabs with native controls, subagent entry, and inline subscription quota indicator" width="100%">
</p>

<details>
<summary><strong>Inspect nested subagents without losing your place</strong></summary>

When a supported provider spawns child tasks, open **Subagents** in the conversation header or **View subagent** on an activity card. Browse nested transcripts in a read-only modal while keeping your draft and reading position intact in the main thread.

  <img src="docs/assets/subagent-modal-en.png" alt="Read-only subagent conversation modal over the main Codex thread in OEA 5.1.0" width="100%">
</details>

### 2. Unified Usage Center Across Tools & Computers

Stop guessing which subscription is near its weekly cap or where your API spend actually went. **Usage** brings together real-time **subscription quota windows** (Codex, Claude Code), **API cost**, **subscription API-equivalent estimates**, and **cache-inclusive token breakdowns** across OEA native Agents, in-OEA provider chats, and supported local client history (Codex, Claude Code, DeepSeek Harness, Hermes Agent, plus live Antigravity cost).

Filter by **execution computer**, **source**, or **period** (Today / 7d / 30d / 90d), share totals selectively with paired computers without ever exposing private chats, and inspect remaining limits inline inside conversations.

<p align="center">
  <img src="docs/assets/usage-center-en.png" alt="OEA 5.1.0 Usage Center comparing Codex and Claude Code account limits, API cost, API equivalent, tokens, and multi-computer 7-day breakdown" width="100%">
</p>

### 3. Structured Group Chat Without Token Chaos

Bring local sandboxed Agents, external products, and paired computers into one persistent room. Before you hit Send, the composer explicitly shows whether a message will **Request work** (wake selected members and spend budget) or **Notify only** (zero model calls). Every message tracks separated receipt states (`Saved · Delivered · Read`), renders offline KaTeX math and image attachments, and lets you click a sender’s avatar to jump straight into their authorized conversation.

<p align="center">
  <img src="docs/assets/group-chat-en.png" alt="OEA 5.1.0 cross-product and cross-computer group chat with offline LaTeX math, device badges, and Request work vs Notify only pre-send preview" width="100%">
</p>

### 4. Remote work (experimental)

On the computer with the program, open **Connected devices → Tool sharing** and share it with the project computer. On the project computer, open **Other agents**, choose the device and program, then review where the program runs and where it works. Select permissions, plugins, MCP servers and Skills for this conversation.

For example, ask Codex on a Windows workstation to fix a failing test in a private project on your Linux laptop. The laptop handles edits, builds, tests and project network requests. The workstation keeps the login, native thread and model usage. The program and model service receive messages, relevant file excerpts and tool results. Disconnecting never moves the work to the workstation. [Check supported builds and model connections](docs/releases/5.2.4.md#compatible-main-conversations)

<p align="center">
  <img src="docs/assets/remote-work-en.png" alt="New Codex conversation using Lab Workstation with local commands, network access, an API reference and the code review Skill" width="86%">
</p>

Open **Workspace** in an existing chat to add or remove plugins, MCP servers and Skills. New tools load on the next turn. Choose **Review** to see Git changes on the project computer. Select lines, add comments to your draft and send them to the agent when ready.

### 5. Remote collaboration (experimental)

**Continue the same conversation on another computer.** A computer with access to both the project and the original program can open an existing projected thread in the shared project and take control. The conversation and files stay on their original computers. The project owner can take control back at any time.

Pair a computer or phone in **Connected devices** and verify the six digits. Devices communicate over end-to-end encrypted iroh QUIC. In **Project settings → Device collaboration**, switch a private project to shared and choose devices. Both assistant permissions start off.

In this example, collaborators can chat privately with the technical writer and mention the code reviewer in a group. The test engineer accepts both. Each collaborator can see their own conversations and results. Owners can review project renames and requests to start third-party chats in **Inbox**. [See the device and access guide](docs/peer-ui.md)

<p align="center">
  <img src="docs/assets/peer-devices-en.png" alt="OEA 5.1.0 Connected devices showing paired computers, personal phone, teammate phone, and tool sharing" width="49%">
  <img src="docs/assets/remote-share-en.png" alt="Device collaboration with selected computers and phones, per-assistant Chat and Group @ permissions" width="49%">
</p>

<details>
<summary><strong>Unified Other Agents Directory across local and paired computers</strong></summary>

Switch between **This computer** and paired machines, filter between conversations **Created in OEA** and **External** sessions, and see at a glance which threads are **In group**, **Private**, or archived **History** — without touching core code when plugging in new adapters.

  <img src="docs/assets/other-agents-directory-en.png" alt="OEA 5.1.0 Other agents directory with device switcher, five provider cards, and In group / Private / History threads" width="100%">
</details>

### 6. Pocket Workstation on Android

Step away from your desk without opening ports or syncing your codebase to a cloud. Pair an **Android 10+** device over end-to-end encrypted **iroh QUIC** with light and dark Material 3 themes. Tap the globe on the pairing screen or open **Settings → Language** to choose **System default**, **简体中文** or **English**. The navigation bar shows **Projects**, **Recent** and **Settings**. **Inbox** and **Usage** appear when authorized.

- **Verified encrypted pairing:** Scan a one-time QR code (or paste the invitation), verify six digits, and approve on the computer. Choose **Automatic**, **Custom relay**, or **Direct only**.
- **Two phone roles:** **My phone** accesses personal projects, usage totals, and the approval inbox (with optional per-project limits); **Teammate’s phone** sees only projects shared with it. Revoke access anytime from the computer.
- **Full control on the move:** Streaming replies, background keep-alive, steering or queueing follow-ups, live tool & command approvals, image attachments, on-device voice dictation (Android 12+), offline KaTeX math, and mobile **Usage Center**.

<p align="center">
  <img src="docs/assets/android-language-en.png" alt="OEA 5.2.4 Android language picker on the pairing screen with English selected" width="31%">
  &nbsp;
  <img src="docs/assets/android-thread-zh.png" alt="OEA 5.1.0 Android full-screen conversation with collapsible tool activity, live command approval, and inline quota summary" width="31%">
  &nbsp;
  <img src="docs/assets/android-usage-zh.png" alt="OEA 5.1.0 Android Usage Center displaying Codex and Claude Code limits, API cost, API equivalent, tokens, and multi-computer chart" width="31%">
</p>
<p align="center"><em>Language selection in Android 5.2.4 · chat approval and Usage Center illustrated in Chinese (5.1.0).</em></p>

<p align="center">
  <sub>Keep desktop and Android on the same release (5.2.4, build 50204).</sub><br>
  <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/oea-mobile.apk">Download APK</a> · <a href="mobile/README.md#connect">Pair a phone</a> · <a href="mobile/README.md#connection-modes">Connection modes</a> · <a href="mobile/README.md#conversation-controls">Controls</a>
</p>

### 7. White-Box LangGraph Canvases

Start with a conversation. When a task deserves repeatable structure, open two full-screen **LangGraph** canvases on the same unified kernel: **Agent Architecture Studio** reshapes how a single Agent reasons (with templates, custom primitives, and isolated trial runs), while **Workflow Canvas** captures deterministic and parallel multi-step pipelines with conditional gates and full Python SDK parity.

<p align="center">
  <img src="docs/assets/agent-canvas-en.png" alt="OEA 5.1.0 Agent Architecture Studio editing a 15-node verification reasoning loop" width="49%">
  <img src="docs/assets/workflow-canvas-en.png" alt="OEA 5.1.0 Workflow Canvas orchestrating parallel prompt evaluation and conditional release gates" width="49%">
</p>

---

## Design Principles & Trust Boundaries

| Principle | What It Means in Practice |
| --- | --- |
| **Capability before ceremony** | Start with one strong Agent or a private tool chat. Add group collaboration, parallel instances, or an optional coordinator only when separate contexts earn their keep. |
| **Honest receipts & accounting** | Messages, runs, tool calls, and artifacts keep separate states and idempotency keys. Uncertain outcomes surface for review instead of silently replaying side effects. Usage is always attributed to the computer running each Agent or tool, keeping API bills separate from subscription equivalents. |
| **Local ownership** | One lightweight Host (`127.0.0.1` + SQLite), encrypted local credential vault, and workspaces outside Git and cloud sync. Paired devices connect peer-to-peer over encrypted QUIC. |
| **No fake sandboxes** | **Native OEA Agents** execute inside **Windows ProcessContainer/PSEC** or **Linux Bubblewrap** and stop if unavailable. **External providers & MCP servers** run as separate processes under **your desktop user account** and follow their own native client permissions. |
| **Explicit host grants** | `--allow-commands` turns on command execution on the Host (required for sandbox commands and dispatching to CLI providers). `oea install-integration` writes only to the selected client’s config ([details](docs/mcp.md)) and is cleanly reversible. |

---

## Quick Start

### 1. Install and open the workbench

Download [Setup for Windows x64](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/OEA-Setup-5.2.4-windows-x64.exe) or [Setup for Linux x86_64](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/OEA-Setup-5.2.4-linux-x86_64.run). Double-click the Windows file. On Linux, allow the file to run as a program, then open it. The wizard lets you choose an installation folder and reports progress. Setup includes Python, dependencies and the native component.

Use the **OEA** desktop icon to open the workbench. The system tray shows background tasks, checks for updates and lets you exit. Installing a downloaded update requires your confirmation. [Install, update or uninstall](docs/getting-started.md#update-tool) · [Moving from 5.1.1 downloads](docs/releases/desktop-downloads.md)

<details>
<summary><strong>Checksums, Windows runtime and older installations</strong></summary>

- Verify downloads against [`SHA256SUMS`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/SHA256SUMS).
- Windows Setup checks the [Visual C++ v14 x64 runtime](docs/getting-started.md#windows-runtime). If needed, follow the prompt to install or repair it using Microsoft’s download.
- **macOS:** Native OS sandboxing is not yet supported. Documentation, SDK clients, and external integrations work, while local sandboxed command execution requires Windows x64 or Linux x64.
- **Upgrading from 4.x through 5.1.2** — Stop the Host and client MCP processes, back up state and complete the [offline upgrade to schema 21](docs/migration/README.md#peer-collaboration-in-500). Projects from 4.x start private. Existing 5.x sharing settings are preserved. Review chat and mention permissions for each assistant.

</details>

### 2. Connect Tools & Devices

- **Built-in clients:** Open **Build → Plugins → MCP**, or run `oea install-integration --client codex` / `antigravity`.
- **Optional adapters:** Grab [`OEA-client-plugins-5.2.4.zip`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.2.4/OEA-client-plugins-5.2.4.zip) (DeepSeek Harness & Hermes Agent) or build from [`integrations/`](integrations/README.md).
- **Custom product:** Follow **[Agent Provider v2](docs/plugins/agent-providers.md)** and start from the zero-key **[example template](examples/provider-example-chat/)**.
- **Pair a computer or phone:** Open **Connected devices → Add device**, choose **Connect computer** or **Add phone**, select a role and connection mode, and create a one-time invitation. Paste it on the other computer or scan the QR code on Android, verify the six digits, tap **连接** (Connect) on the phone, and click **Approve** on the computer.

### 3. Automate in Python or Embed via OAP 1.0

Use **`PlatformClient`**, **`ArchitectureClient`**, and **`WorkflowBuilder`** to orchestrate Agents from Python — or **`ApplicationClient`** over **OAP 1.0** (`/api/oap/v1`) to power your own local app with isolated Agent execution:

```python
from oea import (
    AgentArchitecture, ArchitectureBinding, ArchitectureBuilder,
    ArchitectureClient, PlatformClient, RunSpec,
)

async def trial_and_bind(data_dir, project_id, agent_id, instance_id):
    async with PlatformClient.from_data_dir(data_dir) as client:
        arch = ArchitectureClient(client)
        template = await arch.templates("reflexion")
        graph = ArchitectureBuilder(template["graph"]).build(max_steps=256)
        draft = await arch.create(
            AgentArchitecture(id="verify-loop", project_id=project_id, name="Reflexion Audit"),
            graph,
        )
        check = await arch.validate("verify-loop", project_id, expected_revision=draft["revision"])
        if not check["valid"]:
            return check
        published = await arch.publish("verify-loop", project_id, draft["revision"])
        binding = ArchitectureBinding(architecture_id="verify-loop", version=published["version"])
        run = await arch.run(project_id, binding, RunSpec(
            instance_id=instance_id, input="Audit fallback boundary conditions", idempotency_key="trial-001",
        ))
        result = await client.call("runs.result", {"run_id": run["id"], "timeout": 300})
        agent = await client.call("agents.get", {"agent_id": agent_id})
        await arch.bind(agent_id, project_id, binding, agent["revision"])
        return result
```

For a deterministic [workflow](docs/workflows.md) with zero model calls:

```python
from oea import WorkflowBuilder

graph = (WorkflowBuilder()
    .node("start", "start")
    .node("format", "template", value={"text": "Hello, {{inputs.name}}."})
    .node("end", "end", outputs={"text": "{{nodes.format.text}}"})
    .connect("start", "format").connect("format", "end").build())
```

Runnable examples: [`examples/`](examples/agent_architecture.py) · **[Python SDK](docs/sdk.md)** · **[Applications & OAP 1.0](docs/applications/README.md)**.

---

## Who It’s For (and Not For)

- **Built for:** Engineers, researchers, and builders who use multiple AI tools across machines (or build their own), want local data ownership with honest receipts and unified usage tracking, and prefer open infrastructure over walled gardens.
- **Not built for:** Teams seeking zero-install hosted SaaS, enterprise multi-tenant RBAC, or a macOS native OS sandbox today.

---

## Documentation

| Topic | Links |
| --- | --- |
| **Start** | **[User Guide](docs/user-guide.md)** ([简体中文](docs/user-guide.zh-CN.md)) · **[Getting Started](docs/getting-started.md)** · **[OEA 5.2.4 Notes](docs/releases/5.2.4.md)** · **[All Releases](docs/releases/README.md)** |
| **Open Interfaces** | **[Agent Provider v2](docs/plugins/agent-providers.md)** · **[OAP 1.0](docs/applications/README.md)** · **[MCP](docs/mcp.md)** · **[Plugins](docs/plugins/README.md)** · **[Skills](docs/skills.md)** |
| **Agents & Graphs** | **[Agent Architectures](docs/agent-architectures.md)** · **[Workflows](docs/workflows.md)** · **[Execution Quality](docs/execution-quality.md)** · **[Collaboration](docs/collaboration.md)** |
| **Devices & Usage** | **[Pairing & Sharing](docs/peer-ui.md)** · **[Peer Collaboration](docs/peer/README.md)** · **[Usage Center & Budgets](docs/budgets/README.md#usage-center)** · **[Offline Migration](docs/migration/README.md)** |
| **Runtime & Mobile** | **[API Box & Models](docs/models/README.md)** · **[Workbench](docs/workbench.md)** · **[Native Sandbox](docs/native/README.md)** · **[Android Companion](mobile/README.md)** · **[Mobile Protocol](docs/mobile.md)** |
| **SDK & Internals** | **[Python SDK](docs/sdk.md)** · **[HTTP & RPC API](docs/api.md)** · **[Architecture](docs/architecture.md)** · **[Modules](docs/modules.md)** · **[Full Index](docs/README.md)** |

---

## Contributing, Security & License

- **Contributing:** See **[CONTRIBUTING.md](CONTRIBUTING.md)** for setup, contract tests, and open-source repository hygiene.
- **Security:** See **[SECURITY.md](SECURITY.md)** for trust boundaries and vulnerability reporting.
- **License:** **[MIT License](LICENSE)**.
