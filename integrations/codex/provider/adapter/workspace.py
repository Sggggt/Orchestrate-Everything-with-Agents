"""Codex Exec Server endpoint. The only process launch API belongs to the project Host."""

import asyncio
import base64
from collections import deque
import json
import os
from pathlib import PureWindowsPath, PurePosixPath
import secrets
from urllib.parse import unquote, urlsplit

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.group_reply import DECLARATION
from oea.plugins.providers.workspace import WorkspaceTools

WEB_TOOLS = {"web_search", "web_fetch"}


class ProcessOutput:
    """Keep the Exec Server replay window bounded. The project owns the saved streams."""

    def __init__(self):
        self.sequence = 0
        self.chunks = deque()
        self.bytes = 0
        self.changed = asyncio.Event()
        self.status = {"exited": False, "closed": False, "sandboxDenied": False, "exitCode": None, "failure": None}

    def publish(self, event, params):
        self.sequence += 1
        if event == "output":
            raw = params.pop("data")
            params["chunk"] = base64.b64encode(raw).decode()
            self.chunks.append((len(raw), dict(params, seq=self.sequence)))
            self.bytes += len(raw)
            # Match the native Exec Server's output retention for reconnects.
            while self.bytes > 1024 * 1024 or len(self.chunks) > 50_000:
                self.bytes -= self.chunks.popleft()[0]
        elif event == "exited":
            self.status.update(exited=True, exitCode=params["exitCode"])
        elif event == "closed":
            self.status["closed"] = True
        self.changed.set()
        return self.sequence

    async def read(self, request):
        after = request.get("afterSeq") or 0
        limit = request.get("maxBytes")
        wait = request.get("waitMs") or 0
        if wait and self.sequence <= after and not self.status["closed"]:
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), wait / 1000)
            except TimeoutError:
                pass
        chunks, size = [], 0
        for length, item in self.chunks:
            if item["seq"] <= after:
                continue
            if chunks and limit is not None and size + length > limit:
                break
            chunks.append(item)
            size += length
        last = chunks[-1]["seq"] if chunks and limit is not None else self.sequence
        return dict(self.status, chunks=chunks, nextSeq=last + 1)


class ExecServer:
    def __init__(self, client, environment):
        self.client, self.env = client, environment
        self.windows = environment["path_separator"] == "\\"
        self.path = PureWindowsPath if self.windows else PurePosixPath
        self.processes = {}
        self.outputs = {}
        self.tasks = set()
        self.identity = secrets.token_hex(16)
        self.secret = secrets.token_urlsafe()
        self.listener = None
        self.native_defaults = {}
        self.presets = {}
        self.project = WorkspaceTools(environment, client.workspace_call,
                                      native={"exec_command", "write_stdin", "apply_patch", "view_image"},
                                      preferred=WEB_TOOLS)
        self.direct = {name for name, item in self.project.tools.items()
                       if not item.get("id") or name in WEB_TOOLS}

    def selection(self):
        return [{"environmentId": "workspace", "cwd": self.env["project_dir"]}]

    def matches(self, thread):
        selected = thread.get("environments") or []
        return len(selected) == 1 and selected[0]["environmentId"] == "workspace" and (
            self.path(selected[0]["cwd"]) == self.path(self.env["project_dir"]))

    def defaults(self, result):
        # thread/start uses the native default preset. No settings event is
        # emitted for a no-op update on a fresh session.
        require("default" in self.presets, "PROVIDER_UNSUPPORTED", "Missing default collaboration mode")
        self.native_defaults = {"model": result["model"], "effort": result["reasoningEffort"],
                                "approvalPolicy": result["approvalPolicy"], "sandboxPolicy": result["sandbox"],
                                "mode": self.presets["default"]["mode"]}
        return dict(self.native_defaults)

    def default_effort(self, mode):
        return self.presets[mode].get("reasoning_effort") or self.native_defaults["effort"]

    def controls(self, current, models, overrides):
        values = []
        model = current["model"]
        capabilities = models[model]
        plan = current["mode"] == "plan"
        modes = {"readOnly": "Read only"}
        if self.env["write"] and not plan:
            modes["externalSandbox"] = "Project sandbox"
        choices = {"model": {key: row["displayName"] for key, row in models.items()},
                   "effort": {row["reasoningEffort"]: row["reasoningEffort"]
                              for row in capabilities.get("supportedReasoningEfforts", [])},
                   "mode": {key: row["name"] for key, row in self.presets.items()},
                   "permission": modes,
                   "approval": {"on-request": "On request", "untrusted": "Untrusted commands", "never": "Never"}}
        for name, source in (("model", "model"), ("effort", "effort"), ("mode", "mode"),
                             ("permission", "sandboxPolicy"), ("approval", "approvalPolicy")):
            selected = current[source]["type"] if source == "sandboxPolicy" else current[source]
            editable = True
            if name == "permission" and plan:
                selected, editable = "readOnly", False
            if name == "effort":
                selected = selected or capabilities.get("defaultReasoningEffort")
                # A custom model may have no native menu. Report the actual
                # selected effort without inventing additional choices.
                if selected and selected not in choices[name]:
                    choices[name][selected] = selected
                    editable = len(choices[name]) > 1 or name in overrides
            if not isinstance(selected, str) or selected not in choices[name]:
                continue
            values.append({"id": name, "name": name.title(), "value": selected, "inherited": name not in overrides,
                           "effect": "next_turn", "editable": editable,
                           "choices": [{"id": key, "name": text} for key, text in choices[name].items()]})
        writable = self.env["write"] and current["sandboxPolicy"]["type"] == "externalSandbox"
        return {"options": values, "write": writable and current["mode"] != "plan",
                "confirm": current["approvalPolicy"] != "never"}

    def overrides(self, changes, previous, models):
        parameters = {}
        selection = {**previous, **changes}
        mode = selection.get("mode") or self.native_defaults["mode"]
        require(mode in self.presets, "PROVIDER_UNSUPPORTED", "Unavailable collaboration mode")
        if changes.keys() & {"model", "effort", "mode"}:
            model = selection.get("model") or self.native_defaults["model"]
            require(model in models, "PROVIDER_CHANGED", "Model unavailable on this connection")
            effort = selection.get("effort") or self.default_effort(mode)
            supported = models[model].get("supportedReasoningEfforts")
            if effort and supported:
                require(any(item["reasoningEffort"] == effort for item in supported),
                        "PROVIDER_UNSUPPORTED", "The selected model does not support this effort")
            # A null top-level effort is ignored. The complete native preset
            # can clear a previous override and restore model-default effort.
            parameters.update(mode=mode, model=model, effort=effort)
        for key, value in changes.items():
            if key in {"model", "mode", "effort"}:
                continue
            field = {"permission": "sandboxPolicy", "approval": "approvalPolicy"}.get(key, key)
            if value is None:
                value = self.native_defaults[field]
            elif key == "permission":
                require(value == "readOnly" or value == "externalSandbox" and self.env["write"],
                        "PERMISSION_DENIED", "Invalid permission")
                # Codex's workspaceWrite policy derives local writable roots from its profile.
                # The native externalSandbox mode delegates those decisions to the project Host.
                value = ({"type": "externalSandbox", "networkAccess": "enabled" if self.env["network"] == "allow" else "restricted"}
                         if value == "externalSandbox" else {"type": "readOnly", "networkAccess": False})
            parameters[field] = value
        return parameters

    def tools(self):
        tools = [dict(item, type="function") for item in self.project.declarations() if item["name"] in self.direct]
        # The dynamic catalog is immutable for the lifetime of a native thread.
        # A reply needs the Host's active group turn even after the tool is loaded.
        tools.append({"type": "function", "name": DECLARATION["name"],
                      "description": DECLARATION["description"], "inputSchema": DECLARATION["input_schema"]})
        return tools

    async def dynamic(self, params):
        try:
            require(not params.get("namespace"), "PERMISSION_DENIED", "Unknown namespace")
            if params["tool"] == DECLARATION["name"]:
                value = await self.client.workspace_call("group_reply", arguments=params["arguments"])
            else:
                require(params["tool"] in self.direct, "PERMISSION_DENIED", "Unknown project tool")
                value = await self.project.call(params["tool"], params["arguments"],
                                                json.dumps([params["threadId"], params["callId"]]))
                if params["tool"] in WEB_TOOLS and value.get("content") and all(
                        item.get("type") == "text" for item in value["content"]) and "structuredContent" not in value:
                    return {"success": not value["isError"], "contentItems": [
                        {"type": "inputText", "text": item["text"]} for item in value["content"]]}
            text = json.dumps(value, ensure_ascii=False)
            success = not value.get("isError")
        except RuntimeFault as exc:
            text, success = exc.safe_message, False
        return {"contentItems": [{"type": "inputText", "text": text}], "success": success}

    async def open(self, home):
        from websockets.asyncio.server import serve
        from http import HTTPStatus

        def authenticate(socket, request):
            if not secrets.compare_digest(request.headers.get("Authorization", ""), "Bearer " + self.secret):
                return socket.respond(HTTPStatus.UNAUTHORIZED, "A session credential is required")

        self.listener = await serve(self.serve, "127.0.0.1", 0, process_request=authenticate,
                                    origins=[None], max_size=8 * 1024 * 1024, ping_interval=None)
        port = self.listener.sockets[0].getsockname()[1]
        self.config = home / "environments.toml"
        with os.fdopen(os.open(self.config, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "w", encoding="utf-8") as f:
            f.write('default = "workspace"\ninclude_local = false\n[[environments]]\nid = "workspace"\n'
                    f'url = "ws://127.0.0.1:{port}"\nauth_bearer_token = "{self.secret}"\n')

    async def close(self):
        if self.listener:
            self.listener.close()
            await self.listener.wait_closed()
            self.config.unlink(missing_ok=True)
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def decode(self, uri):
        value = urlsplit(uri)
        require(value.scheme == "file" and not value.netloc and not value.query and not value.fragment,
                "INVALID_REQUEST", "Expected a file URI")
        path = unquote(value.path, errors="strict")
        if self.windows:
            path = path.removeprefix("/")
        require(self.path(path).is_absolute(), "INVALID_REQUEST", "Expected an absolute path")
        return str(self.path(path))

    def info(self):
        shell = self.env["shell"][0]
        temp = self.path(self.env["temp_dir"]).as_uri()
        return {"shell": {"name": self.path(shell).stem, "path": shell},
                "platformOs": self.env["os"].lower(), "userHomeDir": self.path(self.env["work_dir"]).as_uri(),
                "cwd": self.path(self.env["project_dir"]).as_uri(), "tempDir": temp,
                "temporaryDirectories": [temp], "capabilities": {"networkProxyLaunch": False,
                "capabilityDiscoverySandbox": False, "environmentConfigRead": False, "sandboxedFileStreaming": False}}

    def launch(self, argv):
        """Translate a native launcher's shell envelope, never the command inside it."""
        if len(argv) == 3:
            shell, flag, script = argv
            if not self.windows and flag.casefold() == "-command" and PureWindowsPath(shell).name.casefold() in {
                "powershell.exe", "pwsh.exe"
            }:
                prefix = "try { [Console]::OutputEncoding=[System.Text.Encoding]::UTF8 } catch {}\n"
                return {"command": script.removeprefix(prefix)}
            if self.windows and flag in {"-c", "-lc"} and PurePosixPath(shell).name in {"sh", "bash", "zsh"}:
                return {"command": script}
        return {"argv": argv}

    async def serve(self, socket):
        from websockets.exceptions import ConnectionClosed
        try:
            await self.receive(socket)
        except ConnectionClosed:
            return

    async def receive(self, socket):
        async for frame in socket:
            packet = json.loads(frame)
            if "id" not in packet:
                continue
            # A waiting read must not block input or termination on this socket.
            if packet["method"] == "process/read" and packet.get("params", {}).get("waitMs"):
                self.schedule(self.respond(socket, packet))
            else:
                await self.respond(socket, packet)

    def schedule(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def respond(self, socket, packet):
        from websockets.exceptions import ConnectionClosed
        try:
            result = await self.dispatch(socket, packet["method"], packet.get("params") or {}, packet["id"])
            response = {"result": result}
        except (RuntimeFault, ValueError, KeyError, TypeError) as error:
            message = error.safe_message if isinstance(error, RuntimeFault) else "Invalid execution request"
            code = -32004 if isinstance(error, RuntimeFault) and error.code == "NOT_FOUND" else -32603
            response = {"error": {"code": code, "message": message}}
        try:
            await socket.send(json.dumps({"id": packet["id"], **response}))
        except ConnectionClosed:
            return

    async def invoke(self, key, tool, **arguments):
        result = await self.client.workspace_call("invoke", action_id=key, tool=tool, arguments=arguments)
        if result.get("error"):
            error = result["error"]
            raise RuntimeFault(error["code"], error.get("safe_message") or "Operation failed")
        return result

    async def dispatch(self, socket, method, args, identity):
        if method == "initialize":
            require(args.get("resumeSessionId") in (None, self.identity), "LOGIN_CHANGED", "Session ended")
            return {"sessionId": self.identity, "environmentInfo": self.info()}
        if method == "environment/info":
            return self.info()
        if method == "environment/status":
            return {"status": "ready"}
        if method.startswith("fs/"):
            path = self.decode(args["path"])
            if method in {"fs/getMetadata", "fs/canonicalize", "fs/readDirectory"}:
                return await self.client.workspace_call("inspect", path=path, operation=method[3:])
            if method == "fs/readFile":
                parts, offset = [], 0
                while True:
                    page = await self.client.workspace_call("inspect", path=path, operation="read", offset=offset)
                    parts.append(page["data"])
                    if page["next_offset"] is None:
                        break
                    offset = page["next_offset"]
                return {"dataBase64": "".join(parts)}
            if method == "fs/writeFile":
                text = base64.b64decode(args["dataBase64"], validate=True).decode()
                draft = await self.invoke(f"open:{identity}", "edit_file", path=path, operation="open")
                await self.invoke(f"edit:{identity}", "edit_file", draft_id=draft["draft_id"], operation="write", content=text)
                await self.invoke(f"commit:{identity}", "edit_file", draft_id=draft["draft_id"], operation="commit")
                return {}
        if method == "process/start":
            pid = args["processId"]
            meta = args.get("metadata") or {}
            thread = meta.get("threadId")
            child = thread not in self.client.threads
            require(pid not in self.processes and meta.get("toolCallId")
                    and (not child or await self.client.delegation.allows(thread, meta.get("turnId"))),
                    "PERMISSION_DENIED", "Unrecognized command")
            key = "process:" + meta["toolCallId"]
            if child:
                key = thread + ":" + key
            result = await self.invoke(key, "exec_command", **self.launch(args["argv"]), cwd=self.decode(args["cwd"]),
                                       tty=args.get("tty", False), yield_time_ms=0)
            self.processes[pid] = result["command_session_id"]
            self.outputs[pid] = ProcessOutput()
            self.schedule(self.stream(socket, pid, result))
            return {"processId": pid}
        if method == "process/read":
            return await self.outputs[args["processId"]].read(args)
        if method in {"process/write", "process/terminate", "process/signal"}:
            session = self.processes.get(args["processId"])
            if method == "process/write":
                if not session:
                    return {"status": "unknownProcess"}
                await self.invoke("input:" + args["writeId"], "write_stdin", command_session_id=session,
                                  chars=base64.b64decode(args["chunk"], validate=True).decode(), yield_time_ms=0)
                return {"status": "accepted"}
            if session:
                await self.invoke("stop:" + session, "write_stdin", command_session_id=session, terminate=True)
            return {"running": bool(session)} if method == "process/terminate" else {}
        raise RuntimeFault("PROVIDER_UNSUPPORTED", "Execution method unavailable")

    async def stream(self, socket, pid, result):
        from websockets.exceptions import ConnectionClosed
        output = self.outputs[pid]
        async def emit(method, **params):
            sequence = output.publish(method, params)
            await socket.send(json.dumps({"method": "process/" + method,
                                          "params": dict(params, seq=sequence, processId=pid)}))

        try:
            count = 0
            while True:
                require(result["state"] in ("starting", "running", "exited"), "UNCERTAIN", "Process unavailable")
                for field in ("stdout", "stderr"):
                    if result[field]:
                        await emit("output", stream=field, data=result[field].encode())
                more = any(result[ref["stream"] + "_next_offset"] < ref["saved_bytes"] for ref in result["output_refs"])
                if result["state"] == "exited" and not more:
                    await emit("exited", exitCode=result["exit_code"])
                    await emit("closed")
                    break
                count += 1
                session = result["command_session_id"]
                result = await self.invoke(f"read:{session}:{count}", "write_stdin", command_session_id=session,
                                           stdout_offset=result["stdout_next_offset"], stderr_offset=result["stderr_next_offset"],
                                           yield_time_ms=0 if more else 1000)
        except (RuntimeFault, OSError, KeyError, ConnectionClosed):
            await socket.close()
        finally:
            self.processes.pop(pid, None)
            def expire():
                if self.outputs.get(pid) is output:
                    del self.outputs[pid]
            asyncio.get_running_loop().call_later(45, expire)
