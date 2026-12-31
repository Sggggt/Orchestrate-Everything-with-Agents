"""Hermes ScriptBackend backed by a single project work action.

Only the Python runtime hosting Hermes imports its provider ABCs. The native
shell composes Bash scripts, while OEA retains the command tree and output.
"""

import asyncio
import hashlib
import io
import json
from pathlib import PurePosixPath, PureWindowsPath
from queue import SimpleQueue
import subprocess
import threading

from oea.contracts.errors import RuntimeFault, require


class Output(io.TextIOBase):
    """Hermes drains non-file streams by iteration, including partial lines."""

    def __init__(self):
        self.parts = SimpleQueue()
        self.pending = ""
        self.eof = False

    def readable(self):
        return True

    def __next__(self):
        if not self.eof:
            data = self.parts.get()
            if data is not None:
                return data
            self.eof = True
        raise StopIteration

    def read(self, size=-1):
        if size < 0:
            data, self.pending = self.pending, ""
            return data + "".join(self)
        while not self.eof and (size < 0 or len(self.pending) < size):
            self.pending += next(self, "")
        data, self.pending = self.pending[:size], self.pending[size:]
        return data


class ProjectProcess:
    """Expose only the captured command, never a host PID or local fallback."""

    def __init__(self, owner, key, page, stdin):
        self.owner, self.key = owner, key
        self.identity = page["command_session_id"]
        self.stdout = Output()
        self.done = asyncio.run_coroutine_threadsafe(self._drain(page, stdin), owner.loop)

    async def _observe(self, step, **arguments):
        return await self.owner.invoke("write_stdin", f"{self.key}.{step}",
                                       command_session_id=self.identity, **arguments)

    async def _drain(self, page, stdin):
        offsets = {"stdout_offset": 0, "stderr_offset": 0}
        try:
            step = 0
            while True:
                sizes = {ref["stream"]: ref["saved_bytes"] for ref in page["output_refs"]}
                more = False
                for stream in ("stdout", "stderr"):
                    if page[stream]:
                        self.stdout.parts.put(page[stream])
                    offset = page[stream + "_next_offset"]
                    more |= offset < sizes[stream] and offset > offsets[stream + "_offset"]
                    offsets[stream + "_offset"] = offset
                if page["state"] == "exited" and not more:
                    require(page.get("process_stopped") and type(page["exit_code"]) is int,
                            "UNCERTAIN", "Command exit not confirmed")
                    require(not any(ref.get("truncated") for ref in page["output_refs"]),
                            "OUTPUT_TRUNCATED", "The complete command output was not retained")
                    return page["exit_code"]
                step += 1
                args = dict(offsets, yield_time_ms=0 if more else 1000)
                if step == 1 and page["state"] != "exited":
                    args["close_stdin"] = True
                    if stdin is not None:
                        args["chars"] = stdin
                try:
                    page = await self._observe(step, **args)
                except RuntimeFault as error:
                    if error.code != "COMMAND_NOT_RUNNING" or not args.get("close_stdin"):
                        raise
                    # A short command can exit before the input pipe is closed.
                    page = await self._observe("final", yield_time_ms=0, **offsets)
        finally:
            self.stdout.parts.put(None)

    @property
    def returncode(self):
        return self.poll()

    def poll(self):
        return self.done.result() if self.done.done() else None

    def wait(self, timeout=None):
        try:
            return self.done.result(timeout)
        except TimeoutError:
            if self.done.done():
                return self.done.result()
            raise subprocess.TimeoutExpired("bash", timeout) from None

    def kill(self):
        if self.done.done():
            self.done.result()
            return
        try:
            result = self.owner.sync(self._observe("kill", terminate=True, yield_time_ms=0))
        except RuntimeFault as error:
            if error.code != "COMMAND_NOT_RUNNING":
                raise
            result = self.owner.sync(self._observe("stop-status", yield_time_ms=0))
        require(result.get("process_stopped"), "UNCERTAIN", "Command stop not confirmed")


class ProjectScripts:
    """Bound at native invocation entry, before the first shell bootstrap."""

    def __init__(self, environment, callback, invocation):
        require(type(invocation) in (str, int) and str(invocation), "INVALID_REQUEST", "Missing native action")
        require(environment["commands"], "PERMISSION_DENIED", "The project does not allow commands")
        self.loop = asyncio.get_running_loop()
        self.thread = threading.get_ident()
        self.callback = callback
        self.path = PureWindowsPath if environment["path_separator"] == "\\" else PurePosixPath
        self.cwd = environment["project_dir"] or environment["work_dir"]
        self.scratch = environment.get("temp_dir") or str(self.path(environment["work_dir"]) / "tmp")
        require(self.path(self.cwd).is_absolute() and self.scratch and self.path(self.scratch).is_absolute(),
                "PROVIDER_UNSUPPORTED", "The project must supply its work and temporary directories")
        # ScriptBackend emits Bash, even on a Windows program machine. A
        # Windows work machine has a separate native terminal contract.
        shell = environment["shell"][0]
        if self.path is PureWindowsPath:
            require(self.path(shell).name.lower() in {"powershell.exe", "pwsh.exe", "powershell", "pwsh"},
                    "PROVIDER_UNSUPPORTED", "The Windows terminal requires the project's PowerShell")
        self.shell = shell if self.path(shell).name == "bash" else "/bin/bash"
        self.key = hashlib.sha256(json.dumps(["hermes", invocation]).encode()).hexdigest()
        self.lock = threading.Lock()
        self.sequence = 0
        self.closed = False
        self.running = set()

    def sync(self, operation):
        if threading.get_ident() == self.thread:
            operation.close()
            raise RuntimeFault("PROVIDER_ERROR", "Run Hermes terminal operations in a tool worker")
        return asyncio.run_coroutine_threadsafe(operation, self.loop).result()

    async def invoke(self, tool, action_id, **arguments):
        page = await self.callback("invoke", tool=tool, arguments=arguments, action_id=action_id)
        if page.get("state") not in {"starting", "running", "exited"}:
            error = page.get("error") or {}
            raise RuntimeFault(error.get("code", "UNCERTAIN"),
                               error.get("safe_message") or error.get("message") or "Command state unavailable")
        return page

    def start(self, request):
        require(self.path is PurePosixPath, "PROVIDER_UNSUPPORTED", "Bash scripts require a POSIX workspace")
        argv = [self.shell, "-lc" if request.login else "-c", request.script]
        return self.launch(self.cwd, request.timeout, request.stdin, argv=argv)

    def launch(self, cwd, timeout, stdin, **command):
        with self.lock:
            require(not self.closed, "PERMISSION_DENIED", "Terminal closed")
            self.sequence += 1
            key = f"{self.key}.{self.sequence}"
        try:
            page = self.sync(self.invoke("exec_command", key, cwd=cwd, **command,
                                         timeout_seconds=timeout, yield_time_ms=0))
        except (RuntimeFault, OSError):
            # Hermes retries foreground exceptions. Never assign a second
            # start key to an action whose first outcome is unresolved.
            with self.lock:
                self.closed = True
            raise
        process = ProjectProcess(self, key, page, stdin)
        with self.lock:
            if not self.closed:
                self.running.add(process)
                accepted = True
            else:
                accepted = False
        if not accepted:
            process.kill()
            raise RuntimeFault("PERMISSION_DENIED", "Terminal closed during startup")
        process.done.add_done_callback(lambda _: self._finished(process))
        return process

    def _finished(self, process):
        with self.lock:
            self.running.discard(process)
            if process.done.cancelled() or process.done.exception() is not None:
                self.closed = True

    def close(self):
        with self.lock:
            self.closed = True
            running = tuple(self.running)
        errors = []
        for process in running:
            try:
                process.kill()
            except (RuntimeFault, OSError) as error:
                errors.append(error)
        if errors:
            raise ExceptionGroup("Terminal stop not confirmed", errors)


class PowerShellTerminal:
    """Windows command-only environment. Never translate Hermes Bash file helpers."""

    uses_host_filesystem = False
    is_local = False

    def __init__(self, scripts, timeout):
        self.scripts = scripts
        self.cwd = scripts.cwd
        self.timeout = timeout

    def get_temp_dir(self):
        return self.scripts.scratch

    def execute(self, command, cwd="", *, timeout=None, stdin_data=None, rewrite_compound_background=True,
                bounded_capture=False, yield_handler=None, allow_cwd_fallback=False):
        require(not yield_handler and rewrite_compound_background,
                "PROVIDER_UNSUPPORTED", "Background handoff is unavailable")
        directory = PureWindowsPath(self.cwd, cwd)
        require(directory.is_absolute(), "INVALID_REQUEST", "Absolute project directory required")
        proc = self.scripts.launch(str(directory), timeout or self.timeout, stdin_data, command=command)
        output = proc.stdout.read()
        return {"output": output, "returncode": proc.wait()}

    def cleanup(self):
        self.scripts.close()


def terminal_provider(scripts):
    """Construct the native in-process provider without importing Hermes in the Host."""
    from agent.terminal_env_provider import ScriptBackend, TerminalEnvironmentProvider

    class Backend(ScriptBackend):
        def start(self, request):
            return scripts.start(request)

        def close(self):
            scripts.close()

    class Terminal(TerminalEnvironmentProvider):
        name = "project"
        is_remote = True
        is_container = True
        skip_container_guards = False
        default_cwd = scripts.path(scripts.cwd).as_posix()

        def is_available(self):
            return not scripts.closed

        def create_environment(self, *, cwd, timeout, **kwargs):
            require(not cwd or scripts.path(cwd) == scripts.path(scripts.cwd), "PERMISSION_DENIED",
                    "The terminal must start in the bound project")
            if scripts.path is PureWindowsPath:
                return PowerShellTerminal(scripts, timeout)
            return Backend().open(cwd=self.default_cwd, timeout=timeout,
                                  scratch=scripts.path(scripts.scratch).as_posix())

    return Terminal()
