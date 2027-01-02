# Plugins

| What do you want to build? | Start here | Working example |
| --- | --- | --- |
| Give an OEA Agent a tool, reusable instructions or both | [Package guide](packages.md) · [工具与 Skill 插件开发指南](packages.zh-CN.md) | [Text Count](../../examples/plugin-text-count/) |
| Bring an existing product's conversations to the workbench and Android | [Agent Provider v2](agent-providers.md) · [第三方 Agent 对话插件开发指南](agent-providers.zh-CN.md) | [Example Chat](../../examples/provider-example-chat/) and [Text Review](../../examples/provider-text-review/) |
| Let an external client operate OEA and identify an existing conversation | [Control MCP](../mcp.md) · [客户端接入](../../integrations/README.zh-CN.md) | [Client integrations](../../integrations/README.md) |
| Call approved OEA Agents from an application with its own UI | [OAP](../applications/README.md) | [Application client](../../examples/application_client.py) |

OEA plugins package global MCP connections, global Agent Skills and declared OEA capabilities. Packages use Agent Plugins 1.0.0: a root `plugin.json`, optional `mcp.json` and `skills/`, with OEA-specific declarations under `extensions`. Native operations are implemented by the OEA SDK; packages cannot load arbitrary host code. Plugins and MCP registrations are global across all projects; any Skill owned or referenced by a plugin must also remain global.

The workbench groups installed plugins, standalone MCP and standalone Skills under Plugins. Select a plugin name or **Plugin settings** in its menu to open settings. You can toggle the plugin, inspect components and edit its MCP connection. Third-party packages support source updates. Installing a package does not grant it to every Agent: bind capabilities explicitly, and current revocation applies before each action. Plugin Creator assembles reusable packages; Agent Factory creates project Agents within its grant.

Wrapping a third-party MCP never edits its original configuration or remote server. Existing registrations may be referenced. Editing a referenced connection through a plugin creates a plugin-owned copy and changes only that binding. Removing a plugin retains independently registered components and original files.

Authenticated external Agents manage plugins through the same typed operations as the browser. The control MCP remains an external client connection exposing `platform_guide` and `platform_call`; do not register it as an upstream business MCP. Exact parameters are discoverable from the shared registry.

OEA models, probes and created Agents use the existing Run budget and child-work inheritance. Native conversation turns use the external product’s own account and usage policies. A provider wake does not create an OEA Run.

The workbench imports a folder, ZIP upload or pinned Git source and previews contents before installation. Catalog sources accept a selected JSON file or HTTPS address; browser export uses the system dialog. MCP onboarding imports selected registrations from an existing client or local `mcp.json`, excluding the OEA control bridge. **Install client plugin** directly installs the complete Codex or Antigravity MCP + Skill plugin through the shared installer. A differing existing integration requires confirmation before backed-up replacement. Reload the client after installation. CLI users retain `oea install-integration --client codex` and `--client antigravity`; both preserve unrelated settings.

## Conversation providers

[Build and install the DeepSeek Harness, Hermes Agent and Claude Code integrations](../../integrations/README.md) · [中文安装说明](../../integrations/README.zh-CN.md)

Product implementations live in [integrations](../../integrations/). The release-owned [catalog](../../integrations/catalog.json) selects the bundled providers, client discovery paths and configuration mappings. The wheel installs these resources under `oea-integrations/` beside the Python package. Adding a third-party provider through the workbench uses a managed copy and leaves the trusted catalog unchanged.

The Host reads declarations and communicates with each provider worker over OEA Agent Provider v2 JSONL. Native protocol details stay in the adapter. ACP, app-server and stream-json serve different clients. MCP provides control operations and Skills provide instructions. A provider runs as the desktop user in a separate process. This separates process failures but provides no OS sandbox. A client connected to the local management MCP can exercise its granted control operations. Review executable plugins and local MCP commands before installing.

[中文开发指南与通用模板](agent-providers.zh-CN.md) · [Installable example](../../examples/provider-example-chat/)

[Agent Provider v2](agent-providers.md) connects group mentions, the desktop workbench and Android to native conversations. The bundled Codex, Antigravity and Claude Code plugins and installed third-party adapters share the plugin lifecycle. Disabling or replacing a provider closes its workers and invalidates existing routes. A provider can declare isolated launch modes for new conversations. The workbench lists client installers only for trusted bundles with a client integration declaration. A client-side OEA MCP integration supplies the native identity for an external login and the tools to reply.

For [cross-device conversations](../api.md#cross-device-conversations), OEA 5.2.4 also recognizes the [official Harness and Hermes 2.3.0 packages](../../integrations/README.md#conversation-providers). The `supported_providers` field in `peers.list` identifies eligible registrations. Each provider starts private. A client login, an enabled plugin and a sharing grant are separate requirements. [Check compatibility](../peer/compatibility.md) before changing the adapter or native client for an existing remote conversation.

## Official creation guidance

OEA includes Agent Factory 1.3.9 and Plugin Creator 1.3.10. Both Skills request handling by default for directed messages. A notice does not wake an idle recipient, so reserve it for information that needs no follow-up. They use the Host’s current operations and tool schemas. Work originating from a collaborator, including derived work, has no access to either creation tool. Chat and group mention grants apply independently to existing assistants. OEA assigns private workspaces on first use. Leave `workspace.work` out of generated declarations. Specify business directory grants separately. The Codex and Antigravity client integrations have independent installation paths and follow the product version.

Agent Factory defaults to direct group chat and one ordinary instance per Agent, with manager=None and no manager-model question. Only an explicit user request selects manager mode. If a manager is requested, confirm its authorized model or an existing explicit choice. Its graph and management capabilities are fixed by OEA; editable instructions contain duties and personalization rather than platform capability rules.

The factory distinguishes definition creation, ordinary-instance creation, assignment and verified delivery. First manager creation requires two ordinary business instances of the same Agent/session, no existing manager and collaborative mode; an authorized controller creates it. Manager mode itself does not require a manager. Generated Skills retain these defaults and explain reply_to + mentions/agent_mentions for delivered replies. Configuration-only requests start no work. Plugin Creator builds a local reference package; portable export remains a controller operation that excludes credentials and private configuration.

Bundled Skill source updates are adopted by the registered Skill's `skills.refresh` and expected revision, preserving existing bindings, enablement and older accepted versions. The official plugin identities, operation contracts and package format are unchanged by these instruction updates.

## Module boundaries

`contracts.py` defines package identities and built-in declarations. `packages.py` performs filesystem preparation and portable export without Host or database access. `catalog.py` owns explicit directory refresh and cached discovery. `bindings.py` computes scoped grants and pins accepted components. `service.py` coordinates lifecycle transactions through the existing MCP, Skill and Agent services; `factory.py` supplies run-authorized creation and packaging tools. Host only composes these services.

Updates preserve an accepted Run's component identities while later tasks use the new package. Disabling a plugin revokes subsequent calls to both accepted and current components. Shared registration and ownership changes commit in one transaction. Local wrapping uses existing references; portable export emits configuration templates without local endpoints, credentials or executable paths.
