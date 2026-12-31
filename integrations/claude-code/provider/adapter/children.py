"""Foreground Claude SDK tasks with the parent conversation's project tools."""

import hashlib
import json
import sys
from pathlib import PurePosixPath, PureWindowsPath

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.activity import activity
from oea.plugins.providers.api import HISTORY_ROWS, history_window
from oea.plugins.providers.cli import messages
from oea.plugins.providers.model_channel import ModelChannel
from oea.security.files import atomic_write
from oea.storage.persistence import encode
from .summary import NativeSummary


NAME = "project"
ROLE = "You are the project assistant. Complete the delegated task using the available project tools."
LEAD = "Here is useful information about the environment you are running in:\n"


def allowed(method, path, query):
    if method == "GET":
        return path == "/v1/models" and query in (b"", b"limit=1")
    return (method == "POST" and path in ("/v1/messages", "/v1/messages/count_tokens")
            and query in (b"", b"beta=true"))


def unique_keys(items):
    result = dict(items)
    require(len(items) == len(result), "INVALID_REQUEST", "Ambiguous model request")
    return result


def text_token(value):
    return json.dumps(value, ensure_ascii=False).encode()


class ProjectChildren:
    def __init__(self, client):
        self.client = client
        self.pending = set()
        self.tasks = {}
        self.active = set()
        self.tools = list(client.workspace_server.tools)
        if not client.workspace_server.environment["write"]:
            readonly = {"Read", "edit_file", "view_image", "load_skill", "Grep", "Glob",
                        "Bash", "exec_command", "write_stdin"}
            self.tools = [name for name in self.tools if name in readonly]
        elif client.workspace_server.search:
            # A restricted child gets its own explicit list, not discovery
            # against the full parent catalog.
            self.tools.append("ToolSearch")
        prompt = client.workspace_init["systemPrompt"]
        self.prompt = ROLE + "".join("\n\n" + item for item in prompt if item.startswith("Project instructions from "))
        self.channel = None
        self.compaction = None
        self.archive = client.directory / "child-answers"

    async def prepare(self):
        env = self.client.workspace_server.environment
        windows = env["os"] == "Windows"
        path = PureWindowsPath if windows else PurePosixPath
        root = path(env["project_dir"])
        try:
            git = await self.client.workspace_call("inspect", operation="getMetadata", path=str(root / ".git"))
            repository = git["isFile"] or git["isDirectory"]
        except RuntimeFault as error:
            if error.code != "NOT_FOUND":
                raise
            repository = False
        shell = path(env["shell"][0]).stem
        lines = [f"Working directory: {root}", f"Is directory a git repo: {'Yes' if repository else 'No'}",
                 f"Platform: {'win32' if windows else 'linux'}", f"Shell: {shell}",
                 f"OS Version: {env['os']} {env['os_version']}"]
        require(all(line.splitlines() == [line] and "<env>" not in line and "</env>" not in line for line in lines),
                "PROVIDER_UNSUPPORTED", "Unsupported project environment")
        self.environment = "\n".join(["<env>", *lines, "</env>"])
        self.client.workspace_init["agents"] = {NAME: {
            "description": "Work independently on a focused project task.",
            "prompt": self.prompt, "model": "inherit", "tools": self.tools,
            "background": False, "omitClaudeMd": True,
        }}

    async def start(self):
        env = self.client.launch_environment
        self.compaction = NativeSummary(self.client.directory, self.client.thread.id)
        self.channel = ModelChannel(env["ANTHROPIC_BASE_URL"], auth_header="x-api-key",
                                    api_key=env["ANTHROPIC_API_KEY"], allowed=allowed, transform=self.transform)
        # Let the CLI itself omit its attribution block for a gateway that
        # shapes system content. Never strip or change an attribution header.
        env.update(ANTHROPIC_BASE_URL=await self.channel.start(), ANTHROPIC_API_KEY=self.channel.token,
                   CLAUDE_CODE_ATTRIBUTION_HEADER="0")

    def transform(self, path, body):
        """Project generated environment metadata. Preserve all other bytes."""
        if self.compaction and b".jsonl" in body:
            private = text_token(str(self.compaction.projects))[1:-1]
            if private in body:
                payload = json.loads(body, object_pairs_hook=unique_keys)
                text = self.compaction.verified_text(payload)
                token = text_token(text)
                require(body.count(token) == 1 and body.count(private) == 1
                        and not payload["system"][0]["text"].startswith("x-anthropic-billing-header"),
                        "PROVIDER_UNSUPPORTED", "Ambiguous Claude transcript pointer")
                body = body.replace(token, text_token(self.compaction.without_pointer(text)), 1)
        if not self.active and ROLE.encode() not in body and LEAD.encode() not in body:
            return body
        payload = json.loads(body, object_pairs_hook=unique_keys)
        blocks = payload.get("system")
        require(isinstance(blocks, list), "PROVIDER_UNSUPPORTED", "Expected SDK system blocks")
        runtime = str(self.client.directory)
        candidates = [block for block in blocks if isinstance(block, dict)
                      and str(block.get("text", "")).startswith(ROLE)]
        if not candidates:
            require(not self.active and not any(LEAD + "<env>" in block.get("text", "") and runtime in block["text"]
                                                for block in blocks),
                    "PROVIDER_UNSUPPORTED", "Unidentified native environment")
            return body
        require(self.active and len(blocks) == 2 and len(candidates) == 1 and candidates[0] is blocks[1]
                and all(block.get("type") == "text" and set(block) <= {"type", "text", "cache_control"}
                        for block in blocks) and not blocks[0]["text"].startswith("x-anthropic-billing-header"),
                "PROVIDER_UNSUPPORTED", "Unverified Claude task context")
        value = blocks[1]["text"]
        generated = value[len(self.prompt):]
        require(value.startswith(self.prompt + "\n\n") and generated.count(LEAD + "<env>") == 1
                and generated.count("<env>") == generated.count("</env>") == 1,
                "PROVIDER_UNSUPPORTED", "Unexpected Claude task prompt")
        start = value.index(LEAD + "<env>", len(self.prompt)) + len(LEAD)
        end = value.index("</env>", start) + len("</env>")
        lines = value[start:end].split("\n")
        # The isolated Linux profile intentionally has no inherited SHELL.
        native_shell = "Shell: unknown" if sys.platform == "linux" else "Shell: bash"
        require(len(lines) == 7 and lines[0] == "<env>" and lines[6] == "</env>"
                and lines[1] == "Working directory: " + runtime and lines[2] == "Is directory a git repo: No"
                and lines[3] == "Platform: " + sys.platform and lines[4] == native_shell
                and lines[5].startswith("OS Version: ") and generated.count(runtime) == 1
                and all(self.declared(item) for item in payload.get("tools", [])),
                "PROVIDER_UNSUPPORTED", "Claude task environment or tools changed")
        token = text_token(value)
        require(body.count(token) == 1, "PROVIDER_UNSUPPORTED", "Ambiguous Claude system block")
        replacement = value[:start] + self.environment + value[end:]
        changed = body.replace(token, text_token(replacement), 1)
        require(json.loads(changed)["system"][1]["text"] == replacement, "PROVIDER_UNSUPPORTED",
                "Unverified system block position")
        return changed

    def declared(self, item):
        if item.get("name") == "DeferredToolPlaceholder":
            # SDK metadata, never an actionable project or permission name.
            return ("ToolSearch" in self.tools and item.get("defer_loading") is True
                    and item.get("input_schema") == {"type": "object", "properties": {}})
        return item.get("name") in self.tools

    def permit(self, request):
        args = request["input"]
        if (request.get("agent_id") or not request.get("tool_use_id") or args.get("subagent_type") != NAME
                or set(args) - {"prompt", "description", "subagent_type", "run_in_background", "model"}
                or args.get("run_in_background", False) is not False or args.get("model") not in (None, "inherit")):
            return False
        self.pending.add(request["tool_use_id"])
        return True

    async def event(self, thread, packet):
        kind = packet.get("subtype")
        if kind == "compact_boundary":
            self.compaction.boundary(packet)
        elif kind == "task_started":
            key, task = packet.get("tool_use_id"), packet.get("task_id")
            require(key in self.pending and task and task not in self.tasks and packet.get("task_type") == "local_agent"
                    and packet.get("subagent_type") == NAME, "PERMISSION_DENIED", "Unverified Claude task")
            self.pending.remove(key)
            self.active.add(task)
            item = {"id": task, "parent_id": thread.id, "title": (packet.get("description") or NAME)[:120],
                    "state": "running", "key": key, "items": []}
            self.tasks[task] = item
            await thread.progress(dict(activity(key, "tool", "Agent"), child_ids=[task]))
        elif kind == "task_notification":
            task = packet.get("task_id")
            if task in self.active:
                item = self.tasks[task]
                require(item["key"] == packet.get("tool_use_id"), "PERMISSION_DENIED", "Task identity changed")
                self.active.remove(task)
                item["state"] = {"completed": "completed", "failed": "failed",
                                 "stopped": "interrupted"}.get(packet.get("status"), "unknown")
                await thread.progress(dict(activity(item["key"], "tool", "Agent", state=item["state"]),
                                           child_ids=[task]))
        elif packet["type"] == "user":
            self.compaction.capture(packet)
            # Only the native completion tied to this exact parent tool call
            # supplies a public final answer. Never expose partial reasoning.
            result = packet.get("tool_use_result")
            if not isinstance(result, dict) or result.get("status") != "completed":
                return
            item = self.tasks.get(result.get("agentId"))
            if item and item.get("key") and item["state"] == "completed" and any(
                    part.get("type") == "tool_result" and part.get("tool_use_id") == item["key"]
                    for part in packet["message"]["content"]):
                item["items"] = [dict(row, phase="final_answer") for part in result["content"] if part["type"] == "text"
                                 for row in messages("assistant", part["text"])]
                self.archive.mkdir(mode=0o700, exist_ok=True)
                name = hashlib.sha256(item["id"].encode()).hexdigest() + ".json"
                atomic_write(self.archive / name, encode(dict(self.summary(item), items=item["items"])).encode())

    def restore(self, thread_id):
        # The Host has rechecked the original credential and this conversation's
        # private directory. Never infer child identity from a native title.
        for path in self.archive.glob("*.json"):
            entry = json.loads(path.read_bytes())
            require(entry["parent_id"] == thread_id, "LOGIN_CHANGED", "Claude parent session changed")
            self.tasks[entry["id"]] = entry

    def finish(self):
        self.pending.clear()
        for task in self.active:
            self.tasks[task]["state"] = "unknown"
        self.active.clear()

    @staticmethod
    def summary(item):
        return {key: item[key] for key in ("id", "parent_id", "title", "state")}

    def children(self, thread_id, parent_id, cursor):
        require(parent_id in (None, thread_id), "NOT_FOUND", "Unavailable task")
        start = int(cursor or 0)
        require(start >= 0, "INVALID_REQUEST", "Invalid cursor")
        items = [self.summary(v) for v in self.tasks.values() if v["parent_id"] == thread_id]
        end = start + HISTORY_ROWS
        return {"thread_id": thread_id, "items": items[start:end], "cursor": str(end) if len(items) > end else None}

    def history(self, thread_id, child_id, cursor):
        item = self.tasks.get(child_id)
        require(item and item["parent_id"] == thread_id, "NOT_FOUND", "Unavailable task")
        end = int(cursor) if cursor else len(item["items"])
        require(0 <= end <= len(item["items"]), "INVALID_REQUEST", "Invalid cursor")
        page, offset = history_window((i + 1, item["items"][i]) for i in range(end - 1, -1, -1))
        return dict(self.summary(item), thread_id=thread_id, items=page, read_only=True, cursor=str(offset) if offset else None)
