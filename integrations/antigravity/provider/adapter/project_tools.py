"""Antigravity argument mapping on the private project MCP connection."""

import asyncio
import json
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    if len(sys.argv) != 1 or not os.environ.get("OEA_PROJECTED_PROVIDER"):
        raise SystemExit("A projected conversation is required")
    # Isolated Python resolves the SDK from the source tree or installed wheel.
    root = Path(__file__).resolve().parents[4]
    sys.path.insert(0, str(root / "src" if (root / "pyproject.toml").is_file() else root))

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.text_tools import ProjectText
from oea.storage.persistence import encode
from oea.workspace.service import TEXT, schema


_EDIT = {"Target": TEXT, "Replacement": TEXT}
_FIELDS = {
    "read_file": ("Read a project file by inclusive line range.", schema({
        "Path": TEXT, "StartLine": {"type": "integer", "minimum": 1},
        "EndLine": {"type": "integer", "minimum": 1}, "ByteOffset": {"type": "integer", "minimum": 0}}, ["Path"])),
    "write_file": ("Create a project file or explicitly overwrite or append.", schema({
        "Path": TEXT, "Content": TEXT, "Append": {"type": "boolean"}, "Overwrite": {"type": "boolean"}},
        ["Path", "Content"])),
    "edit_file": ("Replace exact text using Target and Replacement or a list of non-overlapping Edits.",
                  schema({"Path": TEXT, **_EDIT, "Edits": {"type": "array", "minItems": 1,
                         "items": schema(_EDIT, ["Target", "Replacement"])}}, ["Path"])),
    "run_command": ("Run a command with the project's shell. Continue long sessions using write_stdin.",
                    schema({"CommandLine": TEXT, "toolSummary": TEXT, "IsDaemon": {"const": False},
                            "WaitMsBeforeAsync": {"type": "integer", "minimum": 500, "maximum": 10000}},
                           ["CommandLine", "toolSummary", "WaitMsBeforeAsync"])),
}


def web_names(environment):
    """Prefer a project's compatible web tools while keeping the native network disabled."""
    if environment["network"] != "allow":
        return []
    def text_field(properties, key):
        field = properties.get(key)
        return isinstance(field, dict) and field.get("type") == "string"

    preferred = []
    for item in environment["tools"]:
        name = item.get("upstream_name")
        field = {"search_web": "query", "read_url_content": "url"}.get(name)
        if not field:
            continue
        spec = item["input_schema"]
        properties = spec.get("properties") or {}
        if (set(spec.get("required", ())) <= {field} and
                text_field(properties, field) and
                (name != "search_web" or "domain" not in properties or text_field(properties, "domain"))):
            preferred.append(name)
    return preferred


def declarations(items):
    tools = {item["name"]: item for item in items}
    for name, (description, spec) in _FIELDS.items():
        if ("exec_command" if name == "run_command" else "edit_file") not in tools:
            continue
        if name == "edit_file":
            # The existing edit_file surface also accepts draft operations.
            previous = tools[name]
            spec = {"oneOf": [spec, previous["inputSchema"]]}
            description += " " + previous["description"]
        else:
            require(name not in tools, "PROVIDER_UNSUPPORTED", "Duplicate project tool")
        tools[name] = {"name": name, "description": description, "inputSchema": spec}
    return list(tools.values())


async def call(name, arguments, identity, forward):
    if name not in _FIELDS or name == "edit_file" and "operation" in arguments:
        return await forward(name, arguments, identity)
    spec = _FIELDS[name][1]
    require(arguments.keys() >= set(spec["required"]) and not arguments.keys() - spec["properties"].keys(),
            "INVALID_REQUEST", "Invalid project tool arguments")
    if name == "run_command":
        wait = arguments["WaitMsBeforeAsync"]
        require(arguments.get("IsDaemon", False) is False and type(wait) is int and 500 <= wait <= 10000,
                "INVALID_REQUEST", "Use a foreground command with a supported wait interval")
        return await forward("exec_command", {"command": arguments["CommandLine"], "yield_time_ms": wait},
                             encode([name, identity]))

    async def invoke(tool, params, key):
        response = await forward(tool, params, key)
        require(not response.get("isError"), "WORK_FAILED", "Project file operation failed")
        return json.loads(response["content"][0]["text"])

    file = ProjectText(invoke, name, identity)
    path = arguments["Path"]
    if name == "read_file":
        start, end = arguments.get("StartLine", 1), arguments.get("EndLine")
        require(type(start) is int and start > 0 and (end is None or type(end) is int and end >= start),
                "INVALID_REQUEST", "Invalid line range")
        data = (await file.read(path, start=start, limit=end - start + 1 if end else None)).encode()
        offset = arguments.get("ByteOffset", 0)
        require(type(offset) is int and 0 <= offset <= len(data),
                "INVALID_REQUEST", "Invalid byte offset")
        try:
            result = {"text": data[offset:].decode()}
        except UnicodeDecodeError:
            raise RuntimeFault("INVALID_REQUEST", "Choose a UTF-8 character boundary") from None
    elif name == "write_file":
        append, overwrite = arguments.get("Append", False), arguments.get("Overwrite", False)
        require(type(append) is bool and type(overwrite) is bool and not (append and overwrite),
                "INVALID_REQUEST", "Choose append or overwrite")
        if not append and not overwrite:
            return await forward("apply_patch", {"operation": "add", "path": path, "content": arguments["Content"]},
                                 encode([name, identity]))
        result = await file.write(path, arguments["Content"], append=append)
    else:
        edits = arguments.get("Edits")
        if edits is None:
            require(set(_EDIT) <= arguments.keys(), "INVALID_REQUEST", "Expected a target and replacement")
            edits = [{key: arguments[key] for key in _EDIT}]
        else:
            require(isinstance(edits, list) and edits and not arguments.keys() & _EDIT.keys()
                    and all(isinstance(item, dict) and item.keys() == _EDIT.keys() for item in edits),
                    "INVALID_REQUEST", "Expected non-overlapping edits")
        result = await file.replace(path, [(item["Target"], item["Replacement"]) for item in edits])
    return {"content": [{"type": "text", "text": encode(result)}], "isError": False}


if __name__ == "__main__":
    from oea.plugins.providers.projection import serve_workspace
    os.environ["OEA_CLIENT_PRODUCT"] = "antigravity"
    asyncio.run(serve_workspace("antigravity", adapter=sys.modules[__name__]))
