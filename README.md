<p align="center">
  <img src="src/oea/web/static/mark.svg" width="96" height="96" alt="Orchestrate Everything with Agents logo">
</p>

<h1 align="center">Orchestrate Everything with Agents</h1>

<p align="center">Your agents. Your tools. Your orchestration.</p>
<p align="center">English · <a href="README.zh-CN.md">简体中文</a></p>

Orchestrate Everything with Agents is a lightweight multi-agent development and collaboration platform for individuals. Develop and orchestrate anything within the framework: your own Agents, tools, code, models and workflows, brought together in a workspace on your computer. Start with a conversation, turn repeatable work into a graph, and keep each Agent's context independent while they work toward a shared goal. Of course, if you feel like it, you can let your ChatGPT control it all.


API Box supports native Anthropic Messages and OpenAI Chat Completions through the same [model configuration](docs/models/README.md#wire-protocols). Existing connections default to OpenAI. Protocol-four and earlier installations require the [offline state upgrade](docs/migration/README.md). Protocol-five schema-nine state needs no further migration. [Plugins](docs/plugins/README.md) continue to use the same capability and execution contracts.

Plugins and upstream MCP registrations are global, while standalone Skills can be private to a project. The client-neutral MCP access setting is `expose_to_controller`. See [client plugin installation](docs/mcp.md) and the [offline state upgrade](docs/migration/README.md#directed-messages).

**OEA 4.3.0** adds isolated workflow domains, complete-result handoff and node-owned assistants; see [change notes](docs/releases/4.3.0.md). It uses control protocol 6.0, state schema 11, business workflow format 2 and OAP 1.0.

## What you can build

- **Personal Agent workspaces.** Organize Agents, conversations, instructions and skills by project.
- **Your own execution logic.** Edit [Agent architectures](docs/agent-architectures.md) from ReAct, Plan-and-Execute or Reflexion templates, or register a Python graph or protocol-6 process Agent. LangGraph drives Agent and business execution.
- **Independent parallel instances.** Reuse configurations with separate contexts, stable work directories, ordered results and cancellation along actual ownership.
- **Reusable workflows.** Compose Agent, map, condition, template, function, subgraph, wait and end nodes, including loops and parallel joins. Every workflow belongs to one project.
- **Tools and work artifacts.** Register MCP services, grant selected tools, exchange complete collaboration messages and keep session files with source attribution and downloadable references.
- **Practical work tools.** Grant file edits, images, artifacts and explicitly authorized local commands through one [workbench](docs/workbench.md), with optional external language environments.
- **Durable local execution.** Keep task receipts, checkpoints, run history and backups outside the source tree, with explicit cancellation and uncertain-outcome handling.
- **MCP control.** Connect a compatible client through two compact tools and a focused Codex skill. The browser remains available for configuration and observation.

The frontend is served directly from local assets, with no build step. Settings, messages, receipts and artifacts share the SDK services. Defaults are direct management and one ordinary instance per Agent. Only an explicit user request selects manager mode; OEA owns each manager’s graph and management capabilities, while duties and personalization remain editable.

## Run locally

Use Python 3.12+ and download the latest published platform wheel from the [4.3.0 release](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases/tag/v4.3.0). Source builds use the [native packaging procedure](docs/native/README.md#build-and-package). Windows x64 uses win_amd64 and Linux x64 uses linux_x86_64; installing a matching wheel needs no Rust compiler.

MSVC-built Windows wheels also need the [Microsoft Visual C++ v14 x64 runtime](docs/getting-started.md#windows-runtime).

If you are upgrading an existing installation, follow the [update instructions](docs/getting-started.md#update-tool) before starting 4.3.0.

```sh
python -m pip install "./orchestrate_everything_with_agents-4.3.0-py3-none-win_amd64.whl[web,mcp,workbench]"
oea serve --allow-commands
```

On Linux, use the downloaded `linux_x86_64` wheel filename instead. Run `oea open` in another terminal to open the authenticated workbench. The first-launch origin is **http://127.0.0.1:8890**; a plain page visit does not grant management access. Keep state on local disk outside source and synchronized folders. The Windows installer also accepts `-Wheel` to prepare a managed environment and launchers. See [installation](docs/getting-started.md) for direct downloads, system prerequisites and source development.

Configure project directory/network defaults, add model connections and credentials to API Box, then select an Agent's model reference and capabilities. Start with one capable Agent and add independent instances when the work needs separate context or responsibility. Managers are optional; main and summary models can be configured independently.

Local tools default to the [native sandbox](docs/native/README.md): PSEC on Windows and Bubblewrap on Linux. Unavailable capabilities fail explicitly. Commands and process Agents also require the host's `--allow-commands` grant. Explicit `trusted` mode provides no OS isolation. Startup creates no demonstration work or model calls.

## Orchestrate with Python

Install the [SDK in your application's Python environment](docs/getting-started.md#sdk-installation) before running Python examples.

```python
from oea import PlatformClient, WorkflowBuilder

graph = (
    WorkflowBuilder()
    .node("start", "start")
    .node("format", "template", value={"text": "Hello, {{inputs.name}}."})
    .node("end", "end", outputs={"text": "{{nodes.format.text}}"})
    .connect("start", "format")
    .connect("format", "end")
    .build()
)

async def run(data_dir, project_id):
    async with PlatformClient.from_data_dir(data_dir) as client:
        workflow = await client.call("workflows.create", {
            "project_id": project_id, "name": "Hello workflow",
            "graph": graph.model_dump(mode="json")})
        receipt = await client.call("workflows.run", {
            "workflow_id": workflow["id"], "inputs": {"name": "world"},
            "idempotency_key": "hello-run-001", "project_id": project_id})
        return await client.call("workflows.result", {
            "workflow_run_id": receipt["id"], "project_id": project_id,
            "timeout": 10})
```

Use an existing project's ID and the host's external data directory. Keep a key when recovering the same request; choose a new run key for a new intended execution. The executable [workflow example](examples/workflow.py) and [Agent examples](examples/model_agent.py) cover the next steps.

## Let a client operate the workspace

Install the complete [Codex plugin](integrations/codex/README.md) or [Antigravity plugin](integrations/antigravity/README.md) to load MCP and Skill together. OEA itself remains a separate local installation.


```sh
oea install-integration --client codex
oea install-integration --client antigravity
```

After installing OEA, use **Install client plugin** on the workbench MCP page, or run `oea install-integration --client codex` or `--client antigravity`. Both install MCP and the full Skill together; reload the client afterward. No script or configuration copying is needed. See [MCP and client plugins](docs/mcp.md). The bridge continues to expose platform_guide and platform_call on the existing Host.

## Documentation

External application backends can call authorized Agents through
[OAP 1.0](docs/applications/README.md). Manage application credentials and Agent
grants in **应用接入**, then use `ApplicationClient` for isolated conversations,
uploads, execution, event streams and results. Application business records stay
outside the normal workbench.

Read the **[User Guide](docs/user-guide.md)** for concepts, a first task, browser operations, tools, collaboration, workflows and troubleshooting. Also available in **[简体中文](docs/user-guide.zh-CN.md)**.

[Documentation index](docs/README.md) · [Getting started](docs/getting-started.md) · [SDK](docs/sdk.md) · [Workflows](docs/workflows.md) · [MCP and skills](docs/mcp.md) · [API](docs/api.md) · [Architecture](docs/architecture.md) · [Module interfaces](docs/modules.md) · [Brand](docs/brand.md)

Runtime state belongs on a local disk outside Git repositories and synchronized folders. Connect to an existing host with `PlatformClient`; one Host owns each state directory. Native commands and process Agents use the configured sandbox; explicit trusted execution and in-process function tools run with host authority. Context, action receipts and native graph checkpoints retain their own data ownership during recovery.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and checks, and [SECURITY.md](SECURITY.md) for sensitive reports. The repository includes generic automated contract tests and source fixtures, with no populated workspace or generated test output.

Licensed under [MIT](LICENSE). This source version uses control protocol 6.0 and state schema 11. Stop an existing host and use the [offline migration](docs/migration/README.md#manager-roles) before upgrading protocol-four/five state. Product, protocol, graph format and upstream SDK versions are independent; source, built packages and the running installation are verified separately.
