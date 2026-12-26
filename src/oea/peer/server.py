"""Allowlisted collaboration operations. Network identity is supplied by the transport."""

import base64
import hashlib
import json
import re

from pydantic import ValidationError

from oea.contracts.configuration import AgentDefinition
from oea.contracts.errors import RuntimeFault, require
from oea.peer.store import device, project
from oea.storage.persistence import encode, now_ms, one

ASSETS = {"agents.create", "agents.save", "agents.set_archived", "agents.remove", "agents.set_model", "projects.update"}
EDITABLE = {"name", "description", "instructions", "enabled", "model_ref"}
READ = {"agents.list": "agents", "sessions.list": "sessions", "instances.list": "instances",
        "members.list": "members", "messages.list": "chat", "instances.history": "history"}


def fingerprint(params):
    return hashlib.sha256(encode(params).encode()).hexdigest()


def receipt(db, peer_id, op, key, params):
    require(isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key), "INVALID_REQUEST", "Use a stable request key")
    row = one(db, "SELECT * FROM peer_receipts WHERE peer_id=? AND op=? AND key=?", (peer_id, op, key))
    if row:
        require(row["request_hash"] == fingerprint(params), "IDEMPOTENCY_CONFLICT", "Request changed")
        require(row["result_json"], "UNCERTAIN", "Check the previous outcome")
        return json.loads(row["result_json"])


def record(db, peer_id, op, key, params, result):
    pid = (params.get("project_id") or params.get("definition", {}).get("project_id")) if op in ASSETS or op == "workspace.invoke" else None
    db.execute("""INSERT INTO peer_receipts(peer_id,op,key,request_hash,status,result_json,created_at,project_id)
                  VALUES(?,?,?,?,?,?,?,?)""", (peer_id, op, key, fingerprint(params),
                  "done" if result is not None else "started", encode(result) if result is not None else None, now_ms(), pid))


def check_fields(params, permitted):
    require(isinstance(params, dict) and not params.keys() - permitted, "PERMISSION_DENIED", "Unavailable fields")


class Server:
    def __init__(self, service):
        self.service, self.host, self.store = service, service.host, service.store

    def snapshot(self, db, op, params, current):
        revision = params.get("expected_revision")
        creating = op == "agents.create"
        require(creating or type(revision) is int, "INVALID_REQUEST", "Supply the current revision")
        identity = params.get("agent_id")
        if op == "projects.update":
            check_fields(params, {"name", "project_id", "expected_revision"})
            before, changes = current, {"name": params["name"].strip()}
            require(0 < len(changes["name"]) <= 80, "INVALID_REQUEST", "Invalid project name")
            require(current["revision"] == revision, "REVISION_CONFLICT", "Refresh the project")
        else:
            definition = params.get("definition", {})
            if op in {"agents.save", "agents.create"}:
                check_fields(params, {"definition", "expected_revision", "project_id"})
                check_fields(definition, EDITABLE | {"id", "project_id"})
                identity = definition["id"]
                require(definition.get("project_id", current["id"]) == current["id"], "NOT_FOUND", "Agent unavailable")
                changes = {k: v for k, v in definition.items() if k in EDITABLE}
            else:
                field = {"agents.set_model": "model_ref", "agents.set_archived": "archived", "agents.remove": "removed"}[op]
                check_fields(params, {"project_id", "agent_id", "expected_revision", field})
                changes = {field: True if field == "removed" else params[field]}
                if field == "archived":
                    require(type(changes[field]) is bool, "INVALID_REQUEST", "Choose an archive status")
            if creating:
                before, revision = {"project_id": current["id"], "id": identity}, 0
            else:
                saved = one(db, "SELECT * FROM agent_definitions WHERE id=? AND project_id=?", (identity, current["id"]))
                require(saved, "NOT_FOUND", "Agent unavailable")
                require(saved["revision"] == revision, "REVISION_CONFLICT", "Refresh the Agent")
                before = json.loads(saved["config_json"])
                require(not before.get("remote_workspace"), "NOT_FOUND", "Agent unavailable")
                before["archived"] = before.get("archived_enabled") is not None
            if op not in {"agents.remove", "agents.set_archived"}:
                self.definition(before, changes)
        diff = [{"field": field, "before": before.get(field), "after": value} for field, value in changes.items()
                if before.get(field) != value]
        for entry in diff:
            if entry["field"] == "instructions":
                entry["before"] = (entry["before"] or {}).get("system", "")
                entry["after"] = entry["after"].get("system", "")
        return {"op": op, "agent_id": identity, "expected_revision": revision, "project_revision": current["revision"],
                "project_id": current["id"], "changes": changes, "diff": diff}

    def definition(self, current, changes):
        source = {k: v for k, v in current.items() if k != "archived"}
        if "instructions" in changes:
            check_fields(changes["instructions"], {"system"})
            changes = dict(changes, instructions=source.get("instructions", {}) | changes["instructions"])
        definition = AgentDefinition.model_validate(source | changes)
        definition = self.host.model_profiles.canonical(definition)
        self.host.model_profiles.validate(definition)
        self.host.plugins.validate_bindings(definition)
        return definition

    def apply(self, db, payload):
        op, changes = payload["op"], payload["changes"]
        pid, identity, revision = payload["project_id"], payload["agent_id"], payload["expected_revision"]
        if op == "projects.update":
            db.execute("UPDATE projects SET name=?,revision=revision+1 WHERE id=? AND revision=?", (changes["name"], pid, revision))
            require(db.changes(), "REVISION_CONFLICT", "Project changed")
            from oea.storage.persistence import event
            event(db, "project.updated", project_id=pid)
            return {"revision": revision+1}
        if op in {"agents.set_archived", "agents.remove"}:
            action = "remove" if op == "agents.remove" else "archive" if changes["archived"] else "restore"
            definition, revision, _ = self.host.agents._lifecycle(db, pid, identity, revision, action)
        else:
            if op == "agents.create":
                source = {"project_id": pid, "id": identity}
            else:
                row = one(db, "SELECT config_json,revision FROM agent_definitions WHERE id=? AND project_id=?", (identity, pid))
                require(row and row["revision"] == revision, "REVISION_CONFLICT", "Agent changed")
                source = json.loads(row["config_json"])
            definition = self.definition(source, changes)
            revision = self.host.agents._save(db, definition, revision)
        return {"agent_id": identity, "definition": definition, "revision": revision, "purge": op == "agents.remove"}

    async def committed(self, change):
        definition = change.get("definition")
        if definition:
            if definition.removed:
                self.host.definitions.pop(definition.id, None)
            else:
                self.host.definitions[definition.id] = definition
            await self.host.revalidate_commands(agent_id=definition.id)
            if change["purge"]:
                await self.host.workspace_lifecycle.purge("agent", definition.id)
        else:
            await self.service.publish()
        self.host.notify()

    async def mutation(self, peer_id, op, params, key):
        def write(db):
            peer = device(db, peer_id)
            if op != "inbox.send":
                pid = params.get("project_id") or params.get("definition", {}).get("project_id")
                current = project(db, peer, pid)
            existing = receipt(db, peer_id, op, key, params)
            if existing:
                return existing, None
            change = None
            if op == "inbox.send":
                content = params["content"]
                require(isinstance(content, str) and 0 < len(content.strip()) <= 65536, "INVALID_REQUEST", "Empty message")
                result = self.service.inbox.insert(db, peer, key, self.host.redact(content))
            else:
                snapshot = self.snapshot(db, op, params, current)
                if current["approval_required"]:
                    result = self.service.inbox.insert(db, peer, key, current["name"], payload=snapshot)
                else:
                    change = self.apply(db, snapshot)
                    result = {"status": "approved", "revision": change["revision"]}
            record(db, peer_id, op, key, params, result)
            return result, change
        try:
            result, change = await self.store.call(write, transaction=True)
        except (ValidationError, KeyError, TypeError, AttributeError):
            raise RuntimeFault("INVALID_REQUEST", "Invalid asset change") from None
        if change:
            await self.committed(change)
        self.service.inbox.notify()
        return result

    async def dispatch(self, peer_id, op, params, key):
        if op in ASSETS or op == "inbox.send":
            return await self.mutation(peer_id, op, params, key)
        if op == "projects.list":
            return {"items": (await self.service.directory(peer_id))["items"], "cursor": None}
        pid = params.get("project_id")
        def access(db):
            return project(db, device(db, peer_id), pid)
        if op == "inbox.status" or op == "inbox.cancel":
            def status(db):
                device(db, peer_id)
                row = one(db, "SELECT id AS request_id,status,project_id FROM inbox_items WHERE id=? AND peer_id=?",
                          (params["request_id"], peer_id))
                require(row, "NOT_FOUND", "Request unavailable")
                if row["project_id"]:
                    project(db, device(db, peer_id), row["project_id"])
                if op == "inbox.cancel" and row["status"] == "pending":
                    from oea.peer.store import cancel_inbox
                    cancel_inbox(db, "id=?", [row["request_id"]])
                    row["status"] = "cancelled"
                if row["status"] == "approved":
                    saved = one(db, """SELECT r.result_json FROM inbox_items i JOIN peer_receipts r ON
                                  i.peer_id=r.peer_id AND i.operation=r.op AND i.idempotency_key=r.key WHERE i.id=?""",
                                (row["request_id"],))
                    if saved and saved["result_json"]:
                        row.update(json.loads(saved["result_json"]))
                    elif saved:
                        row["status"] = "pending"
                return row
            result = await self.store.call(status, transaction=op == "inbox.cancel")
            if op == "inbox.cancel":
                self.service.inbox.notify()
            return result
        if op == "workflows.run":
            await self.store.call(access)
            check_fields(params, {"project_id", "workflow_id", "inputs"})
            require(isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key), "INVALID_REQUEST", "Missing request key")
            result = await self.host.registry.call(op, dict(params, idempotency_key=peer_id+key), user_initiated=True)
            return {k: result[k] for k in ("id", "state")}
        if op not in READ and op not in {"session.create", "instance.create", "runs.submit", "messages.send", "inputs.reply", "runs.cancel", "image.upload", "image.read"}:
            raise RuntimeFault("PERMISSION_DENIED", "Operation unavailable")
        await self.store.call(access)
        from oea.web.mobile_workspace import Workspace
        view = Workspace(self.host, "peer_" + peer_id, None, lambda: self.service.online(peer_id), projects={})
        view.peer_id = peer_id
        try:
            if op == "image.upload":
                connection = self.service.connections[peer_id]
                view.image = getattr(connection, "image", None)
                data = await view.call(op, params)
                connection.image = view.image
            elif op == "image.read":
                args = params.copy()
                offset = args.pop("offset", 0)
                result = await view.call(op, args)
                raw = base64.b64decode(result["data"])
                require(type(offset) is int and 0 <= offset < len(raw), "INVALID_REQUEST", "Invalid offset")
                end = min(len(raw), offset + 192*1024)
                data = {"data": base64.b64encode(raw[offset:end]).decode(), "offset": offset,
                        "next_offset": end if end < len(raw) else None, "sha256": hashlib.sha256(raw).hexdigest()}
            elif op in {"session.create", "instance.create"}:
                require(key is None or params.get("key", key) == key, "INVALID_REQUEST", "Use one stable request key")
                data = await view.call(op, dict(params, key=key or params.get("key")))
                await self.service.publish()
            elif op in READ:
                data = await view.call(READ[op], params)
            else:
                require(isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key), "INVALID_REQUEST", "Missing request key")
                action = {"runs.submit": "run.send", "messages.send": "chat.send", "inputs.reply": "input.reply",
                          "runs.cancel": "run.cancel"}[op]
                data = await view.call(action, dict(params, key=key) if action != "run.cancel" else params)
            await self.store.call(access)
            return data
        finally:
            await view.close()
