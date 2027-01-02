# DeepSeek Harness, Hermes Agent and Claude Code

[中文](README.zh-CN.md) · [Agent Provider v2](../docs/plugins/agent-providers.md) · [MIT license](../LICENSE)

Install the **conversation provider** on the computer running OEA to open private chats and handle directed group requests from the workbench or Android. Install the **client plugin** to give a native client OEA's control MCP and orchestration Skill. These are separate installation choices.

| Product | OEA provider | Client source |
| --- | --- | --- |
| DeepSeek Harness | [Optional ACP adapter](deepseek-harness/provider/provider.py) | [Desktop MCP row](deepseek-harness/client/cordis.patch.yml) and [installer](deepseek-harness/install_harness.py) |
| Hermes Agent | [Optional ACP adapter](hermes/provider/provider.py) | [Agent Plugins manifest](hermes/client/plugin.json) and [MCP](hermes/client/mcp.json) |
| Claude Code | [Built-in stream-json adapter](claude-code/provider/provider.py) | [Claude plugin and MCP](claude-code/client/.claude-plugin/plugin.json) |

The [trusted catalog](catalog.json) also bundles the [Codex](codex/provider/provider.py) and [Antigravity](antigravity/provider/provider.py) providers. Their clients use [Codex installation](codex/README.md) and [Antigravity installation](antigravity/README.md). Providers are separate worker processes running as the desktop user. Only install code you trust.

## Download the release bundle

Use the [matching release](https://github.com/Sggggt/Orchestrate-Everything-with-Agents/releases) or build from this source revision. Import the provider ZIP from `packages/`. Install the corresponding client files to call OEA from a native app.

## Build from source

From the repository root, use Python 3.12 or later and choose a new output directory outside the checkout.

```sh
python -B scripts/build_agent_plugins.py --output ../oea-plugins
```

The [builder](../scripts/build_agent_plugins.py) assembles two self-contained ZIPs with checksums in `packages/` and three client directories in `clients/`. It includes the [shared ACP implementation](acp/acp.py), the existing ACP activity and approval adapters, and the [public Skill library](codex/oea/skills/orchestrate-everything-with-agents/SKILL.md). Only the listed source files are used. Install the assembled outputs. The source subdirectories alone lack shared components.

## Conversation providers

OEA 5.2.4 includes the Codex, Antigravity and Claude Code providers. Sharing DeepSeek Harness or Hermes for either type of [cross-device conversation](../docs/releases/5.2.4.md#compatible-main-conversations) requires the **2.3.0** provider ZIP from this release. Earlier 2.x installations are limited to local use. Updating ends current logins and preserves conversation records. Sign back in after the update. The Host checks the package fingerprint against its trusted catalog. Custom or modified adapters stay local. See [cross-device conversations](../docs/api.md#cross-device-conversations) and [phone approvals](../docs/mobile.md#provider-operations).

1. Start OEA 5.2.4 with MCP support on the computer. Configure a model in the native client. On Windows, Harness uses the per-user desktop installation. Other systems need `dsh` on PATH. Hermes requires the native `hermes` executable with ACP support. Claude Code uses its own CLI.
2. In **Build → Plugins**, import `packages/provider-deepseek-harness-2.3.0.zip` or `packages/provider-hermes-2.3.0.zip`. Check that it is enabled. Use **Update plugin** for an existing registration. Claude Code already ships with OEA.
3. Bind a local project directory. Open **Other agents** on the computer or **外部智能体** in a session on the paired phone. Select a product and start a private conversation. Select **Join group** to use an available group identity. Request work by mentioning that registration in the group. Sign out to release it while keeping the conversation listed.

The ACP workers run under the desktop user's account. Sending requires the Host command grant. Native tool permissions still apply. Harness follows its ACP or default model selection. OEA saves its displayed messages because ACP resume does not replay them. Hermes uses its current configuration and replays native history. Image support and selectable controls depend on the client and model.

## Native model connections

**Cross-device work is experimental.** Choose the model connection on the computer where the program runs. The native client handles sign-in, API access and billing. OEA does not copy the login file, test API keys, forward model requests or switch payment methods. Keep work permissions and tools on the project computer. A failed compatibility check stops the launch. See the [exact program builds](../docs/releases/5.2.4.md#compatible-main-conversations).

| Program | Setup on the program computer |
| --- | --- |
| Codex | Use the base configuration with ChatGPT sign-in, native API login or a supported named Responses provider. The provider can reference its own `env_key` or use native OpenAI authentication. A selected configuration profile, global endpoint override or custom `environments.toml` prevents isolation. |
| Claude Code | Keep native sign-in or API settings in the user configuration or launch environment. [Safe mode](https://code.claude.com/docs/en/cli-reference) and the project MCP catalog keep local project settings, hooks and work tools out of the session. A native summary may reference the local transcript path. The project grants no access to that file. |
| Antigravity | Use the connection already selected in the [CLI](https://antigravity.google/docs/cli/reference/). For Gemini API use, check the native `modelProvider` setting. A key alone may leave Google sign-in active. The ACP process disables auto-update and isolates global hooks and MCP. On Windows the OEA data directory must be on the same volume as the user's home directory. |
| DeepSeek Harness | Select the built-in `deepseek-account` or `deepseek-official` provider. An explicit ACP selection takes precedence over the desktop or terminal default. The native client owns credential lookup. Custom credential services and third-party model plugins are unavailable in a projected workspace. |
| Hermes Agent | Set the model and provider in the native Hermes profile or supported environment variables. The isolated Hermes SDK process resolves the route and keeps session state and memory separate. Routes that start external programs, including the Codex app-server route, are unavailable. |

**Codex on systems without symbolic links.** For a file-based login, Codex normally reads its own credentials through a temporary symbolic link. If the system prevents this, use [the one-time login commands](../docs/releases/5.2.4.md#codex-sign-in) in a separate terminal with the same account and workspace. Leave the Host's normal `CODEX_HOME` unchanged.

Only Codex, Harness and Hermes support native subagents in this mode. Claude Code and Antigravity disable subagents and background execution. After a build or adapter change, use synchronized history to review earlier work if the original thread cannot resume.

## Client plugins

Keep the `oea` command on PATH and the local Host running. The following paths are relative to the output directory.

- **DeepSeek Harness** — Launch the app once, quit it, then run `python -B install_harness.py` for an unmodified desktop profile. For a custom profile, append the [insert entry](deepseek-harness/client/cordis.patch.yml) to the existing patch list in `$DSH_HOME/profiles/desktop/cordis.patch.yml` and copy the Skill from `clients/deepseek-harness/oea/skills/` to `$DSH_HOME/skills/`. The default home is `~/.dsh`. Preserve unrelated entries.
- **Hermes Agent** — Copy `clients/hermes/oea` into the active Hermes profile's `plugins` directory, then run `hermes plugins enable oea`. Use `hermes config path` to find the profile. Start a new session.
- **Claude Code** — Run `claude plugin validate ./clients/claude-code/oea --strict` and start `claude --plugin-dir ./clients/claude-code/oea`. This loads the plugin for that invocation. See the [Claude Code plugin reference](https://code.claude.com/docs/en/plugins/manifest-reference).

Ask the client to discover `host.status` using `platform_guide` and call it with `platform_call`. Expect control protocol 9.0. For targeted wake-up, start the conversation in OEA. The ACP session's [MCP bridge](acp/bridge.py) attaches the native ID to group calls. A standalone client connection does not identify an arbitrary desktop window. Private replies stay in the private conversation unless the Agent sends a group message.
