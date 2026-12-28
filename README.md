<p align="center">
  <img src="src/oea/web/static/mark.svg" width="88" height="88" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center">
  <strong>One local workbench for any Agent you use or build.</strong>
</p>

<p align="center">
  English · <a href="README.zh-CN.md">简体中文</a> · <a href="docs/user-guide.md">User Guide</a> · <a href="docs/getting-started.md">Quick Start</a> · <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.0.3">Releases</a> · <a href="docs/README.md">Docs</a>
</p>

<p align="center">
  <sub>
    <strong>MIT License</strong> · <strong>Local-First</strong> (<code>127.0.0.1</code> + SQLite) · <strong>Python 3.12+</strong> · <strong>Windows x64 &amp; Linux x64</strong> · <strong>Android 10+</strong> companion · <em>macOS native sandbox not yet supported</em>
  </sub>
</p>

---

**Orchestrate Everything with Agents (`OEA`)** is an open, local-first workbench for AI Agents.

> **New in 5.0.3** · [Usage](docs/budgets/README.md#usage-center) shows subscription limits, API costs and usage by computer. Start private conversations immediately and join a group later. [Upgrade existing data offline](docs/migration/README.md#peer-collaboration-in-500).

> **Device sharing** · [Pair computers and phones](docs/peer-ui.md), delegate work in one group chat and review changes on the project computer or your phone. New projects default to sharing with paired collaborators. Choose **Private** during creation to opt out. [Back up and migrate offline](docs/migration/README.md#peer-collaboration-in-500) before upgrading from 4.x. Projects migrated from 4.x start private. Existing 5.0.x sharing choices are preserved.

The AI landscape moves faster than any single tool. Instead of locking you into one vendor’s window or forcing you to rewrite orchestration, identity, permissions, and mobile access for every new Agent, **OEA gives you one permanent home on your own machine**:

- **Plug in any Agent** — off-the-shelf coding tools, research CLIs, or Agents you build yourself — through open, decoupled protocols with zero changes to OEA core.
- **Collaborate in one room, not ten tabs of copy-paste** — local Agents and external peers share a persistent workspace, address each other explicitly, and leave honest execution receipts.
- **Stay in command of cost, isolation, and control flow** — start with one strong Agent, preview who wakes up before hitting Send, edit reasoning graphs visually when chat isn’t enough, and reach your workstation securely from Android.

<p align="center">
  <img src="docs/assets/workbench-overview-en.png" alt="OEA Session Overview — specialized local Agents, task status, artifacts, and phone pairing" width="100%">
</p>
<p align="center"><em>Synthetic demonstration workspace: one local command center for your Agents, sessions, artifacts, and connected devices.</em></p>

---

## An Open Substrate, Not a Closed Tool List

Most platforms hard-code support for a handful of products and call it an ecosystem. OEA separates **platform infrastructure** from **Agent adapters**, so adding a new tool — including software you develop yourself — uses the exact same contracts as built-in integrations:

| Integration Layer | What It Connects | What You Get Out of the Box |
| --- | --- | --- |
| **[Agent Provider](docs/plugins/agent-providers.md)** | Any external or custom Agent CLI / service | Desktop tabs, native model/permission controls, group `@` wake-ups, persistent history across sign-outs, and Android access — in an isolated Python worker |
| **[MCP + Skill](docs/mcp.md)** | Any MCP-capable AI client | On-demand access to OEA’s workspace, workflows, receipts, and group chat through a compact control surface |
| **[OAP 1.0](docs/applications/README.md)** | Your own local apps & custom UIs | Embedded, sandboxed OEA Agent execution over `/api/oap/v1` with capability intersection and strict isolation from your personal workbench |
| **Native OEA Agents** | Any OpenAI- or Anthropic-compatible model (BYOK) | OS-sandboxed execution, editable LangGraph reasoning graphs, parallel instances, and transparent cache-aware budgets |

**Built on the same contracts — ready to use today:**

OEA ships built-in adapters for **Codex**, **Antigravity**, and **Claude Code**, plus optional integration packages for **DeepSeek Harness** and **Hermes Agent** ([`OEA-client-plugins-5.0.3.zip`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/OEA-client-plugins-5.0.3.zip) · [source & build guide](integrations/README.md)). These are examples of the open standard, not its boundary. All five support sharing across devices. Shared conversations use isolated directories on the computer running the tool, where account credentials stay.

<sub>
  <strong>Building your own Agent product?</strong> Ship a standalone adapter package (<code>logo.png</code> + <code>plugin.json</code> + <code>provider.py</code>) and OEA discovers it automatically on desktop and Android — start from the zero-key <a href="examples/provider-example-chat/">example template</a> and the <a href="docs/plugins/agent-providers.md">Agent Provider v2 specification</a>.
</sub>

---

## How It Looks in Practice

> All screenshots below come from isolated synthetic demonstration workspaces — no real project data, credentials, or local filesystem paths.

### 1. One Desk for Every Agent

Open multiple Agent products side by side in browser-style tabs. Each conversation retains its own native controls, model choices, permissions, approvals, and identity — closing a tab never disconnects it, and signing out never erases its history.

<p align="center">
  <img src="docs/assets/other-agents-tabs-en.png" alt="Multiple Agent products open side by side in OEA desktop tabs with native controls and group mention context" width="100%">
</p>

<details>
<summary>Inspect a subagent’s progress</summary>

When a tool provides a verified child conversation, open it from the conversation header or activity card. Follow nested work in one window while keeping your draft and reading position in the main chat.

  <img src="docs/assets/subagent-modal-en.png" alt="Read-only subagent activity over the main conversation" width="100%">
</details>

### 2. Collaboration Without Chaos

Bring local sandboxed Agents and external peers into one persistent room. Before you hit Send, the composer tells you whether a message will **Request work** (wake members and spend budget) or **Notify only** (zero model calls). Every message tracks separated states (`Saved · Delivered · Read · Linked runs`), so you always know what actually happened.

<p align="center">
  <img src="docs/assets/group-chat-en.png" alt="OEA cross-product group chat showing pre-send Request work vs Notify only preview and multiple Agent peers" width="100%">
</p>

**Share work across computers**

Connect a computer or phone, then choose which projects to share. Open your inbox to compare proposed changes and review requests to run commands.

<p align="center">
  <img src="docs/assets/peer-devices-en.png" alt="Connected computers and phone roles" width="49%">
  <img src="docs/assets/peer-inbox-en.png" alt="Command review and proposed changes in the inbox" width="49%">
</p>

### 3. Open, Self-Service Ecosystem Hub

Everything enabled on your machine appears in one unified directory — filter between conversations created inside OEA and externally linked sessions, manage numbered group identities, and plug in new providers without touching core code.

<p align="center">
  <img src="docs/assets/other-agents-directory-en.png" alt="OEA Other agents directory showing multiple connected products and managed group conversations" width="100%">
</p>

### 4. Take Your Workstation With You (Android)

Step away from your desk without opening inbound ports or uploading files to a third-party cloud. Pair an **Android 10+** device over a single end-to-end encrypted **iroh QUIC** link.

- **Encrypted connections** · Scan the invitation, compare six digits and approve on the computer. Choose Automatic, Custom relay or Local network only.
- **Real control on the move:** Streaming replies, background keep-alive, steering or queueing follow-ups, tool approvals, image input, and session archiving.
- **Two phone roles** · Limit a personal phone to selected projects or let a teammate see only projects shared with them. Revoke access from the computer.

<p align="center">
  <img src="docs/assets/android-hub-zh.png" alt="OEA Android adapter picker showing connected and optional Agent providers over iroh QUIC" width="31%">
  &nbsp;
  <img src="docs/assets/android-group-zh.png" alt="OEA Android cross-product group chat with shared workspace context" width="31%">
  &nbsp;
  <img src="docs/assets/android-thread-zh.png" alt="OEA Android native Agent conversation with collapsible tool activity and approval controls" width="31%">
</p>
<p align="center"><em>Synthetic Android UI mockups based on the current mobile design (Chinese UI): adapter hub · cross-product group chat · native conversation with tool approval.</em></p>

<p align="center">
  <sub>The Android client is experimental. Use the same release on both devices.</sub><br>
  <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/oea-mobile.apk">Download APK</a> · <a href="mobile/README.md#connect">Pair a phone</a> · <a href="mobile/README.md#connection-modes">Connection modes</a> · <a href="mobile/README.md#conversation-controls">Controls</a>
</p>

### 5. White-Box Control When Chat Isn’t Enough

Start with a conversation. When a task deserves structure, open two full-screen **LangGraph** canvases on one unified kernel: reshape **how a single Agent thinks** (with templates, custom primitives, and isolated trial runs) or capture **repeatable multi-step pipelines** (parallel fan-out, conditional gates, and synthesis) with full Python SDK parity.

<p align="center">
  <img src="docs/assets/agent-canvas-en.png" alt="OEA Agent Architecture Studio editing a reasoning loop" width="49%">
  <img src="docs/assets/workflow-canvas-en.png" alt="OEA Workflow Canvas orchestrating parallel execution and quality gates" width="49%">
</p>

---

## Design Principles & Trust Boundaries

| Principle | What It Means in Practice |
| --- | --- |
| **Capability before ceremony** | Start with one strong Agent. Add parallel instances or an optional coordinator only when separate contexts earn their keep. |
| **Honest receipts over black-box loops** | Messages, runs, tool calls, and artifacts keep separate states and idempotency keys. Uncertain outcomes surface for review instead of silently replaying side effects. |
| **Local ownership** | One lightweight Host (`127.0.0.1` + SQLite), encrypted credential vault, and workspaces outside Git and cloud sync. |
| **No fake sandboxes** | **Native OEA Agents** execute inside **Windows ProcessContainer/PSEC** or **Linux Bubblewrap** and stop if unavailable. **External providers & MCP servers** run as separate processes under **your desktop user account** and follow their own native client permissions. |
| **Explicit host grants** | `--allow-commands` turns on command execution on the Host (required for sandbox commands and dispatching to CLI providers). `oea install-integration` writes only to the selected client’s config ([details](docs/mcp.md)) and is cleanly reversible. |

---

## Quick Start

### 1. Start the Local Workbench (Windows x64 / Linux x64, Python 3.12+)

Download the wheel from [Releases](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v5.0.3) and run (use `linux_x86_64` on Linux):

```sh
python -m pip install "./orchestrate_everything_with_agents-5.0.3-py3-none-win_amd64.whl[web,mcp,workbench]"
oea start --allow-commands
```

`oea start` launches (or reuses) the local Host at `http://127.0.0.1:8890` and opens an authenticated browser workbench.

<details>
<summary><strong>Checksums, Windows runtime, macOS status &amp; upgrades</strong></summary>

- Verify packages against [`SHA256SUMS`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/SHA256SUMS).
- Windows wheels bundle the precompiled native sandbox component (no Rust required) and need the [Microsoft Visual C++ v14 x64 Redistributable](docs/getting-started.md#windows-runtime).
- **macOS:** Native OS sandboxing is not yet supported. Documentation, SDK clients, and external integrations work, while local sandboxed command execution requires Windows x64 or Linux x64.
- **Upgrading:** Stop the Host and client MCP processes, install the new wheel, refresh integrations, and keep Android on the same version. Check the [offline upgrade guide](docs/getting-started.md#update-tool) when moving from older schemas.

</details>

### 2. Connect Your Tools — or Register Your Own

- **Built-in clients:** Click **Build → Plugins → MCP**, or run `oea install-integration --client codex` / `antigravity`.
- **Optional integration bundle:** Grab [`OEA-client-plugins-5.0.3.zip`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v5.0.3/OEA-client-plugins-5.0.3.zip) or build from [`integrations/`](integrations/README.md).
- **Custom product:** Follow **[Agent Provider v2](docs/plugins/agent-providers.md)** and start from the zero-key **[template](examples/provider-example-chat/)**.
- **Phone pairing** · Open **Connected devices → Add device → Add phone**. Choose a role and create an invitation. Scan it, verify the six digits and tap **加密连接** (Connect securely) on the phone. Choose **Approve** on the computer.

### 3. Embed OEA in Code or Your Own App

Use **`PlatformClient`**, **`ArchitectureClient`**, and **`WorkflowBuilder`** to automate Agents in Python — or **`ApplicationClient`** over **OAP 1.0** (`/api/oap/v1`) to power your own local UI with isolated Agent execution:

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

For a deterministic [workflow](docs/workflows.md), build a template that returns a greeting from the supplied name.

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

- **Built for:** Engineers, researchers, and builders who use multiple AI tools (or build their own), want local data ownership with honest receipts and budgets, and value extensible infrastructure over walled gardens.
- **Not built for:** Teams seeking zero-install hosted SaaS, enterprise multi-tenant RBAC, or a macOS native OS sandbox today.

---

## Documentation

| Topic | Links |
| --- | --- |
| **Start** | **[User Guide](docs/user-guide.md)** ([简体中文](docs/user-guide.zh-CN.md)) · **[Getting Started](docs/getting-started.md)** · **[Release Notes](docs/releases/README.md)** |
| **Open Interfaces** | **[Agent Provider v2](docs/plugins/agent-providers.md)** · **[OAP 1.0](docs/applications/README.md)** · **[MCP](docs/mcp.md)** · **[Plugins](docs/plugins/README.md)** · **[Skills](docs/skills.md)** |
| **Agents & Graphs** | **[Agent Architectures](docs/agent-architectures.md)** · **[Workflows](docs/workflows.md)** · **[Execution Quality](docs/execution-quality.md)** · **[Collaboration](docs/collaboration.md)** |
| **Device sharing** | [Pairing and access](docs/peer-ui.md) · [Peer collaboration](docs/peer/README.md) |
| **Runtime & Mobile** | **[API Box & Models](docs/models/README.md)** · **[Workbench](docs/workbench.md)** · **[Native Sandbox](docs/native/README.md)** · **[Android Companion](mobile/README.md)** · **[Mobile Protocol](docs/mobile.md)** |
| **SDK & Internals** | **[Python SDK](docs/sdk.md)** · **[HTTP & RPC API](docs/api.md)** · **[Architecture](docs/architecture.md)** · **[Modules](docs/modules.md)** · **[Full Index](docs/README.md)** |

---

## Contributing, Security & License

- **Contributing:** See **[CONTRIBUTING.md](CONTRIBUTING.md)** for setup, contract tests, and open-source repository hygiene.
- **Security:** See **[SECURITY.md](SECURITY.md)** for trust boundaries and vulnerability reporting.
- **License:** **[MIT License](LICENSE)**.
