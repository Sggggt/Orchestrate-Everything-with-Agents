"""ACP v1 client capabilities for a verified, session-bound project workspace.

The protocol's optional callbacks do not prove exclusive tool routing or
identify a login. A provider must establish both before binding this client.
"""

import asyncio
import hashlib
import json
from pathlib import PurePosixPath, PureWindowsPath

from oea import __version__
from oea.contracts.errors import RuntimeFault, require


FILES = {"fs/read_text_file", "fs/write_text_file"}
TERMINALS = {"terminal/create", "terminal/output", "terminal/wait_for_exit", "terminal/kill", "terminal/release"}
CONFIG = {"model", "reasoning_effort", "thought_level", "context_window", "context_size"}


class ACPWorkspace:
    def __init__(self, callback, environment, *, write, confirm):
        self.callback = callback
        self.path = PureWindowsPath if environment["path_separator"] == "\\" else PurePosixPath
        self.cwd = environment["project_dir"] or environment["work_dir"]
        self.commands = environment["commands"]
        self.write = environment["write"] and write
        self.confirm = confirm
        self.terminals = {}
        self.options = {}
        self.defaults = {}

    def capabilities(self):
        return {"fs": {"readTextFile": True, "writeTextFile": self.write}, "terminal": self.commands}

    def absolute(self, path):
        require(isinstance(path, str) and self.path(path).is_absolute(), "INVALID_REQUEST", "Absolute path required")
        return path

    async def request(self, thread, request, method, params):
        require(thread and thread.running and not thread.stopping and thread.id == params.get("sessionId"),
                "PERMISSION_DENIED", "Inactive session")
        require(type(request) in (str, int), "INVALID_REQUEST", "Missing request identity")
        operation = hashlib.sha256(json.dumps([thread.id, request, method]).encode()).hexdigest()
        step = 0

        async def invoke(tool, **arguments):
            nonlocal step
            require(thread.running and not thread.stopping, "PERMISSION_DENIED", "Turn ended")
            step += 1
            result = await self.callback("invoke", tool=tool, arguments=arguments, action_id=f"{operation}.{step}")
            if result.get("isError") and result.get("state") != "exited":
                error = result.get("error") or {}
                raise RuntimeFault(error.get("code", "WORK_FAILED"), error.get("safe_message") or "Action failed")
            return result

        if method in FILES:
            path = self.absolute(params.get("path"))
            if method == "fs/read_text_file":
                return await self.read(invoke, path, params)
            require(self.write, "PERMISSION_DENIED", "Read-only session")
            content = params.get("content")
            require(isinstance(content, str), "INVALID_REQUEST", "Text required")
            draft = await invoke("edit_file", operation="open", path=path)
            await invoke("edit_file", operation="write", draft_id=draft["draft_id"], content=content)
            await invoke("edit_file", operation="commit", draft_id=draft["draft_id"])
            return {}
        require(self.commands and method in TERMINALS, "PERMISSION_DENIED", "Terminal unavailable")
        return await self.terminal(invoke, thread.id, method, params)

    @staticmethod
    async def read(invoke, path, params):
        line, limit = params.get("line", 1), params.get("limit")
        require(type(line) is int and line > 0 and (limit is None or type(limit) is int and limit >= 0),
                "INVALID_REQUEST", "Invalid line range")
        parts, offset = [], 0
        while True:
            page = await invoke("edit_file", operation="read", path=path, offset=offset, limit=65536)
            if not parts:
                baseline = page["baseline"]
            require(page["baseline"] == baseline, "ARTIFACT_CHANGED", "File changed while reading")
            parts.append(page["text"])
            if page["next_offset"] is None:
                break
            require(page["next_offset"] > offset, "PROVIDER_ERROR", "Invalid text cursor")
            offset = page["next_offset"]
        content = "".join(parts)
        if line != 1 or limit is not None:
            content = "".join(content.splitlines(keepends=True)[line-1:None if limit is None else line-1+limit])
        return {"content": content}

    async def terminal(self, invoke, session, method, params):
        if method == "terminal/create":
            command, args, env = params.get("command"), params.get("args", []), params.get("env", [])
            limit = params.get("outputByteLimit")
            require(isinstance(command, str) and command and isinstance(args, list) and isinstance(env, list)
                    and all(isinstance(arg, str) for arg in args)
                    and (limit is None or type(limit) is int and limit >= 0),
                    "INVALID_REQUEST", "Invalid terminal parameters")
            variables = {}
            for item in env:
                require(isinstance(item, dict) and isinstance(item.get("name"), str)
                        and isinstance(item.get("value"), str), "INVALID_REQUEST", "Invalid environment")
                variables[item["name"]] = item["value"]
            command = await invoke("exec_command", argv=[command, *args], env=variables, yield_time_ms=0,
                                   cwd=self.absolute(params.get("cwd", self.cwd)))
            identity = command["command_session_id"]
            self.terminals[session, identity] = limit
            return {"terminalId": identity}

        identity = params.get("terminalId")
        require(isinstance(identity, str) and (session, identity) in self.terminals,
                "NOT_FOUND", "Terminal unavailable")
        limit = self.terminals[session, identity]

        async def observe(**arguments):
            return await invoke("write_stdin", command_session_id=identity, **arguments)

        if method == "terminal/wait_for_exit":
            while True:
                state = await observe(yield_time_ms=25000)
                if state["state"] == "exited":
                    return self.exit_status(state)
                require(state["state"] in {"running", "starting"}, "UNCERTAIN", "Unknown command state")
        if method == "terminal/output":
            return await self.output(observe, limit)
        state = await observe(yield_time_ms=0)
        if state["state"] in {"running", "starting"}:
            try:
                state = await observe(terminate=True)
            except RuntimeFault as error:
                if error.code != "COMMAND_NOT_RUNNING":
                    raise
                state = await observe(yield_time_ms=0)
        require(state.get("process_stopped"), "UNCERTAIN", "Command stop unconfirmed")
        if method == "terminal/release":
            del self.terminals[session, identity]
        return {}

    @staticmethod
    def exit_status(state):
        return {"exitCode": state["exit_code"], "signal": state.get("signal")}

    async def output(self, observe, limit):
        page = await observe(yield_time_ms=0)
        status = self.exit_status(page) if page["state"] == "exited" else None
        sizes = {item["stream"]: item["saved_bytes"] for item in page["output_refs"]}
        truncated = any(item.get("truncated") for item in page["output_refs"])
        parts = []
        while True:
            parts.extend((page["stdout"], page["stderr"]))
            out, err = page["stdout_next_offset"], page["stderr_next_offset"]
            if out >= sizes["stdout"] and err >= sizes["stderr"]:
                break
            page = await observe(yield_time_ms=0, stdout_offset=out, stderr_offset=err)
            if (out, err) == (page["stdout_next_offset"], page["stderr_next_offset"]):
                break  # An incomplete UTF-8 character can still be in flight.
        data = "".join(parts).encode()
        if limit is not None and len(data) > limit:
            truncated = True
            data = data[len(data)-limit:]
        result = {"output": data.decode(errors="ignore"), "truncated": truncated}
        if status:
            result["exitStatus"] = status
        return result

    def update(self, thread, response):
        fields = {}
        for raw in response.get("configOptions") or ():
            key = raw["id"]
            if key not in CONFIG or raw["type"] != "select":
                continue
            choices = [{"id": item["value"], "name": item["name"]} for group in raw["options"]
                       for item in group.get("options", [group]) if isinstance(item["value"], str)]
            value = raw["currentValue"]
            require(value in {item["id"] for item in choices}, "PROVIDER_ERROR", "Invalid native selection")
            initial = self.defaults.setdefault((thread.id, key), value)
            fields[key] = {"id": key, "name": raw["name"], "value": value, "choices": choices,
                           "inherited": initial == value, "effect": "immediate",
                           "editable": not thread.read_only}
        self.options[thread.id] = fields

    def controls(self, thread):
        options = self.options.get(thread.id, {})
        return {"options": [dict(field, editable=field["editable"] and not thread.running)
                            for field in options.values()], "write": self.write, "confirm": self.confirm}

    async def configure(self, rpc, thread, changes):
        require(thread.loaded and not thread.running and not thread.read_only, "PROVIDER_BUSY", "Session unavailable")
        for key, value in changes.items():
            field = self.options.get(thread.id, {}).get(key)
            require(field and field["editable"], "PERMISSION_DENIED", "Option unavailable")
            if value is None:
                value = self.defaults[thread.id, key]
            require(value in {item["id"] for item in field["choices"]}, "INVALID_REQUEST", "Choice unavailable")
            result = await rpc.request("session/set_config_option", {"sessionId": thread.id, "configId": key, "value": value})
            self.update(thread, result)
            require(self.options[thread.id].get(key, {}).get("value") == value,
                    "PROVIDER_ERROR", "The client did not confirm the setting")
        return self.controls(thread)


class ACPWorkspaceProvider:
    """Add callbacks only after the native provider's own bind check succeeds."""

    workspace_client = None
    workspace_type = ACPWorkspace

    async def bind_workspace(self, environment):
        require(self.projected and not self.rpc and not self.threads, "PERMISSION_DENIED", "Session already open")
        # The default AgentProvider rejects unverified clients. ACP v1 has no
        # portable proof of exclusive routing, so a version string is insufficient.
        attestation = await super().bind_workspace(environment)
        self.workspace_client = self.workspace_type(self.workspace_call, environment,
                                                    write=attestation["write"], confirm=attestation["confirm"])
        self.workspace_tasks = set()
        return attestation

    async def initialize(self, rpc):
        if not self.workspace_client:
            return await super().initialize(rpc)
        capabilities = {**self.workspace_client.capabilities(), "subagents": {}, "elicitation": {"form": {}}}
        hello = await rpc.request("initialize", {"protocolVersion": 1, "clientCapabilities": capabilities,
                                                "clientInfo": {"name": "oea", "version": __version__}})
        require(hello.get("protocolVersion") == 1, "PROVIDER_UNSUPPORTED", "ACP v1 required")
        self.capabilities = hello["agentCapabilities"]

    def session_options(self):
        options = super().session_options()
        if self.workspace_client:
            from oea.plugins.providers.projection import mcp_server
            options["cwd"] = self.workspace_client.cwd
            options["mcpServers"] = [mcp_server(self.provider, workspace=True)]
        return options

    async def attach(self, thread, result):
        if self.workspace_client:
            self.workspace_client.update(thread, result)
        return await super().attach(thread, result)

    async def acp_update(self, thread, update):
        if self.workspace_client and update["sessionUpdate"] == "config_option_update":
            self.workspace_client.update(thread, update)
        return await super().acp_update(thread, update)

    def workspace_thread(self, thread_id):
        thread = self.threads.get(thread_id)
        require(self.workspace_client and thread and thread.loaded, "NOT_FOUND", "Inactive session")
        return thread

    async def workspace_controls(self, thread_id):
        thread = self.workspace_thread(thread_id)
        return self.workspace_client.controls(thread)

    async def workspace_configure(self, thread_id, changes):
        thread = self.workspace_thread(thread_id)
        return await self.workspace_client.configure(self.rpc, thread, changes)

    async def requested(self, thread, request, method, params):
        if not self.workspace_client or method not in FILES | TERMINALS:
            return await super().requested(thread, request, method, params)
        rpc = self.rpc

        async def reply():
            try:
                result = await self.workspace_client.request(thread, request, method, params)
                response = {"result": result}
            except RuntimeFault as error:
                response = {"error": {"code": -32001, "message": error.safe_message}}
            except (KeyError, TypeError, ValueError):
                response = {"error": {"code": -32602, "message": "Invalid parameters"}}
            if rpc is self.rpc and not self.closed:
                await rpc.write({"id": request, **response})

        # The sole native reader must keep accepting kill while wait_for_exit is outstanding.
        task = asyncio.create_task(reply())
        self.workspace_tasks.add(task)
        task.add_done_callback(self.workspace_tasks.discard)

    async def close(self):
        if self.workspace_client:
            tasks = tuple(self.workspace_tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        await super().close()
