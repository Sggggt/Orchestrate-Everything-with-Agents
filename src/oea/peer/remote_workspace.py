"""Shared executor for authorized provider work and read-only legacy receipts."""

import hashlib
import shlex

from oea.contracts.errors import require
from oea.peer.store import device
from oea.storage.persistence import encode, now_ms, one
from oea.workspace.commands import CommandSessions
from oea.workspace.service import LocalTool


def digest(*parts):
    return hashlib.sha256(encode(parts).encode()).hexdigest()[:32]


def read_only(name, args):
    return name == "view_image" or name == "edit_file" and args["operation"] in {"read", "open", "diff", "event"} or (
        name == "write_stdin" and not any(args.get(k) for k in ("chars", "terminate", "close_stdin")))


def preview(tool, args):
    if tool == "exec_command":
        target = args.get("command") or shlex.join(args.get("argv", []))
        detail = args.get("cwd", "")
        kind, title = "command", "执行命令"
    elif tool == "write_stdin":
        target = args.get("chars") or ("停止命令" if args.get("terminate") else "结束输入")
        kind, title, detail = "input", "向运行中的命令发送输入", ""
    elif tool == "publish_artifact":
        kind, title, target, detail = "publish", "发布文件", args["path"], args.get("name", "")
    else:
        kind, title = "file", "修改文件"
        target = args.get("path") or "当前草稿"
        detail = args.get("content") or "\n".join(h["new_text"] for h in args.get("hunks", []))
    return {"kind": kind, "operation": args.get("operation"), "target": target,
            "detail": detail}, title + " · " + target


class RemoteWorkspace:
    def __init__(self, peers):
        self.peers, self.host, self.store = peers, peers.host, peers.store
        self.sessions = CommandSessions(self.host.root / "peer-commands")

    async def stop(self, peer_id, project_id=None, agent_id=None):
        prefix = "peer_" + peer_id + "_"
        if project_id:
            prefix += digest(project_id) + "_"
        if agent_id:
            prefix += digest(agent_id) + "_"
        for identity in tuple(self.sessions.by_run):
            if identity.startswith(prefix):
                await self.sessions.stop_run(identity, "permission_changed")

    async def dispatch(self, peer_id, op, params, key):
        if op == "workspace.detach":
            # A project deleted offline may still have an outstanding cleanup.
            def detach(db):
                device(db, peer_id)
                scope = peer_id, params["project_id"], params["agent_id"]
                db.execute("DELETE FROM hosted_agent_bindings WHERE peer_id=? AND project_id=? AND agent_id=?", scope)
                db.execute("""UPDATE remote_session_members SET left_at=? WHERE member_kind='remote_agent'
                              AND peer_id=? AND project_id=? AND remote_ref_id=? AND left_at IS NULL""", (now_ms(), *scope))
            await self.store.call(detach, transaction=True)
            return {"status": "detached"}
        require(op == "workspace.status", "PERMISSION_DENIED", "Workspace binding unavailable")
        return await self.status(peer_id, params["approval_id"])

    async def status(self, peer_id, approval_id):
        def read(db):
            device(db, peer_id)
            row = one(db, "SELECT status,remote_run_id FROM remote_workspace_approvals WHERE peer_id=? AND id=?",
                      (peer_id, approval_id))
            require(row, "NOT_FOUND", "Approval unavailable")
            return row
        return await self.store.call(read)


async def execute(workspace, peer_id, params, env, run, action):
    from oea.peer.files import RemoteFiles
    files = RemoteFiles(workspace, peer_id, params, env)
    async def resolve(_):
        return env.paths, env.settings
    tool = LocalTool(params["tool"], resolve_run=resolve, publish=files.publish,
                     commands_enabled=workspace.host.tools.providers["exec_command"].commands_enabled,
                     file_writes=workspace.host.file_writes, sessions=workspace.sessions, changes=files)
    return await tool.invoke({"run_id": run, "action_id": action, "arguments": params["arguments"]})
