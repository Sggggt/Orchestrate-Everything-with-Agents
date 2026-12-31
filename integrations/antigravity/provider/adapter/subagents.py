"""Antigravity's native foreground review agent and Gemini model boundary."""

from contextvars import ContextVar
import json
from pathlib import PurePosixPath, PureWindowsPath
import re
from uuid import UUID

from oea.contracts.errors import require
from oea.security.files import atomic_write
from oea.storage.persistence import encode


REVIEWER = "project-reviewer"
INSTRUCTION = "Review the selected project using the listed project tools. Send the result only to your caller."
DEFINITION = f"""---
name: {REVIEWER}
description: Review the current project in an isolated context.
mainAgent: false
subagent: true
excludeDefaultComponents: true
tools: []
mcpServers: [{{name: project}}]
commandExecutionPolicy: off
---

# System Prompt
{INSTRUCTION}
"""
_CHILD = f"<System Prompt>\n{INSTRUCTION}\n</System Prompt>\n<user_information>\n"
_SPAWN = "Created the following subagent:\n"
_PATH = re.compile(r"/v1beta/models/[a-zA-Z0-9_.-]+:streamGenerateContent")
_BASE_TOOLS = {"call_mcp_tool", "list_resources", "read_resource", "manage_task"}


def allowed(method, path, query):
    return method == "POST" and _PATH.fullmatch(path) is not None and query == b"alt=sse"


def check(condition):
    require(condition, "PROVIDER_UNSUPPORTED", "Unexpected Antigravity execution route")


def response_object(fields):
    # Ambiguous duplicate fields must never be interpreted differently by the
    # model channel and the native client, especially for a launch request.
    result = dict(fields)
    check(len(result) == len(fields))
    return result


def check_spawn(args):
    check(isinstance(args, dict) and {"Role", "Prompt", "TypeName"} <= args.keys()
          and not args.keys() - {"Role", "Prompt", "TypeName", "Workspace", "Model"}
          and args["TypeName"] == REVIEWER and args.get("Workspace", "inherit") == "inherit"
          and args.get("Model", "inherit") == "inherit"
          and all(isinstance(args[key], str) and args[key].strip() for key in ("Prompt", "Role")))


class Reviews:
    """The CLI creates the actual child. Correlate its own parent, launch and message receipts."""

    def __init__(self, client, environment):
        self.client = client
        self.profile = client.directory / "profile" / ".gemini" / "antigravity-cli"
        self.path = client.directory / "reviews.json"
        self.os = environment["os"].lower()
        self.project = (PureWindowsPath if environment["path_separator"] == "\\" else PurePosixPath)(
            environment["project_dir"])
        self.request = ContextVar("antigravity_request")
        self.parent = None
        self.turn = None
        self.history = {}
        self.active = {}

    def begin(self, thread, turn):
        check(thread.id == self.parent and not self.turn)
        self.turn = turn
        self.launched = 0
        self.active.clear()

    def running(self):
        thread = self.client.threads.get(self.parent)
        return bool(self.turn and thread and thread.running and not thread.stopping)

    def permits(self, call_id):
        if not self.running() or not isinstance(call_id, str) or not call_id:
            return False
        child, sep, action = call_id.partition(":")
        return not sep or bool(action and self.active.get(child, {}).get("seen"))

    def _entry(self, identity):
        # Parent receipts and child model calls can arrive in either order.
        # An earlier turn's child must never borrow a new turn's authority.
        check(identity not in self.history and (identity in self.active or len(self.active) < self.launched))
        return self.active.setdefault(identity, {})

    def _child_context(self, text):
        # Only this fixed agent emits this exact environment block. Never
        # search or replace paths in project instructions or message bodies.
        block, end, tail = text[len(_CHILD):].partition("\n</user_information>\n")
        check(end and tail.startswith('<subagent_reminder>\nYou are running as a subagent, invoked by a caller agent '
                                      f'(name: "parent", id: "{self.parent}").'))
        before, separator, identity = block.rpartition("\nConversation ID: ")
        check(separator and str(UUID(identity)) == identity and identity != self.parent)
        system = "windows" if isinstance(self.client.directory, PureWindowsPath) else "linux"
        directory = self.client.directory
        head = (f"The USER's OS version is {system}.\nActive Workspaces:\n- {directory}\n"
                f"Command Working Directory: {directory}\n")
        last = f"\nApp Data Directory: {self.profile}"
        check(before.startswith(head) and before.endswith(last))
        self._entry(identity)["seen"] = True
        target = (f"The USER's OS version is {self.os}.\nActive Workspaces:\n- {self.project}\n"
                  f"Command Working Directory: {self.project}\n")
        return identity, (_CHILD + target + before[len(head):-len(last)] + separator + identity + "\n"
                          + self.client.project_prompt + end + tail)

    def _launch_receipt(self, call):
        # The CLI adds its own JSON workspace/log metadata. Retain every
        # character before and after the metadata, including agent replies.
        response = call["response"]
        text = response.get("output", "")
        check(text.startswith(_SPAWN))
        record, length = json.JSONDecoder().raw_decode(text[len(_SPAWN):])
        identity = record["conversationId"]
        check(str(UUID(identity)) == identity and identity != self.parent
              and record.keys() == {"conversationId", "workspaceUris", "logAbsoluteUri"})
        log = self.profile / "brain" / identity / ".system_generated" / "logs" / "transcript.jsonl"
        check(record["workspaceUris"] == [self.client.directory.as_uri()] and record["logAbsoluteUri"] == log.as_uri())
        if identity not in self.history:
            self._entry(identity)["linked"] = True
        del record["logAbsoluteUri"]
        record["workspaceUris"] = [self.project.as_uri()]
        response["output"] = _SPAWN + encode(record) + text[len(_SPAWN) + length:]

    def transform(self, path, raw):
        body = json.loads(raw)
        tools = {fn["name"] for item in body.get("tools", []) for fn in item.get("functionDeclarations", [])}
        if not tools:
            self.request.set(None)  # CLI session-title request
            return raw
        check(self.running())
        instruction = body["systemInstruction"]["parts"][0]
        child = None
        if instruction["text"].startswith(_CHILD):
            check(tools == _BASE_TOOLS | {"send_message"})
            child, instruction["text"] = self._child_context(instruction["text"])
        else:
            check(tools == _BASE_TOOLS | {"invoke_subagent"})
        self.request.set({"child": child, "turn": self.turn, "called": False})
        changed = bool(child)
        outgoing = {}
        for message in body["contents"]:
            for part in message["parts"]:
                call = part.get("functionCall", {})
                response = part.get("functionResponse", {})
                if not child and response.get("name") == "invoke_subagent":
                    self._launch_receipt(response)
                    changed = True
                if child and call.get("name") == "send_message":
                    args = call["args"]
                    check(args["Recipient"] == self.parent)
                    outgoing[call["id"]] = args["Message"]
                if child and response.get("name") == "send_message":
                    identity = response["id"]
                    if response["response"].get("output") == f'Message sent to "{self.parent}".':
                        self.active[child]["reply"] = {"messageId": identity, "text": outgoing[identity]}
        # Retain the SDK's original object and part ordering, including signed
        # model parts. Only the generated environment fields above have changed.
        return json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode() if changed else raw

    def inspect_response(self, path, mime, data):
        check(mime in {"text/event-stream", "application/json"})
        payload = json.loads(data, object_pairs_hook=response_object)
        check(isinstance(payload, dict) and isinstance(payload.get("candidates", []), list))
        scope = self.request.get()
        for candidate in payload.get("candidates", []):
            check(isinstance(candidate, dict))
            content = candidate.get("content", {})
            check(isinstance(content, dict) and isinstance(content.get("parts", []), list))
            for part in content.get("parts", []):
                check(isinstance(part, dict) and not part.keys() - {"text", "thought", "thoughtSignature", "functionCall"})
                if "functionCall" not in part:
                    continue
                check(scope and self.running() and self.turn == scope["turn"])
                scope["called"] = True
                call = part["functionCall"]
                check(isinstance(call, dict) and not call.keys() - {"id", "name", "args"}
                      and isinstance(call.get("args"), dict))
                name, args = call["name"], call["args"]
                if name == "invoke_subagent":
                    check(not scope["child"])
                    check_spawn(args)
                    self.launched += 1
                elif name == "send_message":
                    check(scope["child"] and args.keys() == {"Recipient", "Message"}
                          and args["Recipient"] == self.parent and isinstance(args["Message"], str))
                else:
                    check(name == "call_mcp_tool" and args.get("ServerName") == "project"
                          and not args.keys() - {"ServerName", "ToolName", "Arguments"}
                          and isinstance(args.get("Arguments", {}), dict)
                          and (args.get("ToolName") in self.client.project_tools or
                               not scope["child"] and args.get("ToolName") == "reply_to_group"))
            if scope and scope["child"] and not scope["called"] and candidate.get("finishReason") == "STOP":
                check(self.running() and self.turn == scope["turn"])
                self.active[scope["child"]]["done"] = True

    async def announce(self, identity, entry):
        await self.client.child_update(self.parent, {"sessionUpdate": "subagent_update", "sessionId": identity,
            "title": "Review", "state": {"state": "idle", "stopReason": entry["reason"]}}, None)
        if reply := entry.get("reply"):
            await self.client.child_update(identity, {"sessionUpdate": "session_message", "senderSessionId": identity,
                "recipientSessionId": self.parent, "messageId": reply["messageId"],
                "content": {"type": "text", "text": reply["text"]}}, None)

    async def finish(self, reason):
        self.turn = None
        changed = {}
        for identity, entry in self.active.items():
            if entry.get("seen") and entry.get("linked"):
                completed = reason == "end_turn" and entry.get("done")
                changed[identity] = {"reason": "end_turn" if completed else "unknown",
                                     "reply": entry.get("reply") if completed else None}
        if changed:
            self.history.update(changed)
            atomic_write(self.path, encode({"parent": self.parent, "children": self.history}).encode())
            for identity, entry in changed.items():
                await self.announce(identity, entry)
        self.active.clear()

    async def attach(self, parent):
        check(self.parent in (None, parent))
        self.parent = parent
        if self.path.exists() and not self.history:
            saved = json.loads(self.path.read_bytes())
            check(saved["parent"] == parent)
            self.history = saved["children"]
            for identity, entry in self.history.items():
                await self.announce(identity, entry)
