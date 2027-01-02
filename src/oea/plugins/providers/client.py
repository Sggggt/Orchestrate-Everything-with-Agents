"""Host side of the private provider protocol, independent of vendor APIs."""

import asyncio
import os
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
import sys

from oea.contracts.errors import RuntimeFault, require
from oea.collaboration.wakes import WakeGate
from oea.plugins.providers import catalog
from oea.plugins.providers.transport import Connection


@dataclass(frozen=True)
class Registration:
    spec: catalog.ProviderSpec
    root: Path
    revision: int
    compatible_revision: int | None = None

    @property
    def adapter_revision(self):
        return self.compatible_revision or self.revision

    @cached_property
    def projectable(self):
        return catalog.projection_supported(self.spec, self.root)

    def available(self, folder, commands):
        installed = bool(folder and (self.root / "provider.py").is_file() and catalog.command(self.spec) is not None)
        detail = "" if installed else f"请先在电脑上安装并登录 {self.spec.name}。"
        if not folder:
            detail = "请先在电脑的项目设置中绑定可用的原件目录。"
        return {"id": self.spec.id, "name": self.spec.name, "available": installed,
                "presentation": self.spec.presentation, "native_id": self.spec.native_id,
                "logo_revision": self.revision if self.spec.logo else None,
                "logo": f"/api/ui/conversation/logo/{self.spec.id}?revision={self.revision}" if self.spec.logo else None,
                "detail": detail, "capabilities": self.spec.capabilities,
                "launch_modes": [m.model_dump() for m in self.spec.launch_modes] if commands else []}


class Client:
    def __init__(self, registration, scope, emit, authority, worker=None, *, projection=None):
        self.registration = registration
        self.projection = projection
        self.workspace = self.work_turn = self.preparation = None
        self.preparing_turn = None
        self.group_message = None
        self.callbacks = set()
        self.scope, self.worker, self.emit = scope, worker, emit
        self.project, _, self.directory = scope
        self.member = None
        self.usage_account = None
        self.thread_id = None
        self.signed_out = None
        self.backlog = None
        self.provider = registration.spec.id
        self.authority = authority
        self.locks = {}
        self.active_turns = set()
        self.pending_writes = 0
        self.unavailable_controls = {}
        self.wake_gates = {}
        self.opening = asyncio.Lock()
        self.rpc = None
        self.closed = False

    def lock(self, tid):
        return self.locks.setdefault(tid, asyncio.Lock())

    def wake_gate(self, tid):
        if tid not in self.wake_gates:
            self.wake_gates[tid] = WakeGate()
        return self.wake_gates[tid]

    def end_waits(self):
        for gate in self.wake_gates.values():
            gate.signal(close=True)
        self.wake_gates.clear()

    async def receive(self, packet):
        event = packet["params"]
        if packet["method"] == "workspace":
            task = asyncio.create_task(self.workspace_reply(packet["id"], event, self.work_turn))
            self.callbacks.add(task)
            task.add_done_callback(self.callbacks.discard)
            return
        if isinstance(event, dict) and event.get("kind") == "provider" and event.get("turn_idle"):
            self.active_turns.discard(event.get("thread_id"))
            gate = self.wake_gates.get(event.get("thread_id"))
            if gate:
                gate.signal()
        if self.signed_out is not None:
            # A retiring worker's events do not belong to a subsequent login.
            if event.get("kind") == "provider":
                self.signed_out.set()
            return
        if (not self.closed and packet["method"] == "event" and isinstance(event, dict)
                and event.get("kind") == "provider.usage"):
            if "account" in event:
                self.usage_account = event["account"]
            if event.get("limits") or event.get("record"):
                await self.emit({**event, "worker": self.worker, "provider": self.provider, "project_id": self.project})
            return
        if (not self.closed and self.worker and packet["method"] == "event" and isinstance(event, dict)
                and event.get("kind") == "provider.transcript"):
            await self.emit({"kind": "provider.transcript", "worker": self.worker, "thread_id": event["thread_id"],
                             "items": event["items"]})
            return
        if (not self.closed and packet["method"] == "event" and isinstance(event, dict)
                and event.get("kind") in ("provider", "provider.controls", "provider.delta", "provider.activity")
                and isinstance(event.get("thread_id"), str)):
            await self.emit({**event, "provider": self.provider, "project_id": self.project})

    async def workspace_reply(self, identity, params, turn):
        try:
            require(self.workspace and not self.closed, "PERMISSION_DENIED", "No active workspace")
            value = await self.authority.workspace_call(self, turn, params)
            reply = {"id": identity, "result": value}
        except (RuntimeFault, ValueError, KeyError, TypeError) as error:
            reply = {"id": identity, "error": error.code if isinstance(error, RuntimeFault) else "INVALID_REQUEST"}
        if not self.closed and self.rpc and not self.rpc.reader.done():
            await self.rpc.write(reply)

    async def disconnected(self):
        self.active_turns.clear()
        self.end_waits()
        # Do not infer a cancelled turn from the worker disappearing.
        if self.signed_out is not None:
            self.signed_out.set()
            return
        for tid in list(self.locks):
            await self.receive({"method": "event", "params": {"kind": "provider", "thread_id": tid,
                                                                  "worker_disconnected": True}})

    @staticmethod
    def error(error):
        return RuntimeFault(error["code"], error["message"])

    async def connect(self):
        async with self.opening:
            require(not self.closed, "PLUGIN_DISABLED", "会话插件已停用或更换。")
            if self.rpc and not self.rpc.reader.done():
                return
            if self.rpc:
                require(not self.worker, "PROVIDER_DISCONNECTED", "独立对话进程已结束，请核对原对话。")
                await self.rpc.close()
            spec = self.registration.spec
            executable = catalog.command(spec)
            require(executable is not None, "PROVIDER_MISSING", "未找到会话插件需要的客户端。")
            path = self.registration.root / "provider.py"
            require(path.is_file() and path.resolve() == path, "INVALID_PLUGIN_PATH", "会话插件入口不可用。")
            rpc = Connection(self.receive, self.disconnected, self.error)
            env = None
            if self.projection:
                require(catalog.projection_supported(spec, self.registration.root),
                        "PROVIDER_UNSUPPORTED", "Provider changed")
                env = dict(os.environ, OEA_PROJECTED_PROVIDER=self.projection, OEA_CLIENT_PRODUCT=spec.name,
                           OEA_PROJECTED_DATA_DIR=str(self.authority.host.root))
            await rpc.open(path.parent, [sys.executable, "-I", "-B", str(catalog.ROOT / "worker.py"), str(path)], env=env)
            try:
                reply = await rpc.request("initialize", {"protocol": spec.protocol, "provider": spec.id,
                    "directory": str(self.directory), "project": self.project, "executable": executable,
                    "workspace_build": self.workspace["build"] if self.workspace else None})
                require(reply == {"protocol": spec.protocol}, "PROVIDER_UNSUPPORTED", "会话插件协议不匹配。")
            except (RuntimeFault, asyncio.CancelledError):
                await rpc.close()
                raise
            self.rpc = rpc

    async def call(self, method, tid=None, **params):
        if self.projection:
            require((method in {"new", "resume", "prepare", "send", "wake", "history", "stop", "approve",
                                "children", "child_history"} or self.workspace is not None and method in {
                                    "bind_workspace", "workspace_reload", "workspace_controls", "workspace_configure"})
                    and not params.get("launch_mode") and not params.get("session"),
                    "PERMISSION_DENIED", "The projected session cannot change its permission mode")
        if method not in ("send", "wake"):
            await self.connect()
        require(not self.closed and self.rpc and not self.rpc.reader.done(),
                "PROVIDER_DISCONNECTED", "插件连接已结束，请核对原对话。")
        if tid is not None:
            params["thread_id"] = tid
        # The grant is set by the Host, never by the paired request.
        if self.projection:
            params["_projected_commands"] = self.workspace is None and self.authority.host.tools.providers["exec_command"].commands_enabled
            params["_managed_write"] = self.workspace is None and self.authority.managed_write(self)
        starting = method in ("send", "wake") and tid not in self.active_turns
        writing = method in {"new", "prepare", "send", "wake", "resume", "stop", "approve", "configure"}
        if writing:
            self.pending_writes += 1
        if starting:
            # Idle can arrive on the reader before the submission response.
            self.active_turns.add(tid)
        try:
            result = await self.rpc.request(method, {**params, "_commands": self.authority.commands_enabled})
        except RuntimeFault as error:
            if starting and error.code not in ("PROVIDER_TIMEOUT", "PROVIDER_DISCONNECTED", "UNCERTAIN", "OUTCOME_UNCERTAIN"):
                self.active_turns.discard(tid)
            raise
        finally:
            if writing:
                self.pending_writes -= 1
        require(isinstance(result, dict), "PROVIDER_ERROR", "插件响应格式无效。")
        if method in ("send", "wake", "history", "resolve", "stop", "resume", "approve") and tid:
            if result.get("state") in {"idle", "completed", "failed", "cancelled", "interrupted"}:
                self.active_turns.discard(tid)
            elif (method in ("resume", "resolve", "history") and result.get("state") in {"running", "waiting"}
                  and not result.get("read_only")):
                self.active_turns.add(tid)
        if method in ("children", "child_history"):
            require(result.pop("thread_id", None) == tid and isinstance(result.get("items"), list)
                    and (method == "children" or result.get("id") == params.get("child_id") and result.get("read_only") is True),
                    "PROVIDER_ERROR", "Invalid child conversation response")
        if method in ("resolve", "resume", "history", "prepare", "new"):
            field = self.registration.spec.native_id or "id"
            identity = result.pop(field, None)
            require(isinstance(identity, str) and 0 < len(identity) <= 256 and identity.isprintable()
                    and identity.strip() == identity and result.get("id", identity) == identity
                    and (tid is None or identity == tid), "PROVIDER_ERROR", "插件返回的会话身份不匹配。")
            result["id"] = identity
        return result

    async def close(self):
        self.closed = True
        for task in self.callbacks:
            task.cancel()
        if self.callbacks:
            await asyncio.gather(*self.callbacks, return_exceptions=True)
        self.active_turns.clear()
        self.end_waits()
        if self.signed_out is not None:
            self.signed_out.set()
        async with self.opening:
            if self.rpc:
                await self.rpc.close(timeout=5)
