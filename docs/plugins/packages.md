# Build an MCP and Skill plugin

[简体中文](packages.zh-CN.md) · [Plugins](README.md) · [Agent Provider v2](agent-providers.md) · [Installable Text Count example](../../examples/plugin-text-count/)

Use `mcp.json` to give an OEA Agent a business tool. Use `skills/` to teach it a procedure. Either component works on its own or alongside the other. To open a product's native conversations and receive group mentions, use [Agent Provider v2](agent-providers.md). Applications with their own UI can call authorized OEA Agents over [OAP](../applications/README.md).

[Try the template](#try-the-template) · [Manifest](#manifest) · [Connections](#connections) · [Skill](#skill) · [Access](#access) · [Distribution](#distribution) · [Operations](#operations) · [Troubleshooting](#troubleshooting)

## Try the template

[Text Count](../../examples/plugin-text-count/) measures Unicode code points and lines locally. You can test it without a model or API key.

| File | Purpose | What to change |
| --- | --- | --- |
| [plugin.json](../../examples/plugin-text-count/plugin.json) | Package identity for installation, updates and grants | Choose your own name, version and description |
| [mcp.json](../../examples/plugin-text-count/mcp.json) | Launch a service | Replace the connection name, executable and arguments |
| [server.py](../../examples/plugin-text-count/server.py) | Expose `count_text(text)` over stdio | Supply your function, argument types, description and return value |
| [SKILL.md](../../examples/plugin-text-count/skills/text-count/SKILL.md) | Explain when and how to use the tool | State the inputs, interpretation of results and failure handling |

1. Copy the folder outside Host state. In a separate Python 3.12+ environment, run `python -m pip install "mcp>=1.30,<2"`. The `python` launched by OEA needs to import `mcp.server.fastmcp`. If it resolves to another interpreter, select this environment's interpreter in the installed plugin settings. Leave the desktop installation's private Python intact.
2. On the computer, open **Build → Plugins → Installed → Add plugin**. Select the directory containing `plugin.json`. Look for one MCP and one Skill in the preview, install and select the plugin name to inspect its components.
3. Discover `count_text`. Use the script below or an authorized tool trial with two lines, `AB` and `C` separated by one LF. Expect `characters=4` and `lines=2`.
4. To use it from an Agent, select the plugin in that Agent's tool settings, save and start a new task. Check the actual invocation and result. For a Skill-only plugin, check instruction loading directly.

## Manifest

OEA uses Agent Plugins 1.0.0. Save text files in UTF-8 and place `plugin.json` directly at the directory or ZIP root.

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  "name": "example-text-count",
  "version": "1.0.0",
  "description": "Count text locally with a stdio MCP tool and a companion Skill."
}
```

| Field | Purpose and constraints |
| --- | --- |
| `$schema`, `name` | Both required. Use the exact schema above. Choose 1–64 lowercase ASCII letters, digits, dots or hyphens. Start and end with a letter or digit. Avoid `..`, `--` and reserved built-in names. |
| `version`, `description` | Strings for the package release and summary. The installed version defaults to `0.0.0`. The Host maintains a separate integer `revision` for edits. |
| `author`, `homepage`, `repository`, `license`, `keywords` | Optional. The author object accepts the strings `name`, `email` and `url`. Use strings for the home page, repository and license, and an array of strings for keywords. |
| `extensions.org.oea` | Combine the declarations below as needed. Extra top-level fields do not create executable entry points. |

To reuse existing global registrations, merge the following fragment into the manifest and replace the sample IDs. Avoid declaring a packaged component under the same name as a reference.

```json
{
  "extensions": {
    "org.oea": {
      "mcp_refs": ["existing-server"],
      "skill_refs": ["existing-skill"],
      "operations": ["projects.list"]
    }
  }
}
```

- `mcp_refs` and `skill_refs` point to existing registrations on this Host. Only global Skills qualify. Editing a referenced MCP connection through the plugin creates a private copy on first write. Other users of the original registration keep their settings.
- `operations` lists dependencies already in the installed SDK registry. It grants no administrator rights and creates no tool or hook. Implement custom actions over MCP. The control bridge exposing `platform_guide` and `platform_call` cannot be its own upstream business service.
- `configuration_required` disables named connections on first installation. `agent_provider` describes a [conversation provider](agent-providers.md). Only a trusted distribution can register a `client_integration` installation profile.

## Connections

`mcp.json` accepts only the schema and `mcpServers`. Each stable key creates a component `mcp:<name>`. Read its actual `server_id` from `plugins.get` → `components`. Choose either transport or include both.

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
  "mcpServers": {
    "text-count": {
      "type": "stdio",
      "command": "python",
      "args": ["-B", "${PLUGIN_ROOT}/server.py"],
      "cwd": "${PLUGIN_ROOT}",
      "env": {"DATA_DIR": "${PLUGIN_DATA}"}
    },
    "service": {
      "type": "streamable-http",
      "url": "https://example.invalid/mcp",
      "headers": {"Accept-Language": "zh-CN"}
    }
  }
}
```

- **stdio** accepts `type`, `command`, `args`, `cwd` and `env`. Supply a bare executable or a packaged executable starting with `./`. Give each argument as a separate string. Environment keys and values are strings. OEA expands `${PLUGIN_ROOT}` to the managed package and `${PLUGIN_DATA}` to a stable data directory for the plugin and connection. Both work in arguments, working directory and environment values. These names are reserved. `cwd` defaults to the package root and must stay within either root. Write mutable state to the data directory.
- **Streamable HTTP** accepts `type`, `url` and an optional string map `headers`. Use HTTPS for remote servers. Plain HTTP is limited to `localhost`, `127.0.0.1` and `::1`. Keep credentials and fragments out of URLs. Bind `Authorization`, `Proxy-Authorization`, `Cookie`, `X-API-Key` and `API-Key` through the local credential settings after installation.
- **First-use configuration**. If distributing the placeholder above, add `"configuration_required": {"mcp:service": ["url", "headers", "credentials"]}` under `extensions.org.oea`. The key selects the disabled component. The list describes the missing settings. Supply the actual endpoint and credential references, then enable and discover it. Omit `service` for a local counter.

The package spelling `streamable-http` becomes `streamable_http` in the installed [MCPServer](../../src/oea/mcp/upstream.py). An installed definition uses a `command` array, `environment`, `environment_refs` and `header_refs`. Limit tools with `allowed_tools` and controller trials with `expose_to_controller`. `session_scope` defaults to `consumer`. Choose `shared` only for deliberate session sharing. `timeout_seconds` defaults to 120. Preserve unchanged fields when editing the definition. See [MCP](../mcp.md).

## Skill

Place each `SKILL.md` in a direct child directory `skills/<name>/`. A Skill-only package needs just this directory and `plugin.json`. A minimal example follows.

```markdown
---
name: text-count
description: Count characters and lines when the user asks to measure supplied text.
---

Use the assigned count_text tool. Preserve user-selected whitespace and line endings.
Report characters and lines. Characters count Unicode code points including line breaks.
If the tool is unavailable, explain the failure and leave the counts unknown.
```

Keep the main file within 64 KiB. Its YAML frontmatter requires nonempty strings `name` and `description`. Keep them within 80 and 640 characters respectively. Optional `license`, `compatibility` and `allowed-tools` are strings. The Host enforces actual tool grants. Move long procedures to `workflows/` and reference material to `references/`. Explain when to load them and keep all files inside the Skill. See [Skill loading and revisions](../skills.md).

## Access

Run this script from an OEA SDK environment against a running local test Host after installing Text Count. Set `PROJECT_ID` to a test project ID. The script tries only the local counter. For programmatic installation, use `plugins.install` from the table below.

```python
import asyncio
import os
from oea import PlatformClient


async def check():
    async with PlatformClient.from_data_dir(consumer_id="text-count-check") as client:
        plugin = await client.call("plugins.get", {"plugin_id": "example-text-count"})
        print(plugin["manifest"]["extensions"]["org.oea"].get("issues", []))
        component = next(c for c in plugin["components"] if c["id"] == "mcp:text-count")
        server = component["server_id"]
        catalog = await client.call("mcp.discover", {"server_id": server})
        assert any(t["upstream_name"] == "count_text" for t in catalog["tools"])
        receipt = await client.call("mcp.call", {
            "server_id": server, "tool_name": "count_text", "project_id": os.environ["PROJECT_ID"],
            "arguments": {"text": "AB\nC"}, "idempotency_key": "text-count-check-1",
        })
        print(receipt["state"], receipt.get("result"), receipt.get("error"))


asyncio.run(check())
```

Keep the same `consumer_id` and key when retrying one request. Use a fresh key for a different input or a new trial. Check `state`, `result.isError`, `result.structured_content` or `content`. For an unknown outcome first read `mcp.call_result` on the original receipt.

Installation is global. Grant the plugin through Agent settings or `plugins.bind` with the **Agent revision**. Accepted Runs pin component identities. Later tasks use the updated package. Revocation or disabling limits subsequent calls. Independently granted services retain their own grants. Manager roles and OAP application calls do not inherit an ordinary instance's business plugins.

## Distribution

- **Update**. Keep the package and connection names, change the package version and choose **Update plugin** in settings. OEA compares the user's changes against previous defaults and merges them into the new defaults. Review conflicts before retrying. To roll back, select the retained previous package in another explicit update. Check the external service and component data separately.
- **Distribute source**. From the Text Count copy run `python -B -m zipfile -c ../text-count.zip plugin.json mcp.json server.py skills` and inspect it with `python -B -m zipfile -l ../text-count.zip`. Include implementation, attribution and dependency instructions. Exclude secrets, private paths, logs and state. The archive may contain up to 5,000 entries and 200 MiB unpacked. Keep symlinks, junctions and escaping paths out. A credential-free HTTPS Git repository URL without a query also works when pinned with `#` and a full 40-character lowercase hexadecimal commit ID.
- **Export installed components**. `plugins.build` defaults to references on the same Host. A controller can select `portable=true` or use `plugins.export` to copy Skill content and produce connection templates that require local configuration. These templates omit arbitrary service files such as `server.py`. Distribute the source ZIP for a complete implementation. See the [separate provider export rules](agent-providers.md#package-layout).
- **Publish a catalog**. Put the following JSON file next to `plugin-text-count/`. Match `id` to the package name to show installation status. Adding the catalog caches entries. Refresh, installation and updates are separate actions. Removing a source keeps installed packages.

```json
{
  "name": "Local examples",
  "plugins": [
    {"id": "example-text-count", "name": "Text Count", "version": "1.0.0", "source": "plugin-text-count"}
  ]
}
```

A catalog accepts up to 2 MiB and 1,000 entries. Each needs `name` and `source` strings. `id`, `description` and `version` are optional. Keep a local catalog outside Host state. Resolve local entry paths within its directory. An HTTPS catalog URL cannot include authentication, query or fragment. Its entries must use pinned HTTPS Git URLs or known `official:<id>` sources.

## Operations

These are the [registered plugin operations](../../src/oea/runtime/host.py). Call `await client.call("plugins.<action>", {...})` or discover individual contracts with `platform_guide` on the control MCP. `?` indicates optional arguments.

| Action | Parameters | Purpose |
| --- | --- | --- |
| `list`, `get` | `cursor?, limit?` or `plugin_id` | Page through registrations or inspect a revision, enablement, components and issues |
| `install` | `source, idempotency_key` | Install a managed copy from a directory, ZIP path or pinned Git source |
| `update` | `plugin_id, source, expected_revision, idempotency_key` | Replace content for the same package using the plugin revision |
| `set_enabled`, `remove` | `plugin_id, expected_revision` and `enabled` for toggling | Change availability or remove a registration while retaining source files and standalone components |
| `configure_component` | `plugin_id, component_id, definition, expected_revision` | Save the full MCP definition with the plugin revision. Use `components[].id` for `component_id` |
| `bind` | `project_id, agent_id, plugin_id, enabled, expected_revision` | Grant or revoke using the Agent revision |
| `build` | `name, server_ids, skill_ids, idempotency_key, portable?` | Create a package. Supply both arrays even if empty |
| `export` | `plugin_id, idempotency_key` | Generate a portable template. Read `path` and the configuration requirements |
| `catalog`, `sources` | `cursor?, limit?` or no parameters | Browse available entries or sources. Both `catalog` and `list` take 1–100 entries per page, default 25. Continue with the returned `cursor` |
| `add_source` | `source, name` | Read and save a local or HTTPS catalog |
| `refresh_source`, `remove_source` | `source_id` | Refresh or remove a specific source |

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `INVALID_PLUGIN`, `INVALID_PLUGIN_PATH`, `INVALID_PLUGIN_SOURCE` | Check the root, schema, paths, links and Git commit. For `PLUGIN_CONFLICT` check package names and provider aliases. |
| Installed but missing a component | Inspect `manifest.extensions.org.oea.issues`. `INVALID_MCP_CONFIGURATION` concerns the file, `INVALID_MCP_ENTRY` one connection, `INVALID_SKILL` the frontmatter or size and `CONFIGURATION_REQUIRED` a connection awaiting settings. |
| `PLUGIN_SECRET`, `PLUGIN_CREDENTIAL_REQUIRED` | Remove credentials and authentication headers. Bind credentials locally after installation. |
| `PLUGIN_COMPONENT_UNSUPPORTED`, `PERMISSION_DENIED` | Check transport, registered operations, global Skills, current binding and caller permissions. |
| `REVISION_CONFLICT`, `PLUGIN_CONFIGURATION_CONFLICT` | Reread the target and reapply only intended edits. Retain the previous package on conflict. |
| `IDEMPOTENCY_CONFLICT` | Retrieve the original receipt and compare inputs. Use a separate key for a new action. |
| `MCP_CATALOG_CHANGED` or missing tools | Check the interpreter, dependencies, connection and allowlist. For a changed tool declaration save a new service revision before discovery. |

See [package parsing and export](../../src/oea/plugins/packages.py), [registration](../../src/oea/plugins/service.py), [catalog loading](../../src/oea/plugins/catalog.py) and [contract tests](../../tests/test_api_box_plugins.py).
