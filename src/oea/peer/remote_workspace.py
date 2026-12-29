"""Remote execution. A graph pause happens before dispatch of a tool action."""

import asyncio
import base64
import hashlib
import json
import os
import re
import shlex
from typing import Literal

from oea.contracts.configuration import AgentDefinition, ProjectWorkspace, Workspace, MODEL_IMAGE_MAX_BYTES
from oea.contracts.errors import RuntimeFault, require
from oea.peer.store import device, project
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows
from oea.workspace.commands import CommandSessions
from oea.workspace.environment import ExecutionEnvironment, WorkspacePaths
from oea.workspace.service import SCHEMAS, LocalTool


GrantDuration = Literal["hour", "day", "week", "permanent"]
GRANT_HOURS = {"hour": 1, "day": 24, "week": 168, "permanent": None}


def effective_policy(binding):
    if binding["expires_at"] is not None and binding["expires_at"] <= now_ms():
        return "confirm"
    return json.loads(binding["workspace_policy_json"])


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
        kind, title, detail = "input", "向运行中的命令发送输入", args["command_session_id"]
    elif tool == "publish_artifact":
        kind, title, target, detail = "publish", "发布文件", args["path"], args.get("name", "")
    else:
        kind, title = "file", "修改文件"
        target = args.get("path") or "当前草稿"
        detail = args.get("content") or "\n".join(h["new_text"] for h in args.get("hunks", []))
    return {"kind": kind, "operation": args.get("operation", tool), "target": target,
            "detail": detail}, title + " · " + target


class RemoteWorkspace:
    def __init__(self, peers):
        self.peers, self.host, self.store = peers, peers.host, peers.store
        self.sessions = CommandSessions(self.host.root / "peer-commands")
        self.host.registry.register("peers.bind", self.bind)
        self.host.registry.register("peers.agent_wake_policy", self.wake_policy)
        self.host.registry.register("peers.join_agent", self.join_agent)
        self.host.registry.register("peers.workspace_grant", self.grant)
        self.host.registry.register("peers.bindings", self.bindings, read_only=True)

    async def wake_policy(self, agent_id: str, wake_scope: Literal["project_members", "paired_peers", "host_only"],
                          excluded_peer_ids: list[str], expected_revision: int):
        require(all(re.fullmatch("[0-9a-f]{64}", key) for key in excluded_peer_ids), "INVALID_REQUEST", "Invalid device")
        def update(db):
            db.execute("""UPDATE remote_agent_bindings SET wake_scope=?,excluded_peer_ids_json=?,revision=revision+1
                          WHERE agent_id=? AND revision=?""", (wake_scope, encode(excluded_peer_ids), agent_id, expected_revision))
            require(db.changes(), "REVISION_CONFLICT", "Binding changed")
        await self.store.call(update, transaction=True)
        self.peers.notify()
        return {"revision": expected_revision + 1, "wake_scope": wake_scope, "excluded_peer_ids": excluded_peer_ids}

    async def bindings(self):
        def read(db):
            items = rows(db, """SELECT b.*,json_extract(a.config_json,'$.name') agent_name
                           FROM remote_agent_bindings b JOIN agent_definitions a ON b.agent_id=a.id""")
            for item in items:
                item["excluded_peer_ids"] = json.loads(item["excluded_peer_ids_json"])
            hosted = rows(db, """SELECT b.*,p.name project_name,p.folder,p.workspace_json
                          FROM hosted_agent_bindings b JOIN projects p ON p.id=b.project_id""")
            for item in hosted:
                item["workspace_policy_json"] = encode(effective_policy(item))
                item["scope"] = self.host.redact(self.permission_scope(item))
                del item["workspace_json"], item["folder"]
            return {"items": items, "hosted": hosted}
        return await self.store.call(read)

    async def bind(self, peer_id: str, project_id: str, agent_id: str, name: str,
                   workspace_policy: Literal["read_only", "confirm"] = "confirm",
                   wake_scope: Literal["project_members", "paired_peers", "host_only"] = "project_members",
                   excluded_peer_ids: list[str] | None = None):
        """Copy a model Agent into a new binding. Its original instances remain local."""
        source = AgentDefinition.model_validate((await self.host.agents.get(agent_id))["definition"])
        require(not source.execution.program and not source.removed and not source.remote_workspace,
                "INVALID_REQUEST", "Choose a local model Agent")
        identity = new_id("remote")
        copied = AgentDefinition.model_validate(source.model_dump() | {
            "id": identity, "name": name, "remote_workspace": True, "workspace": Workspace(inherit_project=False,
                read_scope="configured", environment_mode="isolated"), "manager": None})
        request = {"project_id": project_id, "agent_id": identity, "policy": workspace_policy, "agent_name": name}
        await self.peers.request(peer_id, "workspace.bind", request, digest(identity))
        def write(db):
            device(db, peer_id)
            require(one(db, "SELECT 1 FROM remote_projects WHERE remote_peer_id=? AND remote_project_id=?",
                        (peer_id, project_id)), "NOT_FOUND", "Refresh the shared projects")
            self.host.agents._save(db, copied, 0)
            db.execute("""INSERT INTO remote_agent_bindings(agent_id,remote_peer_id,remote_project_id,
                          workspace_policy_json,wake_scope,excluded_peer_ids_json) VALUES(?,?,?,?,?,?)""",
                       (identity, peer_id, project_id, encode(workspace_policy), wake_scope, encode(excluded_peer_ids or [])))
        await self.store.call(write, transaction=True)
        self.host.definitions[identity] = copied
        self.host.notify()
        return {"agent_id": identity, "name": name, "peer_id": peer_id, "project_id": project_id}

    async def grant(self, peer_id: str, project_id: str, agent_id: str, expected_revision: int,
                    policy: Literal["read_only", "confirm", "allow", "revoke"],
                    duration: GrantDuration | None = None, approve_ids: list[str] | None = None):
        """The project owner alone may grant unattended execution."""
        def write(db):
            return self.change_policy(db, peer_id, project_id, agent_id, expected_revision, policy,
                                      duration=duration, approve_ids=approve_ids)
        result = await self.store.call(write, transaction=True)
        await self.after_policy(result)
        return {"revision": result["revision"], "policy": policy, "expires_at": result["expires_at"]}

    async def revoke_for_owner(self, phone, request_id, expected_revision):
        def write(db):
            require(self.peers.inbox.scope(db, phone) is None, "PERMISSION_DENIED", "Approval unavailable")
            row = one(db, """SELECT w.peer_id,w.project_id,b.agent_id FROM remote_workspace_approvals w
                      JOIN hosted_agent_bindings b ON b.project_id=w.project_id AND b.peer_id=w.peer_id
                      AND b.agent_id=json_extract(w.payload_json,'$.agent_id')
                      WHERE w.id=? AND b.workspace_policy_json=?""", (request_id, encode("allow")))
            require(row, "NOT_FOUND", "Grant unavailable")
            return self.change_policy(db, row["peer_id"], row["project_id"], row["agent_id"], expected_revision, "confirm")
        result = await self.store.call(write, transaction=True)
        await self.after_policy(result)
        return {"revision": result["revision"], "policy": "confirm"}

    def change_policy(self, db, peer_id, project_id, agent_id, expected_revision, policy, *,
                      duration=None, approve_ids=None):
        require((policy == "allow" and isinstance(duration, str) and duration in GRANT_HOURS)
                or (policy != "allow" and duration is None and not approve_ids),
                "INVALID_REQUEST", "Confirm the duration of unattended access")
        selected = set(approve_ids or ())
        stamp = now_ms()
        hours = GRANT_HOURS.get(duration)
        expires = stamp + hours * 3600000 if hours else None
        args = (peer_id, project_id, agent_id)
        where = " WHERE peer_id=? AND project_id=? AND agent_id=?"
        binding = one(db, "SELECT * FROM hosted_agent_bindings" + where, args)
        require(binding and binding["revision"] == expected_revision, "REVISION_CONFLICT", "Binding changed")
        previous = json.loads(binding["workspace_policy_json"])
        update = {"revision": expected_revision, "policy": policy, "binding": args, "stop": False,
                  "requests": [], "expires_at": expires}
        if previous == policy and binding["expires_at"] == expires and not selected:
            return update
        level = {"revoke": 0, "read_only": 1, "confirm": 2, "allow": 3}
        update["stop"] = level[policy] < level[previous]
        update["revision"] += 1
        if policy == "revoke":
            db.execute("DELETE FROM hosted_agent_bindings" + where, args)
            db.execute("""UPDATE remote_session_members SET left_at=? WHERE peer_id=? AND project_id=?
                       AND remote_ref_id=? AND member_kind='remote_agent'""", (now_ms(), *args))
        else:
            db.execute("UPDATE hosted_agent_bindings SET workspace_policy_json=?,expires_at=?,revision=revision+1" + where,
                       (encode(policy), expires, *args))
        current = one(db, "SELECT revision FROM projects WHERE id=?", (project_id,))
        pending = rows(db, """SELECT id,remote_run_id,payload_json FROM remote_workspace_approvals
                       WHERE peer_id=? AND project_id=? AND json_extract(payload_json,'$.agent_id')=? AND status='pending'""", args)
        for item in pending:
            payload = json.loads(item["payload_json"])
            valid = payload["version"] == [current["revision"], expected_revision]
            if valid and policy in {"allow", "confirm"}:
                payload["version"][1] = update["revision"]
                if item["id"] not in selected:
                    db.execute("UPDATE remote_workspace_approvals SET payload_json=? WHERE id=?",
                               (encode(payload), item["id"]))
                    continue
                selected.remove(item["id"])
                status = "approved"
            else:
                status = "cancelled"
            db.execute("""UPDATE remote_workspace_approvals SET status=?,resolved_at=?,payload_json=? WHERE id=?""",
                       (status, stamp, encode(payload), item["id"]))
            update["requests"].append((item["remote_run_id"], item["id"]))
        require(not selected, "REVISION_CONFLICT", "Refresh the selected requests")
        return update

    async def after_policy(self, update):
        if update["stop"]:
            await self.stop(*update["binding"])
        self.peers.inbox.notify()
        for run_id, request_id in update["requests"]:
            self.wake_approval(update["binding"][0], run_id, request_id)

    def wake_approval(self, peer_id, run_id, request_id):
        connection = self.peers.connections.get(peer_id)
        if connection:
            self.peers.network.task(connection.call("workspace.ready", {"run_id": run_id, "approval_id": request_id}))

    async def stop(self, peer_id, project_id=None, agent_id=None):
        prefix = "peer_" + peer_id + "_"
        if project_id:
            prefix += digest(project_id) + "_"
        if agent_id:
            prefix += digest(agent_id) + "_"
        for identity in tuple(self.sessions.by_run):
            if identity.startswith(prefix):
                await self.sessions.stop_run(identity, "permission_changed")

    async def attach(self, context):
        require(context.scope.source == "platform", "PERMISSION_DENIED", "This binding requires a platform session")
        row = await self.store.call(lambda db: one(db, "SELECT * FROM remote_agent_bindings WHERE agent_id=?",
                                                  (context.definition.id,)))
        require(row, "PERMISSION_DENIED", "Remote binding unavailable")
        context.remote = RemoteWorkspaceAdapter(self.peers, row, context.run["id"])
        context.remote.room = await self.store.call(lambda db: one(db,
            "SELECT * FROM remote_agent_rooms WHERE instance_id=?", (context.instance["id"],)))
        context.remote.description = await context.remote.request("workspace.describe", {})

    @staticmethod
    def validate(db, peer_id, request):
        pid, agent_id = request["project_id"], request["agent_id"]
        current = project(db, device(db, peer_id), pid)
        grant = one(db, "SELECT * FROM hosted_agent_bindings WHERE peer_id=? AND project_id=? AND agent_id=?",
                    (peer_id, pid, agent_id))
        require(grant, "PERMISSION_DENIED", "Binding unavailable")
        return effective_policy(grant), [current["revision"], grant["revision"]]

    async def join_agent(self, agent_id: str, session_id: str):
        binding = await self.store.call(lambda db: one(db, """SELECT r.*,a.project_id FROM remote_agent_bindings r
                  JOIN agent_definitions a ON r.agent_id=a.id WHERE r.agent_id=?""", (agent_id,)))
        require(binding and binding["project_id"], "INVALID_REQUEST", "Choose a project Agent")
        remote = binding["remote_peer_id"]
        params = {"project_id": binding["remote_project_id"], "session_id": session_id, "agent_id": agent_id}
        group = await self.peers.request(remote, "workspace.join", params, digest(agent_id, session_id))
        def create(db):
            previous = one(db, "SELECT * FROM remote_agent_rooms WHERE agent_id=? AND session_id=?", (agent_id, session_id))
            if previous:
                return previous
            session = self.host.sessions._create(db, binding["project_id"], group["name"])
            instance = self.host.instances._create(db, session["id"], agent_id, name=group["name"])
            db.execute("""INSERT INTO remote_agent_rooms(agent_id,session_id,board_id,member_id,instance_id)
                          VALUES(?,?,?,?,?)""", (agent_id, session_id, group["board_id"], group["member_id"], instance["id"]))
            return dict(group, instance_id=instance["id"])
        result = await self.store.call(create, transaction=True)
        self.host.notify()
        return result

    async def wake(self, member, receipt, origin_peer_id):
        key = digest(member["id"], receipt["id"])
        payload = {"agent_id": member["remote_ref_id"], "origin_peer_id": origin_peer_id,
                   "member_id": member["id"], "session_id": member["session_id"], "board_id": receipt["board_id"],
                   "content": receipt["content"], "message_id": receipt["id"]}
        return await self.peers.request(member["peer_id"], "workspace.wake", payload, key)

    async def accept_wake(self, peer_id, params, key):
        from oea.contracts.domain import RunSpec
        def accept(db):
            device(db, peer_id)
            row = one(db, """SELECT a.*,r.instance_id FROM remote_agent_rooms r JOIN remote_agent_bindings a
                             ON a.agent_id=r.agent_id WHERE a.remote_peer_id=? AND r.session_id=? AND r.agent_id=?
                             AND r.member_id=? AND r.board_id=?""", (peer_id, params["session_id"], params["agent_id"],
                             params["member_id"], params["board_id"]))
            require(row, "NOT_FOUND", "Group unavailable")
            origin = params["origin_peer_id"]
            paired = device(db, origin, active=False)
            if (paired and paired["state"] in {"blocked", "paused"} or origin in json.loads(row["excluded_peer_ids_json"])
                    or origin != peer_id and (row["wake_scope"] == "host_only" or row["wake_scope"] == "paired_peers"
                    and not (paired and paired["state"] == "active"))):
                return None
            spec = RunSpec(instance_id=row["instance_id"], idempotency_key=digest(peer_id, key),
                           input={"board_id": params["board_id"], "message_id": params["message_id"], "content": params["content"]})
            run, reused = self.host.runs._submit(db, spec)
            if not reused:
                db.execute("UPDATE runs SET origin_peer_id=? WHERE id=?", (origin, run["id"]))
            return run
        run = await self.store.call(accept, transaction=True)
        if not run:
            return {"status": "NOT_DELIVERED"}
        self.host.launch(run["id"])
        self.host.notify()
        return {"status": "delivered", "run_id": run["id"]}

    async def dispatch(self, peer_id, op, params, key):
        if op == "workspace.detach":
            def detach(db):
                args = (peer_id, params["project_id"], params["agent_id"])
                db.execute("DELETE FROM hosted_agent_bindings WHERE peer_id=? AND project_id=? AND agent_id=?", args)
                db.execute("UPDATE remote_session_members SET left_at=? WHERE peer_id=? AND project_id=? AND remote_ref_id=?",
                           (now_ms(), *args))
            await self.store.call(detach, transaction=True)
            await self.stop(peer_id, params["project_id"])
            return {"status": "detached"}
        if op == "workspace.wake":
            return await self.accept_wake(peer_id, params, key)
        if op == "workspace.join":
            await self.peers.chat.change(params["project_id"], params["session_id"], peer_id, first_access=True)
            def join(db):
                self.validate(db, peer_id, params)
                pid, sid, aid = params["project_id"], params["session_id"], params["agent_id"]
                self.peers.chat.member(db, peer_id, sid)
                session = self.host.members.scope(db, sid, pid)
                require(not session["archived"], "SESSION_ARCHIVED", "Chat unavailable")
                board = one(db, "SELECT id FROM boards WHERE session_id=? AND scope='session'", (sid,))
                db.execute("""INSERT INTO remote_session_members(id,project_id,session_id,peer_id,member_kind,
                              remote_ref_id,display_name,joined_at) SELECT ?,project_id,?,peer_id,'remote_agent',agent_id,
                              agent_name,? FROM hosted_agent_bindings WHERE peer_id=? AND project_id=? AND agent_id=?
                              ON CONFLICT(session_id,peer_id,member_kind,remote_ref_id) DO UPDATE SET left_at=NULL""",
                           (new_id("remote"), sid, now_ms(), peer_id, pid, aid))
                member = one(db, """SELECT id FROM remote_session_members WHERE session_id=? AND peer_id=?
                                 AND member_kind='remote_agent' AND remote_ref_id=?""", (sid, peer_id, aid))
                return {"name": session["name"], "member_id": member["id"], "board_id": board["id"]}
            result = await self.store.call(join, transaction=True)
            self.host.notify()
            self.peers.chat.changed(params["session_id"])
            return result
        if op == "workspace.message":
            member_id = params["member_id"]
            spec = params["spec"]
            spec["idempotency_key"] = digest(peer_id, member_id, spec["idempotency_key"])
            result = await self.peers.chat.send_as(peer_id, member_id, spec)
            return {k: result[k] for k in ("id", "position", "board_id", "issues", "reused")}

        if op == "workspace.ready":
            return await self.resume(peer_id, params["run_id"], params["approval_id"])
        if op == "workspace.bind":
            def register(db):
                peer = device(db, peer_id)
                project(db, peer, params["project_id"])
                require(peer["kind"] == "desktop" and params["policy"] in {"read_only", "confirm"}
                        and re.fullmatch("remote_[0-9a-f]{32}", params["agent_id"]), "PERMISSION_DENIED", "Invalid binding")
                db.execute("""INSERT OR IGNORE INTO hosted_agent_bindings(peer_id,project_id,agent_id,workspace_policy_json,agent_name)
                              VALUES(?,?,?,?,?)""", (peer_id, params["project_id"], params["agent_id"], encode(params["policy"]),
                                                     str(params.get("agent_name", params["agent_id"]))[:80]))
                return {"status": "bound"}
            return await self.store.call(register, transaction=True)
        if op == "workspace.status":
            return await self.status(peer_id, params["approval_id"])
        require(op in {"workspace.prepare", "workspace.invoke", "workspace.describe", "workspace.pull", "workspace.stop"},
                "PERMISSION_DENIED", "Unknown workspace action")
        run_id = params["run_id"]
        require(isinstance(run_id, str) and 0 < len(run_id) < 256, "INVALID_REQUEST", "Invalid run")
        pid = params["project_id"]
        run = "peer_" + peer_id + "_" + digest(pid) + "_" + digest(params["agent_id"]) + "_" + digest(run_id)
        if op == "workspace.stop":
            await self.sessions.stop_run(run)
            return {"status": "stopped"}
        if op == "workspace.describe":
            await self.store.call(lambda db: self.validate(db, peer_id, params))
            env = await self.environment(peer_id, params, run)
            return env.describe() | {"os": os.name, "shell": env.shell(),
                                     "commands_enabled": self.host.tools.providers["exec_command"].commands_enabled}
        if op == "workspace.pull":
            return await self.pull(peer_id, params)
        tool, arguments = params["tool"], params["arguments"]
        require(tool in SCHEMAS and isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key),
                "INVALID_REQUEST", "Unknown workspace action")
        self.host.tools.prepare(tool, arguments)
        def claim(db):
            policy, version = self.validate(db, peer_id, params)
            readonly = read_only(tool, arguments)
            require(readonly or policy != "read_only", "PERMISSION_DENIED", "Read-only workspace")
            row = one(db, """SELECT * FROM remote_workspace_approvals WHERE peer_id=? AND remote_run_id=?
                             AND remote_action_id=?""", (peer_id, run_id, key))
            if row:
                snapshot = json.loads(row["payload_json"])
                require(snapshot["request"] == params, "IDEMPOTENCY_CONFLICT", "Action changed")
                if row["status"] == "pending":
                    return {"status": "awaiting_approval", "approval_id": row["id"]}
                require(row["status"] == "approved", "PERMISSION_DENIED", "The owner declined the action")
                if row["result_json"]:
                    return json.loads(row["result_json"])
                require(snapshot["version"] == version, "REVISION_CONFLICT", "Workspace changed")
            elif policy == "confirm" and not readonly:
                approval_id = new_id("workspace")
                display = arguments
                if tool == "edit_file" and not arguments.get("path"):
                    draft = one(db, """SELECT json_extract(result_json,'$.path') path FROM peer_receipts
                                  WHERE peer_id=? AND op=? AND key=? AND status='draft'""",
                                (peer_id, run_id, arguments.get("draft_id") or arguments.get("event_id")))
                    require(draft, "NOT_FOUND", "Draft unavailable")
                    display = dict(arguments, path=draft["path"])
                details, summary = preview(tool, display)
                subject = one(db, """SELECT b.agent_name,p.name,p.folder,p.workspace_json
                              FROM hosted_agent_bindings b JOIN projects p ON p.id=b.project_id
                              WHERE b.peer_id=? AND b.project_id=? AND b.agent_id=?""",
                              (peer_id, pid, params["agent_id"]))
                details.update(agent_name=subject["agent_name"], project_name=subject["name"],
                               scope=self.permission_scope(subject))
                payload = {"request": params, "agent_id": params["agent_id"], "version": version,
                           "preview": self.host.redact(details)}
                db.execute("""INSERT INTO remote_workspace_approvals(id,peer_id,project_id,remote_run_id,remote_action_id,
                              tool_name,summary,payload_json,status,created_at) VALUES(?,?,?,?,?,?,?,?,'pending',?)""",
                           (approval_id, peer_id, pid, run_id, key, tool, self.host.redact(summary), encode(payload), now_ms()))
                return {"status": "awaiting_approval", "approval_id": approval_id}
            if op == "workspace.prepare":
                return {"status": "ready"}
            from oea.peer.server import receipt, record
            prior = receipt(db, peer_id, op, key, params)
            if prior is not None:
                return prior
            record(db, peer_id, op, key, params, None)
            return None
        result = await self.store.call(claim, transaction=True)
        if result is not None:
            if result.get("status") == "awaiting_approval":
                self.peers.inbox.notify()
            return result
        try:
            env = await self.environment(peer_id, params, run)
            env.paths.materialize()
            value = await self.execute(peer_id, params, env, run, "call_" + digest(peer_id, run, key))
        except RuntimeFault as error:
            value = {"isError": True, "error": {"code": error.code, "safe_message": error.safe_message}}
        value = self.host.redact(value)
        def commit(db):
            db.execute("UPDATE peer_receipts SET status='done',result_json=? WHERE peer_id=? AND op=? AND key=?",
                       (encode(value), peer_id, op, key))
            db.execute("""UPDATE remote_workspace_approvals SET result_json=? WHERE peer_id=? AND remote_run_id=?
                          AND remote_action_id=?""", (encode(value), peer_id, run_id, key))
            event(db, "peer.tool_completed", project_id=pid, data={"peer_id": peer_id, "tool": tool, "key": key})
        await self.store.call(commit, transaction=True)
        await self.store.call(lambda db: self.validate(db, peer_id, params))
        return value

    async def status(self, peer_id, approval_id):
        def read(db):
            row = one(db, "SELECT status,remote_run_id FROM remote_workspace_approvals WHERE peer_id=? AND id=?",
                      (peer_id, approval_id))
            require(row, "NOT_FOUND", "Approval unavailable")
            return row
        return await self.store.call(read)

    def permission_scope(self, project):
        settings = ProjectWorkspace.model_validate_json(project["workspace_json"])
        return {"folder": project["folder"], "network": settings.network,
                "commands": self.host.tools.providers["exec_command"].commands_enabled,
                "references": list(map(str, settings.references)), "write_scope": settings.write_scope,
                "writable": [*settings.writable_project_paths, *map(str, settings.writable_directories)]
                if settings.write_scope == "configured" else [], "denied": list(map(str, settings.denied_directories))}

    async def resolve(self, phone, request_id, approve, *, always=False, duration=None, approve_ids=None):
        require(type(approve) is bool, "INVALID_REQUEST", "Choose a decision")
        def write(db):
            row = one(db, "SELECT * FROM remote_workspace_approvals WHERE id=?", (request_id,))
            require(row, "NOT_FOUND", "Approval unavailable")
            if phone:
                allowed = self.peers.inbox.scope(db, phone)
                require(not always or allowed is None, "PERMISSION_DENIED", "Approval unavailable")
                project(db, device(db, phone), row["project_id"])
            if row["status"] == "pending":
                snapshot = json.loads(row["payload_json"])
                _, current = self.validate(db, row["peer_id"], snapshot["request"])
                if always and current == snapshot["version"]:
                    require(approve, "INVALID_REQUEST", "Choose an approval")
                    update = self.change_policy(db, row["peer_id"], row["project_id"], snapshot["agent_id"],
                                                current[1], "allow", duration=duration,
                                                approve_ids=[request_id, *(approve_ids or [])])
                    return dict(row, status="approved", update=update)
                row["status"] = "approved" if approve else "rejected"
                if current != snapshot["version"]:
                    row["status"] = "cancelled"
                db.execute("UPDATE remote_workspace_approvals SET status=?,resolved_at=? WHERE id=?",
                           (row["status"], now_ms(), request_id))
            return row
        row = await self.store.call(write, transaction=True)
        if row.get("update"):
            await self.after_policy(row["update"])
        else:
            self.peers.inbox.notify()
            self.wake_approval(row["peer_id"], row["remote_run_id"], request_id)
        return {"request_id": request_id, "status": row["status"]}

    async def resume(self, peer_id, run_id, approval_id):
        run = await self.store.call(lambda db: one(db, "SELECT wait_json FROM runs WHERE id=? AND state='waiting'", (run_id,)))
        wait = json.loads(run["wait_json"]) if run else {}
        if wait.get("peer_id") == peer_id and wait.get("approval_id") == approval_id:
            result = await self.peers.request(peer_id, "workspace.status", {"approval_id": approval_id})
            if result["status"] != "pending" and result["remote_run_id"] == run_id:
                await self.host.runs.resume(run_id, "workspace:" + approval_id, refresh_capabilities=False)
        return {}

    async def reconcile(self, peer_id):
        waiting = await self.store.call(lambda db: rows(db, """SELECT id,json_extract(wait_json,'$.approval_id') approval FROM runs
                        WHERE state='waiting' AND json_extract(wait_json,'$.peer_id')=?""", (peer_id,)))
        for item in waiting:
            await self.resume(peer_id, item["id"], item["approval"])

    async def environment(self, peer_id, request, run):
        def read(db):
            self.validate(db, peer_id, request)
            return one(db, "SELECT workspace_json,folder FROM projects WHERE id=?", (request["project_id"],))
        row = await self.store.call(read)
        defaults = ProjectWorkspace.model_validate_json(row["workspace_json"])
        settings = Workspace(sandbox="native", read_scope="configured", environment_mode="isolated").resolved(defaults, row["folder"])
        settings = settings.model_copy(update={"environment": {}})
        identity = "peer_" + digest(peer_id, request["project_id"], request["agent_id"])
        paths = WorkspacePaths.for_instance(settings, identity, run, self.host.root)
        return ExecutionEnvironment(self.host.protect_workspace(paths, identity), settings)

    async def execute(self, peer_id, params, env, run, action):
        from oea.peer.files import RemoteFiles
        files = RemoteFiles(self, peer_id, params, env)
        async def resolve(_):
            return env.paths, env.settings
        tool = LocalTool(params["tool"], resolve_run=resolve, publish=files.publish,
                         commands_enabled=self.host.tools.providers["exec_command"].commands_enabled,
                         file_writes=self.host.file_writes, sessions=self.sessions, changes=files)
        return await tool.invoke({"run_id": run, "action_id": action, "arguments": params["arguments"]})

    async def pull(self, peer_id, params):
        from oea.peer.files import pull
        return await pull(self, peer_id, params)


class RemoteWorkspaceAdapter:
    def __init__(self, peers, row, run_id):
        self.peers, self.peer_id = peers, row["remote_peer_id"]
        self.base = {"project_id": row["remote_project_id"], "agent_id": row["agent_id"], "run_id": run_id}
        self.policy = json.loads(row["workspace_policy_json"])
        self.started_command = False

    async def request(self, op, extra, key=None):
        return await self.peers.request(self.peer_id, op, self.base | extra, key)

    async def image(self, artifact):
        """Read a host-owned image at the model boundary without copying the source tree."""
        from oea.workspace.media import image_bytes
        size = artifact["bytes"]
        require(0 < size <= MODEL_IMAGE_MAX_BYTES, "IMAGE_TOO_LARGE", "Choose a smaller image")
        data = bytearray()
        while len(data) < size:
            chunk = await self.request("workspace.pull", {"artifact_id": artifact["id"], "offset": len(data)})
            raw = base64.b64decode(chunk["data"], validate=True)
            require(chunk["offset"] == len(data) and raw and len(data) + len(raw) <= size
                    and chunk["sha256"] == artifact["sha256"], "ARTIFACT_CHANGED", "Image changed")
            data.extend(raw)
        media, sha = await asyncio.to_thread(image_bytes, data)
        require(sha == artifact["sha256"] and media == artifact["media_type"], "ARTIFACT_CHANGED", "Image changed")
        return "data:" + media + ";base64," + base64.b64encode(data).decode("ascii")

    async def prepare(self, name, arguments, operation_key):
        if read_only(name, arguments):
            return
        require(self.policy != "read_only", "PERMISSION_DENIED", "Read-only binding")
        from langgraph.types import interrupt
        result = await self.request("workspace.prepare", {"tool": name, "arguments": arguments}, digest(operation_key))
        if result.get("status") == "awaiting_approval":
            interrupt({"kind": "confirmation", "peer_id": self.peer_id, "approval_id": result["approval_id"],
                       "prompt": "", "workspace_confirmation": True})

    async def invoke(self, name, request):
        if name == "exec_command":
            self.started_command = True
        result = await self.request("workspace.invoke", {"tool": name, "arguments": request["arguments"]},
                                    digest(request["operation_key"]))
        require(result.get("status") != "awaiting_approval", "PERMISSION_DENIED", "Awaiting owner confirmation")
        return result
