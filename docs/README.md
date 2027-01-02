# Documentation

[OEA 5.2.4](releases/5.2.4.md) uses control protocol 9.0, state schema 21, OAP 1.0 and MXC SDK 1.0.1. See the [usage center](budgets/README.md#usage-center), [peer collaboration](peer/README.md), [device and sharing controls](peer-ui.md) and [offline upgrades](migration/README.md#peer-collaboration-in-500).

The [Android workbench](../mobile/README.md) uses [direct-link protocol 4](mobile.md). Upgrade both devices. Earlier mobile protocols require a fresh invitation. See the [release notes](releases/5.2.4.md), [downloads](getting-started.md#quick-install), [update instructions](getting-started.md#update-tool) and [uninstall options](getting-started.md#uninstall).

Start with the **[User Guide](user-guide.md)** or **[中文用户指南](user-guide.zh-CN.md)** for a complete path from installation and a first task to tools, collaboration, workflows and troubleshooting. Use the focused guides below for more detail.

| Guide | What it covers |
| --- | --- |
| [User Guide](user-guide.md) · [中文用户指南](user-guide.zh-CN.md) | Concepts, browser walkthroughs, SDK/MCP entry points, results, maintenance and troubleshooting |
| [Getting started](getting-started.md) | Offline desktop installers, Python SDK environments, local storage and first project |
| [Android workbench](../mobile/README.md) · [Direct-link protocol](mobile.md) | Pair and revoke a phone, follow tasks, answer questions and open supported third-party conversations |
| [Python SDK](sdk.md) | Remote clients, owned hosts and isolated Agent processes |
| [API Box and model protocols](models/README.md) | Shared model references, OpenAI Chat Completions, Anthropic Messages and streaming contracts |
| [Agent architectures](agent-architectures.md) | Editable ReAct, Plan-and-Execute and Reflexion graphs, drafts, binding and recovery |
| [Workbench](workbench.md) | File/image tools, local programs, environment readiness and command receipts |
| [Workflows](workflows.md) | Canvas, nodes, variables, versioning and run lifecycle |
| [Collaboration](collaboration.md) | Direct and collaborative modes, main/manager models, root authority and handover |
| [MCP and client Skills](mcp.md) | Connect Codex, Antigravity or another MCP client, discover operations and install the supplied Skill |
| [Plugins](plugins/README.md) · [Build an MCP and Skill package](plugins/packages.md) · [工具与 Skill 插件开发指南](plugins/packages.zh-CN.md) | Install the [text counter](../examples/plugin-text-count/), configure connections, bind an Agent and publish a catalog |
| [Agent Provider v2](plugins/agent-providers.md) · [第三方 Agent 插件开发指南](plugins/agent-providers.zh-CN.md) | Connect desktop, group mentions and Android with [Example Chat](../examples/provider-example-chat/) or try all six optional capabilities in [Text Review](../examples/provider-text-review/) |
| [Skills and execution policies](skills.md) | Shared Skill packages, Agent associations and task-scoped constraints |
| [Result requirements and execution evidence](execution-quality.md) | Delivery checks, retained partial results, stage timings and classified model errors |
| [Operations and guidance](operations.md) | Active diagnostics, passive receiving, Agent reports and checked guidance |
| [API](api.md) | HTTP, RPC, events and transport contracts |
| [Applications and OAP](applications/README.md) | Application identities, Agent grants, isolated conversations and the application client |
| [Architecture](architecture.md) | Runtime, persistence, execution and trust boundaries |
| [Brand](brand.md) | Name, logo and visual identity |

Project introductions: [English](../README.md) · [简体中文](../README.zh-CN.md).

For changes, see [contributing](../CONTRIBUTING.md). For sensitive reports, see [security](../SECURITY.md).

[Code modules and interfaces](modules.md) · [Offline migration](migration/README.md) · [Release notes](releases/README.md)

External identities use persistent registration numbers in the .oea environment: reuse an existing free account first, and register only when existing numbers are occupied. Subagents follow the same rule. Chat history lists one member per account, retains departed members as disabled “left” entries, and never uses conversation hashes as labels. Users read chat directly without being mention recipients. See the [registered identity contract](collaboration.md#registered-external-identities).
