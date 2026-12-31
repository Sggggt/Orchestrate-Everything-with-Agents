"""Session-scoped tools shared by native, SDK MCP and stdio MCP adapters."""

import base64
from collections import Counter
import hashlib
import re
from pathlib import PurePosixPath, PureWindowsPath

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode


async def required_skills(environment, callback):
    """Load only explicitly required bodies. References remain on demand."""
    from oea.contracts.configuration import MODEL_REQUEST_TEXT_BYTES

    sections = []
    size = 0
    for identity in environment.get("required_skills", ()):
        offset, parts = 0, []
        while True:
            page = await callback("skill", skill_id=identity, offset=offset, limit=16384)
            size += len(page["text"].encode())
            require(size <= MODEL_REQUEST_TEXT_BYTES, "SKILL_TOO_LARGE", "Required instructions exceed the context limit")
            parts.append(page["text"])
            if page["next_offset"] is None:
                break
            require(page["text"] and page["next_offset"] == offset + len(page["text"]),
                    "SOURCE_VERSION_CHANGED", "Invalid Skill page")
            offset = page["next_offset"]
        sections.append(f"Project Skill ({identity})\n" + "".join(parts))
    return "\n\n".join(sections)


async def project_instructions(environment, callback, filename="AGENTS.md", *, limit=65536):
    """Combine the product's project file with explicitly selected instructions."""
    rules = await project_file(environment, callback, filename, limit)
    skills = await required_skills(environment, callback)
    return "\n\n".join(part for part in (rules, skills) if part)


async def project_file(environment, callback, filename, limit):
    """Read one product-specific project file through the authorized discovery window."""
    path_type = PureWindowsPath if environment["path_separator"] == "\\" else PurePosixPath
    directory = path_type(environment["project_dir"])
    require(directory.is_absolute() and path_type(filename).name == filename,
            "INVALID_REQUEST", "Invalid project instruction location")
    path = str(directory / filename)
    try:
        info = await callback("inspect", operation="getMetadata", path=path)
    except RuntimeFault as error:
        if error.code == "NOT_FOUND":
            return ""
        raise
    require(info["isFile"] and 0 <= info["size"] <= limit, "FILE_TOO_LARGE", "Invalid project instructions")
    data = bytearray()
    while len(data) < info["size"]:
        part = await callback("inspect", operation="read", path=path, offset=len(data))
        previous = len(data)
        data.extend(base64.b64decode(part["data"], validate=True))
        if part["next_offset"] is None:
            break
        require(previous < len(data) < info["size"] and part["next_offset"] == len(data),
                "SOURCE_VERSION_CHANGED", "Project instructions changed")
    require(len(data) == info["size"], "SOURCE_VERSION_CHANGED", "Project instructions changed")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise RuntimeFault("INVALID_REQUEST", "Expected UTF-8 project instructions") from None


async def project_image(callback, identity, artifact=None):
    """Read an assigned upload or a turn-owned view_image result, never a host path."""
    from oea.contracts.configuration import MODEL_IMAGE_MAX_BYTES
    from oea.workspace.media import image_bytes

    action = "pull" if artifact else "image"
    data = bytearray()
    while True:
        part = await callback(action, artifact_id=identity, offset=len(data))
        data.extend(base64.b64decode(part["data"], validate=True))
        require(len(data) <= MODEL_IMAGE_MAX_BYTES, "IMAGE_INVALID", "Image too large")
        if part["next_offset"] is None:
            break
        require(part["next_offset"] == len(data) and part["data"], "IMAGE_INVALID", "Invalid image part")
    raw = bytes(data)
    expected = (artifact["media_type"], artifact["sha256"]) if artifact else (part["mime_type"], part["sha256"])
    require(image_bytes(raw) == expected, "IMAGE_INVALID", "Image changed")
    return {"artifact_id": identity, "data": base64.b64encode(raw).decode(), "mime_type": expected[0]}


def public_result(result):
    """Keep MCP content and error status. The project Host retains the full receipt."""
    if result.get("error"):
        error = result["error"]
        return {"isError": True, "error": {"code": error["code"], "safe_message": error["safe_message"]}}
    if result.get("state") == "completed" and result.get("result") is not None:
        upstream = result["result"]
        message = {"content": upstream["content"], "isError": upstream["isError"]}
        if upstream.get("structured_content") is not None:
            message["structuredContent"] = upstream["structured_content"]
        return message
    raise RuntimeFault("UNCERTAIN", "The tool did not confirm a result")


class WorkspaceTools:
    """Translate public names once. The work Host retains the authoritative tool IDs."""

    def __init__(self, environment, callback, *, native=(), preferred=()):
        self.callback = callback
        self.rg = environment.get("programs", {}).get("rg")
        self.tools = {}
        # Only remove a service namespace when the adapter requests the exact
        # upstream name and a single selected service supplies that name.
        names = Counter(item["upstream_name"] for item in environment["tools"]
                        if item.get("upstream_name") in preferred)
        for item in environment["tools"]:
            name = item["name"]
            if name in native:
                continue
            if names[item.get("upstream_name")] == 1 and not item.get("qualified"):
                name = item["upstream_name"]
            require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) and name not in self.tools,
                    "PROVIDER_UNSUPPORTED", "A project tool needs a unique name")
            self.tools[name] = item

    def declarations(self):
        return [{"name": name, "description": item["description"], "inputSchema": item["input_schema"]}
                for name, item in self.tools.items()]

    async def search(self, kind, arguments, identity):
        """Use the project's command, permission, receipt and saved output for native search."""
        from .search import search
        return await search(self.call, self.rg, kind, arguments, identity)

    async def call(self, name, arguments, identity):
        require(isinstance(name, str) and name in self.tools and isinstance(arguments, dict)
                and type(identity) in (str, int), "PERMISSION_DENIED", "Project tool unavailable")
        tool = self.tools[name].get("id", name)
        if tool == "reply_to_group":
            return await self.callback("group_reply", arguments=arguments)
        if tool == "load_skill":
            return await self.callback("skill", **arguments)
        key = hashlib.sha256(encode([name, identity]).encode()).hexdigest()
        result = await self.callback("invoke", tool=tool, arguments=arguments, action_id=key)
        if self.tools[name].get("id") or result.get("error"):
            return public_result(result)
        if tool in {"exec_command", "write_stdin"}:
            # The command service retains the full receipt. Clients need only the
            # command handle, outcome and offsets for continuing the same process.
            return {k: result[k] for k in ("command_session_id", "state", "exit_code", "process_stopped",
                    "termination", "stdout", "stderr", "stdout_next_offset", "stderr_next_offset",
                    "output_refs", "isError", "error") if k in result}
        if tool == "apply_patch":
            result.pop("environment", None)
        return result

    @staticmethod
    def image_content(image):
        return {"content": [{"type": "image", "mimeType": image["mime_type"], "data": image["data"]}],
                "isError": False}

    async def mcp(self, name, arguments, identity):
        try:
            if name == "view_image" and name in self.tools and isinstance(arguments, dict) and set(arguments) == {"artifact_id"}:
                image = await project_image(self.callback, arguments["artifact_id"])
                return self.image_content(image)
            result = await self.call(name, arguments, identity)
            if self.tools[name].get("id") and "content" in result:
                return result
            if name == "view_image" and result.get("image"):
                item = result["artifact"]
                return self.image_content(await project_image(self.callback, item["id"], item))
            error = bool(result.get("isError") or result.get("error"))
            text = encode(result)
        except RuntimeFault as exc:
            text, error = exc.safe_message, True
        return {"content": [{"type": "text", "text": text}], "isError": error}
