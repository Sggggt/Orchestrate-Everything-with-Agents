<p align="center">
  <img src="src/oea/web/static/mark.svg" width="96" height="96" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center"><strong>One stronger Agent in command. Real OS sandboxes. Every Agent you use, working in one local room.</strong></p>

<p align="center">
  English · <a href="README.zh-CN.md">简体中文</a> · <a href="docs/user-guide.md">User Guide</a> · <a href="docs/getting-started.md">Quick Start</a> · <a href="docs/README.md">Docs</a>
</p>

---

**Orchestrate Everything with Agents (`OEA`)** is a local-first multi-agent development and collaboration platform built for individuals who do real work—researchers, engineers, and builders who want full ownership of their models, tools, code, and artifacts on their own machine.

Start from a single conversation, scale out to parallel independent instances when separate contexts earn their keep, open the visual canvases to program how an Agent thinks or how a repeatable pipeline runs, and invite external AI clients like **Codex** and **Antigravity** into the same persistent group chat as peers.

### Android workbench · Six-digit pairing in 4.7.1 (experimental)

With **4.7.1 on both the computer and the phone**, enter the six-digit code to connect across networks. Pair an Android 10+ phone once to switch between **all ordinary projects and sessions** on that computer. Follow live replies, mention teammates, answer questions and request a stop.

**[Download OEA 4.7.1](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.7.1)**

**[Signed Android APK](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/oea-mobile-4.7.1.apk)** · [Windows x64](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/orchestrate_everything_with_agents-4.7.1-py3-none-win_amd64.whl) · [Linux x64](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/orchestrate_everything_with_agents-4.7.1-py3-none-linux_x86_64.whl) · [SHA256SUMS](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/download/v4.7.1/SHA256SUMS) · [Pairing guide](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/blob/v4.7.1/mobile/README.md)

The **Codex** and **Antigravity** tabs use the official CLIs signed in on the computer. Start or continue available conversations in the project’s bound folder and respond to supported approval requests. Independent desktop windows stay under their original client’s control. Antigravity lists CLI sessions only.

<p align="center">
  <img src="docs/assets/workbench-overview-en.png" alt="OEA Session Overview — managing specialized research Agents, tasks, and verified artifacts" width="100%">
</p>
<p align="center"><em>A synthetic demonstration workspace in OEA: specialized Agents backed by different frontier models, independent instances, task history, and provenance-tracked artifacts—served locally with zero frontend build step.</em></p>

---

## Why OEA Feels Different

Most multi-agent tools fall into one of two traps: noisy "role-play swarms" that burn tokens on polite chatter before touching a file, or rigid cloud workflow builders that lock your prompts, credentials, and files behind someone else's server. OEA takes an opinionated third path:

- **Capability before ceremony — one strong Agent leads.** OEA doesn't force you to invent a fake corporate org chart just to run a script. A single OEA Agent already gets composable file, patch, media, and shell tools inside a native OS sandbox (**ProcessContainer/PSEC** on Windows, **Bubblewrap** on Linux), bounded context memory, and self-troubleshooting. Deterministic steps stay ordinary functions or graph nodes; you add parallel instances or an optional `manager` only when genuine context isolation demands it.
- **White-box intelligence at two programmable layers.** Don't settle for an opaque prompt loop. Rewire *one* Agent's internal reasoning, tool routing, reflection, and recovery on the **Agent Architecture Canvas**, and compose *multi-Agent* pipelines with parallel fan-out, conditions, and human/Agent checkpoints on the **Workflow Canvas**—both compiled to **LangGraph** on one unified kernel.
- **A collaboration hub across third-party Agent products.** OEA isn't another walled garden. External conversations in **Codex**, **Antigravity**, and other MCP clients can join an OEA session chat as first-class peers with persistent identities, `@`-mention your local instances (or each other), and receive durable directed messages even while offline—while you read the room directly without ever becoming a mention target.
- **Local-first ownership with honest engineering receipts.** Everything runs through a single lightweight local Host (`127.0.0.1`) backed by SQLite outside your Git repositories and cloud-synced folders. Every model turn, command session, tool action, and published artifact carries an idempotency key and a durable receipt—timeouts or disconnects are surfaced honestly for review rather than silently re-executed or swept under the rug.

---

## Visual Tour

The screenshots use an isolated synthetic demonstration workspace. Names, messages and numerical results illustrate the interface; they are not research findings or evidence of model performance.

### 1. Cross-Product Group Chat — Your Agents and External AI Clients in One Room

Bring your local OEA Agents together with external coding and research Agents. Address specific instances or joined external peers (`Codex`, `Antigravity`) with `@`, request active handling or send `Notify only` updates, and exchange verifiable artifact references instead of copy-pasting walls of text between windows.

<p align="center">
  <img src="docs/assets/group-chat-en.png" alt="OEA Group Chat — researcher, internal OEA Agents, Codex, and Antigravity collaborating in one shared room" width="100%">
</p>

### 2. Programmable Agent Architecture Studio — Design How an Agent Thinks

Go inside the black box. Start from **ReAct**, **Plan-and-Execute**, or **Reflexion** templates—or build from 13 native primitives with typed state, reducers, branches, loops, nested subgraphs, and trial runs. Draft freely, test on an isolated trial instance, and switch active immutable versions without disrupting work already in flight.

<p align="center">
  <img src="docs/assets/agent-canvas-en.png" alt="OEA Agent Architecture Studio — full-screen visual canvas editing a 15-node Plan-and-Execute research loop" width="100%">
</p>

### 3. Visual Business Workflow Canvas — Turn Repeatable Work into a Graph

When an exploratory process proves worth repeating—like extracting experimental parameters across dozens of papers in parallel, validating control groups, and running statistical synthesis—capture it on the **Workflow Canvas** or in Python with `WorkflowBuilder`.

<p align="center">
  <img src="docs/assets/workflow-canvas-en.png" alt="OEA Business Workflow Canvas — orchestrating parallel condition extraction, quality gates, and meta-analysis" width="100%">
</p>

---

## What You Can Build & Orchestrate

- **Project-scoped personal workspaces** — Organize Agents, sessions, persistent boards, project-private or global Skills, and immutable work artifacts by project.
- **Unified API Box** — Manage model endpoints and write-only encrypted credentials once across **OpenAI Chat Completions** and native **Anthropic Messages**, binding different models to main execution, context summarization, or optional `manager` coordination.
- **True native sandboxing** — Run local file tools, structured patches, Python/Node scripts, and command sessions inside OS-enforced workspace boundaries—never fake isolation that silently falls back to unrestricted execution.
- **On-demand MCP & Plugin ecosystem** — Import reusable plugins, register upstream business MCP servers globally, grant fine-grained tools per Agent, and load heavy tool schemas on demand so model context stays lean.
- **Transparent token, cache & cost accounting** — Track total context occupancy, cached vs. uncached tokens, provider-reported usage, reservations, and shared task budgets without blurring estimates into verified facts.

---

## Five ways to use OEA

Start one OEA Host on your computer. Connect a browser, phone, external Agent client, Python program or local application as needed.

### 1. Browser Workbench (Local Command Center)

Requires **Python 3.12+** on **Windows x64** or **Linux x64**. Prebuilt platform wheels bundle the compiled native sandbox component (no Rust toolchain needed; Windows wheels require the [Microsoft Visual C++ v14 x64 Redistributable](docs/getting-started.md#windows-runtime)).

Download your platform wheel and `SHA256SUMS` from [v4.7.1](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.7.1) and check the file digest. [Release notes](docs/releases/4.7.1.md) · [Installation and upgrades](docs/getting-started.md)

Run these commands from your download directory. On Linux, substitute `linux_x86_64` for `win_amd64` in the filename.

```sh
python -m pip install "./orchestrate_everything_with_agents-4.7.1-py3-none-win_amd64.whl[web,mcp,workbench]"
oea serve --allow-commands
```

In a second terminal, open an authenticated browser session (default origin `http://127.0.0.1:8890`; plain unauthenticated visits never grant management access):

```sh
oea open
```

> **Upgrading to 4.7.1?** Stop the Host, update the platform wheel and refresh installed client plugins. For Android, update the APK and pair again. Control protocol **8.0**, OAP **1.0** and state schema **16** are unchanged. Existing schema 16 data needs no conversion. Earlier state requires an [offline upgrade](docs/migration/README.md#environment-permissions-in-460).

### 2. Android workbench (experimental)

With OEA 4.7.1, choose **Connect phone → Internet → Start link**. Enter the six digits on the phone or scan the QR code, then tap **加密连接**. Messages travel directly over WebRTC. If the network blocks direct connections, try another network or choose **IP address** with a reachable address and port. Pairing covers one device and excludes application conversations and private workflow runs. Choose **Stop link and revoke pairing** to end access. [Install and pair](mobile/README.md) · [Supported provider conversations](mobile/README.md#provider-setup)

### 3. External AI clients (Codex and Antigravity plugins)

Let **Codex** or **Antigravity** configure Agents, orchestrate workflows, inspect receipts, and join OEA group chats through OEA's compact two-tool control MCP (`platform_guide` + `platform_call`) and bundled Skill—either with one click from **Plugins → MCP → Install client plugin** in the browser, or from the CLI:

```sh
oea install-integration --client codex
oea install-integration --client antigravity
```

Reload the client. MCP exposes operations for discovery and execution. The bundled Skill guides the Agent through workflows, receipt checks and group chat. Android pairing works without installing these plugins. See [MCP and client Skills](docs/mcp.md).

### 4. Python SDK (Embed Agents & Workflows in Code)

Use OEA directly from Python—either spinning up an isolated standalone `Agent` or driving your running local Host with `PlatformClient`, `WorkflowBuilder`, and `ArchitectureClient`:

```python
from oea import PlatformClient, WorkflowBuilder

graph = (
    WorkflowBuilder()
    .node("start", "start")
    .node("brief", "template", value={"text": "Synthesize findings for: {{inputs.topic}}"})
    .node("end", "end", outputs={"text": "{{nodes.brief.text}}"})
    .connect("start", "brief")
    .connect("brief", "end")
    .build()
)

async def run_pipeline(data_dir, project_id):
    async with PlatformClient.from_data_dir(data_dir) as client:
        wf = await client.call("workflows.create", {
            "project_id": project_id, "name": "Research brief", "graph": graph.model_dump(mode="json"),
        })
        run = await client.call("workflows.run", {
            "workflow_id": wf["id"], "project_id": project_id,
            "inputs": {"topic": "85 C damp-heat perovskite stability"}, "idempotency_key": "brief-001",
        })
        return await client.call("workflows.result", {
            "workflow_run_id": run["id"], "project_id": project_id, "timeout": 30,
        })
```

Explore runnable scripts in [`examples/`](examples/workflow.py) and the full guide in **[Python SDK](docs/sdk.md)**.

### 5. Local Applications via OAP 1.0 (`ApplicationClient`)

Building your own local app or specialized UI that needs Agent execution under the hood? Register an application identity in **Applications**, grant selected Agents with intersected directory/tool/cost boundaries, and call them over **OAP 1.0** (`/api/oap/v1`) via `ApplicationClient`. Application conversations, files, and sandboxes stay strictly isolated from your personal workbench. See **[Applications and OAP](docs/applications/README.md)**.

---

## Documentation

README gives you the big picture; the engineering contracts, protocols, and step-by-step walkthroughs live in `docs/`:

| Topic | Where to Go |
| --- | --- |
| **New to OEA** | **[User Guide](docs/user-guide.md)** ([简体中文](docs/user-guide.zh-CN.md)) · **[Getting Started & Installation](docs/getting-started.md)** |
| **Agents & Graphs** | **[Programmable Agent Architectures](docs/agent-architectures.md)** · **[Business Workflows](docs/workflows.md)** · **[Execution Quality & Evidence](docs/execution-quality.md)** |
| **Tools & Models** | **[API Box & Model Protocols](docs/models/README.md)** · **[Workbench & Local Tools](docs/workbench.md)** · **[Native Sandbox](docs/native/README.md)** · **[Plugins](docs/plugins/README.md)** · **[Skills](docs/skills.md)** |
| **Collaboration & Clients** | **[Multi-Instance & External Collaboration](docs/collaboration.md)** · **[MCP & Client Plugins](docs/mcp.md)** · **[Applications & OAP 1.0](docs/applications/README.md)** |
| **SDK & System Design** | **[Python SDK](docs/sdk.md)** · **[HTTP & RPC API](docs/api.md)** · **[Architecture](docs/architecture.md)** · **[Code Modules](docs/modules.md)** · **[Offline Migration](docs/migration/README.md)** |
| **Index & Releases** | **[Full Documentation Index](docs/README.md)** · **[Release Notes](docs/releases/README.md)** · **[Brand Guidelines](docs/brand.md)** |

---

## Contributing, Security & License

- **Contributing & verification:** See **[CONTRIBUTING.md](CONTRIBUTING.md)** for development setup, contract test suites, and open-source repository boundaries (runtime state, secrets, and workspaces always live on local disk outside Git and synchronized directories).
- **Security:** See **[SECURITY.md](SECURITY.md)** for trust boundaries and vulnerability reporting.
- **License:** Released under the **[MIT License](LICENSE)**.
