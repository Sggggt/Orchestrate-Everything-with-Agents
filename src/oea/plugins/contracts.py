"""Portable plugin identities and the built-in capability catalog."""

import hashlib
import json

from oea.plugins.providers.catalog import BUNDLED

PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
NAMESPACE = "org.oea"
OFFICIAL = {
    **{key: {"name": manifest["extensions"][NAMESPACE]["agent_provider"]["name"],
             "version": manifest["version"], "description": manifest["description"], "operations": []}
       for key, manifest in BUNDLED.items()},
    "plugin-creator": {"name": "Plugin Creator", "version": "1.3.10", "description": "Package MCP connections and Skills for reuse.", "operations": ["plugins.build"]},
    "agent-factory": {"name": "Agent Factory", "version": "1.3.9", "description": "Create project Agents within an explicit creation grant.", "operations": ["agents.create"]},
}


def component_id(plugin_id, name, version):
    value = json.dumps([plugin_id, name, version], ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return "plg-" + hashlib.sha256(value.encode()).hexdigest()[:36]


def package_json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)
