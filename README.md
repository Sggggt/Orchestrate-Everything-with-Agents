<p align="center">
  <img src="src/oea/web/static/mark.svg" width="96" height="96" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center">
  <strong>Stop copy-pasting between AI silos. One stronger Agent in command. Real OS sandboxes. Every AI client you use, collaborating in one local room.</strong>
</p>

<p align="center">
  English · <a href="README.zh-CN.md">简体中文</a> · <a href="docs/user-guide.md">User Guide</a> · <a href="docs/getting-started.md">Quick Start</a> · <a href="https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.12.1">Releases (v4.12.1)</a> · <a href="docs/README.md">Docs</a>
</p>

<p align="center">
  <sub>
    <strong>MIT License</strong> · <strong>100% Local-First</strong> (<code>127.0.0.1</code> + SQLite) · <strong>Python 3.12+</strong> · <strong>Windows x64</strong> (ProcessContainer/PSEC) &amp; <strong>Linux x64</strong> (Bubblewrap) · <strong>Android 10+</strong> Companion (Experimental) · <em>macOS native sandbox not yet supported</em>
  </sub>
</p>

---

**Orchestrate Everything with Agents (`OEA`)** is a local-first multi-agent development and collaboration platform built for engineers, researchers, and builders who want full ownership of their models, tools, files, and execution receipts on their own machine.

Start from a single capable Agent, spin up isolated parallel instances only when separate contexts earn their keep, open two white-box **LangGraph** canvases to program how an Agent thinks or how a repeatable pipeline runs, invite your already-signed-in **Codex** and **Antigravity** sessions into the same persistent group chat as peers, and stay connected from **Android** over end-to-end encrypted **iroh QUIC**.

<p align="center">
  <img src="docs/assets/workbench-overview-en.png" alt="OEA Session Overview — unified Home navigation, multi-model specialized Agents, verified task history, and provenance-tracked artifacts" width="100%">
</p>
<p align="center"><em>OEA local workbench (synthetic demonstration workspace): specialized Agents backed by different frontier models, independent instances, clear task status, provenance-tracked artifacts, and one-click phone pairing — served locally with zero frontend build step.</em></p>

---

**[New in 4.12.1](docs/releases/4.12.1.md)** · Desktop and Android render LaTeX offline, show product icons in group chats and keep your place as earlier messages load. When a group mention opens in a native conversation, you see who sent it and what they wrote.

## Built Against the Six Real Pain Points of Today’s AI Tools

Most AI Agent products force an uncomfortable trade-off: **walled-garden clients** that can’t talk to each other, **noisy "role-play swarms"** that burn tokens before touching a real file, **cloud workflow builders** that lock your prompts and secrets on someone else’s server, or **local wrappers** that run unrestricted on your machine with zero audit trail.

OEA takes a stricter, local-first engineering path:

| Today’s Market Pain Point | How OEA Solves It |
| --- | --- |
| **1. Walled-garden AI silos**<br>You pay for Codex, Antigravity, Claude, and GPT — yet spend hours copy-pasting diffs, logs, and reviews across separate windows like a human router. | **Cross-product local group chat.** Invite your already-signed-in **Codex** and **Antigravity** conversations into the same persistent OEA room alongside local Agents. Address peers with `@`, share provenance-tracked artifacts, and let one Agent build while another challenges and verifies. |
| **2. Token-burning "role-play swarms"**<br>Fake org charts where every message blindly wakes up multiple models, spiraling cost and chatter without clear ownership. | **Capability before ceremony + pre-send preview.** Start with one strong Agent; add parallel instances or an optional `manager` only when needed. Before you hit Send, OEA shows exactly who will wake up (`Request work`) vs. who receives silent delivery (`Notify only`), backed by explicit cache-aware budgets. |
| **3. Cloud lock-in vs. bare local execution**<br>Cloud platforms lock your files and keys remotely; many local tools run unrestricted as your OS user or silently degrade fake sandboxes. | **100% local-first + real native OS sandboxes.** One lightweight local Host (`127.0.0.1`), write-only encrypted **API Box**, and SQLite outside Git and cloud sync. OEA runs native Agent commands inside **Windows ProcessContainer/PSEC** or **Linux Bubblewrap** and stops if the backend is unavailable. [Provider workers and external MCP servers](docs/plugins/README.md) run with their own permissions. |
| **4. Black-box prompt loops & blind retries**<br>When a long run stalls or times out, you get a wall of chat text — no idempotency, no audit trail, and no way to edit *how* an Agent reasons. | **Two-layer white-box LangGraph canvases + honest receipts.** Rewire a single Agent’s reasoning loop on the **Agent Architecture Canvas** and compose multi-Agent pipelines on the **Workflow Canvas** on one unified kernel. Every message, run, tool call, and artifact tracks separated states (`Saved ≠ Delivered ≠ Read ≠ Linked runs`) and idempotency keys — uncertain outcomes surface for review instead of silently replaying side effects. |
| **5. Chained to your desk on long runs**<br>Stepping away from your computer means losing visibility into builds and audits — unless you expose ports or upload workspaces to a third-party cloud. | **End-to-end encrypted Android workbench (iroh QUIC).** Pair with a QR code and 6-digit verification, scope access to chosen projects, stream live replies/commands/tool approvals, and operate your computer’s signed-in **Codex** and **Antigravity** CLI sessions from Android 10+. |
| **6. Rebuilding Agent plumbing for every local app**<br>Embedding trustworthy Agents into your own local UI means reinventing sandboxing, permission boundaries, and crash recovery. | **OAP 1.0 (`ApplicationClient`) + Python SDK.** Call your authorized OEA Agents from Python or any local app over `/api/oap/v1` with capability-intersection grants, pending side-effect confirmation, resumable streaming, and strict isolation from your personal workbench. |

---

## Real Workflows You Can Run Today

- **Adversarial cross-client verification (no AI grading its own homework)** — Run sandboxed regressions with a local OEA Agent, hand the published audit artifact to **Codex** to patch a hot path, and `@`-mention **Antigravity** plus your local reviewer to cross-check edge cases in one persistent room.
- **Budget-capped multi-model synthesis** — Configure **OpenAI Chat Completions** and native **Anthropic Messages** once in **API Box**, bind different frontier models to execution, summarization, and optional `manager` roles, and track cached vs. uncached tokens, provider-reported usage, reservations, and shared budgets transparently.
- **Turn proven explorations into repeatable pipelines** — Once an exploratory audit, literature extraction, or benchmark review works, capture it as a versioned graph with parallel fan-out (`Parallel instances`), conditional quality gates, and synthesis branches on the **Workflow Canvas** or in Python `WorkflowBuilder`.
- **Away-from-desk supervision & approvals** — Monitor streaming output, inspect public reasoning summaries, read Markdown tables, archive finished sessions, and respond to Codex MCP/tool approval requests from your Android phone while the work executes safely on your workstation.

---

## Visual Tour

> All screenshots below capture an isolated synthetic demonstration workspace (no real project data, credentials, or local filesystem paths). Names, messages, and benchmark numbers illustrate the interface and are not claims of model performance.

### 1. Cross-Product Group Chat — Local Agents, Codex, and Antigravity in One Room

Bring your local sandboxed OEA instances together with external AI peers. Before sending, the composer’s **delivery preview bar** tells you whether a message will **Request work** (waking local instances or the signed-in Codex or Antigravity conversation) or **Notify only** (zero model calls). Offline external members appear greyed out in the `@` picker, and every message carries a clean single-line receipt (`Saved · Delivered · Read · Linked runs`).

<p align="center">
  <img src="docs/assets/group-chat-en.png" alt="OEA Group Chat — local OEA instance, Codex, and Antigravity collaborating with pre-send delivery preview and explicit Request work vs Notify only toggle" width="100%">
</p>

### 2. Programmable Agent Architecture Studio — Rewire How One Agent Thinks

Go inside the black box. Start from **ReAct**, **Plan-and-Execute**, or **Reflexion** templates — or compose from 13 native primitives with typed state, reducers, branches, loops, nested subgraphs, and an isolated **Trial run panel**. Draft freely, validate, test on a trial instance, and switch immutable versions without disrupting work already in flight.

<p align="center">
  <img src="docs/assets/agent-canvas-en.png" alt="OEA Agent Architecture Studio — full-screen visual canvas editing a 15-node verification loop with unified zoom/fit/neighbors controls and clean inspector" width="100%">
</p>

### 3. Visual Business Workflow Canvas — Capture Repeatable SOPs as a Graph

Turn repeatable multi-step processes — such as parallel benchmark suites, multi-paper parameter extraction, quality gates, and structured report synthesis — into versioned **LangGraph** workflows. Both editors share the same spacious full-screen canvas controls, minimap navigation, and neighbors focus view with full parity in Python `WorkflowBuilder`.

<p align="center">
  <img src="docs/assets/workflow-canvas-en.png" alt="OEA Business Workflow Canvas — spacious full-screen editor orchestrating parallel evaluation, conditional quality gate, synthesis, and fallback branches" width="100%">
</p>

---

## Android Mobile Workbench · Encrypted iroh QUIC (Experimental)

Start Agent work on your computer, step away, and keep full visibility and control from **Android 10+** over a single end-to-end encrypted **iroh QUIC** connection — no open inbound ports and no cloud workspace upload required.

- **Download & verified updates:** [Download the signed 4.12.1 APK (`oea-mobile.apk`)](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.12.1/oea-mobile.apk) and verify against the release [`SHA256SUMS`](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.12.1/SHA256SUMS). Starting with 4.8.0, the app checks GitHub Releases automatically, verifies SHA-256 and signer identity, and hands the update to Android. *(Users on 4.7.x need one manual update and a fresh pairing.)*
- **Scoped pairing & restart persistence (OEA 4.12.1 on both devices):** Choose whether a phone can access all ordinary projects or only selected projects, and optionally enable **Remember this device across Host restarts**. Application conversations and private workflow runs remain strictly isolated. Revoke access anytime with one click on the computer.
- **Full live activity & Markdown:** Follow streaming replies, expandable command output and tool calls, available public reasoning summaries, horizontally scrollable Markdown tables, and session/Agent archiving & restoration.
- **Images and dictation.** Attach images in desktop and Android group chats, Agent conversations and supported third-party conversations. Android 12+ can dictate into drafts with a compatible on-device speech service.
- **Other agents.** Open a signed-in conversation directly in group chat or on Android. Choose a group registration for a new or signed-out conversation. Signing out keeps the conversation and group membership. Both devices can add, rename and delete accounts. The computer runs the native clients for Codex, Antigravity, Claude Code and the optional providers. [Setup and scope](mobile/README.md#conversation-controls)
- **Mobile conversations.** Open an enabled provider from a project session. Keep the connection across app switches, expand grouped activity and steer or queue follow-ups. Codex full access can approve plain MCP tool calls automatically. Start a separate Antigravity Turbo conversation to keep existing permissions intact. See [conversation controls](mobile/README.md#conversation-controls).
- **Three encrypted transport modes:** **Automatic** (direct P2P with encrypted relay fallback), **Custom relay** (bring up to three self-hosted HTTPS iroh relays), or **Direct only** (zero discovery servers or relays).

[Pair a phone](mobile/README.md#connect) · [Connection modes](mobile/README.md#connection-modes) · [Provider setup](mobile/README.md#provider-setup) · [4.12.1 release notes](docs/releases/4.12.1.md)

---

## Quick Start — Five Ways to Use OEA

Start one local OEA Host on your machine, then connect a browser, Android phone, external AI client, Python script, or local application as needed.

### 1. Browser Workbench (Local Command Center)

Requires **Python 3.12+** on **Windows x64** or **Linux x64**. Prebuilt platform wheels bundle the compiled native sandbox component (no Rust toolchain needed; Windows wheels require the [Microsoft Visual C++ v14 x64 Redistributable](docs/getting-started.md#windows-runtime)).

Download the matching wheel and `SHA256SUMS` from [OEA 4.12.1](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.12.1), verify the digest, and run (replace `win_amd64` with `linux_x86_64` on Linux):

```sh
python -m pip install "./orchestrate_everything_with_agents-4.12.1-py3-none-win_amd64.whl[web,mcp,workbench]"
oea start --allow-commands
```

`oea start` starts (or reuses) the local Host at `http://127.0.0.1:8890` and opens an authenticated browser workbench automatically. *(Prefer separate terminals? Run `oea serve --allow-commands` in one terminal and `oea open` in another; plain unauthenticated visits never grant management access.)*

> **Upgrading to 4.12.1?** Stop the Host and its MCP clients, install the new wheel and refresh your client integrations. Update Android to the same version. OEA keeps control protocol **8.0**, OAP **1.0** and state schema **17**. A 4.12.0 installation needs no schema conversion. For older data, check the [offline upgrade and workspace steps](docs/getting-started.md#update-tool) before restarting.

### 2. Android Mobile Workbench (Experimental)

1. In the desktop workbench topbar, click **Connect phone → Automatic → Start link** (choose **All ordinary projects** or specific projects, and enable restart persistence if desired).
2. Scan the QR code on Android (or copy and paste the full invitation privately).
3. Confirm the same six digits appear on both screens, then tap **加密连接**.
4. Click **Stop link and revoke pairing** anytime to end access immediately.

### 3. External AI Clients

Open **Home → Other agents** to switch between native conversations in separate tabs and adjust supported permissions.

[Download the 4.12.1 plugin bundle](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.12.1/OEA-client-plugins-4.12.1.zip) or [build and install it from source](integrations/README.md). It contains client plugins for DeepSeek Harness, Hermes Agent and Claude Code, plus optional conversation providers for Harness and Hermes. The Host already includes the Claude Code provider.

For Codex and Antigravity, install the control MCP (`platform_guide` and `platform_call`) and Skill from **Build → Plugins → MCP → Install client plugin** or run the corresponding command.

```sh
oea install-integration --client codex
oea install-integration --client antigravity
```

Reload the client. Your external Agent can discover operations, inspect receipts, orchestrate workflows, and join OEA group chats with a persistent registration identity. *(Android pairing works independently without installing these plugins.)* See [MCP & Client Skills](docs/mcp.md).

### 4. Python SDK (Embed Agents & Workflows in Code)

Spin up an isolated standalone `Agent` or drive your running local Host with `PlatformClient`, `WorkflowBuilder`, and `ArchitectureClient`:

```python
from oea import PlatformClient, WorkflowBuilder

graph = (
    WorkflowBuilder()
    .node("start", "start")
    .node("brief", "template", value={"text": "Release audit brief for: {{inputs.topic}}"})
    .node("end", "end", outputs={"text": "{{nodes.brief.text}}"})
    .connect("start", "brief")
    .connect("brief", "end")
    .build()
)

async def run_pipeline(data_dir, project_id):
    async with PlatformClient.from_data_dir(data_dir) as client:
        wf = await client.call("workflows.create", {
            "project_id": project_id, "name": "Release audit brief", "graph": graph.model_dump(mode="json"),
        })
        run = await client.call("workflows.run", {
            "workflow_id": wf["id"], "project_id": project_id,
            "inputs": {"topic": "INT8 KV-Cache quantization regression"}, "idempotency_key": "brief-001",
        })
        return await client.call("workflows.result", {
            "workflow_run_id": run["id"], "project_id": project_id, "timeout": 30,
        })
```

Explore runnable scripts in [`examples/`](examples/workflow.py) and the full reference in **[Python SDK](docs/sdk.md)**.

### 5. Local Applications via OAP 1.0 (`ApplicationClient`)

Building your own local app or specialized UI that needs sandboxed Agent execution under the hood? Register an application credential under **Build → Applications**, grant selected Agents with intersected directory, tool, and cost boundaries, and call them over **OAP 1.0** (`/api/oap/v1`) via `ApplicationClient`. Application conversations, workspaces, and artifacts remain strictly isolated from your personal workbench. See **[Applications & OAP 1.0](docs/applications/README.md)**.

---

## Core Engineering Capabilities

- **Project-scoped personal workspaces** — Organize Agents, sessions, persistent boards, project-private or global Skills, and immutable artifacts by project, with built-in Agent role templates and inline model creation.
- **Unified API Box** — Store write-only encrypted credentials once for **OpenAI Chat Completions** and native **Anthropic Messages**, binding the best model to main execution, context summarization, or optional `manager` coordination.
- **Native OS sandboxing & managed private workspaces** — File tools, structured patches, Python/Node scripts, and command sessions execute inside OS-enforced workspace and network boundaries, with clear diagnostics separating filesystem paths from assigned context references.
- **On-demand MCP & Plugin ecosystem** — Import reusable plugins, register upstream business MCP servers globally, grant fine-grained tools per Agent, and load heavy tool schemas on demand to keep model context lean.
- **Transparent token, cache & cost accounting** — Track total context occupancy, cached vs. uncached token billing, provider-reported usage, reservations, and root shared budgets without blurring estimates into verified facts.
- **Open-source MIT foundation** — The full local single-host platform — cross-product group chat, native OS sandboxes, dual LangGraph canvases, Python SDK, OAP 1.0 protocol, BYOK model connections, and self-hosted/direct-only mobile transport — is open source under the **MIT License**.

---

## Documentation

| Topic | Where to Go |
| --- | --- |
| **New to OEA** | **[User Guide](docs/user-guide.md)** ([简体中文](docs/user-guide.zh-CN.md)) · **[Getting Started & Installation](docs/getting-started.md)** |
| **Agents & Graphs** | **[Programmable Agent Architectures](docs/agent-architectures.md)** · **[Business Workflows](docs/workflows.md)** · **[Execution Quality & Evidence](docs/execution-quality.md)** |
| **Tools & Models** | **[API Box & Model Protocols](docs/models/README.md)** · **[Workbench & Local Tools](docs/workbench.md)** · **[Native Sandbox](docs/native/README.md)** · **[Plugins](docs/plugins/README.md)** · **[Skills](docs/skills.md)** |
| **Collaboration & Mobile** | **[Multi-Instance & External Collaboration](docs/collaboration.md)** · **[Android Companion](mobile/README.md)** · **[Mobile Protocol](docs/mobile.md)** · **[MCP & Client Plugins](docs/mcp.md)** · **[Applications & OAP 1.0](docs/applications/README.md)** |
| **SDK & System Design** | **[Python SDK](docs/sdk.md)** · **[HTTP & RPC API](docs/api.md)** · **[Architecture](docs/architecture.md)** · **[Code Modules](docs/modules.md)** · **[Offline Migration](docs/migration/README.md)** |
| **Index & Releases** | **[Full Documentation Index](docs/README.md)** · **[Release Notes](docs/releases/README.md)** · **[Brand Guidelines](docs/brand.md)** |

---

## Contributing, Security & License

- **Contributing & verification:** See **[CONTRIBUTING.md](CONTRIBUTING.md)** for development setup, contract test suites, and open-source repository boundaries (runtime state, secrets, and workspaces always live on local disk outside Git and synchronized directories).
- **Security:** See **[SECURITY.md](SECURITY.md)** for trust boundaries and vulnerability reporting.
- **License:** Released under the **[MIT License](LICENSE)**.
