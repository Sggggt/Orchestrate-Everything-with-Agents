"""The project computer owns capability selection, work turns and action receipts."""

import asyncio
import base64
import json
import re
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from oea.peer import files, provider_assets as assets
from oea.peer.remote_workspace import digest, execute, preview, read_only
from oea.peer.server import check_fields, fingerprint, record, receipt
from oea.peer.store import device
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows
from oea.workspace.service import SCHEMAS

DISCOVERY = {"describe", "catalog", "skill", "inspect"}


def scope_id(link):
    return "provider_" + digest(link["id"])


def run_id(link, turn):
    return "work_" + digest(link["id"], turn)


def work_request(params, link, env):
    """Bind command and file arguments identically for dispatch and lost-reply checks."""
    tool, args = params["tool"], params["arguments"]
    if tool in SCHEMAS:
        field = "cwd" if tool == "exec_command" else "path"
        if field == "cwd" or field in args:
            raw = Path(args.get(field) or ".")
            if not raw.is_absolute():
                args = dict(args, **{field: str(env.paths.project_dir / raw)})
    return dict(params, project_id=link["local_project_id"], run_id=run_id(link, params["turn_id"]),
                agent_id=link["id"], arguments=args)


def page(result, offset=0):
    data = encode(result)
    require(type(offset) is int and 0 <= offset <= len(data), "INVALID_REQUEST", "Invalid result offset")
    if not offset and len(data.encode()) <= 384 * 1024:
        return result
    part = data[offset:offset + 65536]
    return {"chunk": part, "offset": offset, "next_offset": offset + len(part) if offset + len(part) < len(data) else None}


class ProviderWork:
    def __init__(self, projections):
        self.projections = projections
        self.peers, self.host, self.store = projections.service, projections.host, projections.store
        self.waiters = {}
        self.active = {}
        self.services = {}
        self.opening = Counter()

    @contextmanager
    def discovery_scope(self, peer, token, action):
        """A read can reattach an existing native writer after a program Host restart."""
        if action not in {"history", "children", "child_history", "controls", "configure"}:
            yield
            return
        scope = peer, token
        self.opening[scope] += 1
        try:
            yield
        finally:
            self.opening[scope] -= 1
            if not self.opening[scope]:
                del self.opening[scope]

    @property
    def sessions(self):
        return self.peers.workspace.sessions

    def prepare(self, db, pid, sid, peer, options, key):
        require(device(db, peer)["kind"] == "desktop", "PERMISSION_DENIED", "Computer required")
        board = self.projections.local_group(db, pid, sid)
        binding = assets.bind(self.host, db, pid, options)
        link = {"id": "projection_" + digest(peer, pid, sid, key)}
        env = assets.environment(self.host, db, pid, binding, scope_id(link), run_id(link, "initial"))
        return link["id"], board, binding, env

    async def update(self, lookup, params, key):
        """Replace the project-owned grants without changing a writer, directory or native policy."""
        def change(db):
            link = lookup(db)
            peer, pid = link["remote_peer_id"], link["local_project_id"]
            request = dict(params, link_id=link["id"], project_id=pid)
            prior = receipt(db, peer, "link.workspace", key, request)
            if prior:
                return prior, []
            options = params.get("workspace")
            check_fields(options, set(assets.GROUPS + assets.FLAGS) | {"required"})
            require(set(assets.GROUPS) | {"required"} <= options.keys(), "INVALID_REQUEST",
                    "Supply the complete extension selection")
            current = json.loads(link["workspace_json"])
            original = current["selection"]
            require(all(k not in options or options[k] is original[k] for k in assets.FLAGS),
                    "PERMISSION_DENIED", "Project execution permissions are fixed for this conversation")
            view = assets.choices(self.host, db, pid, link)
            require(params.get("expected_revision") == view["workspace_revision"],
                    "REVISION_CONFLICT", "Review the latest workspace choices")
            updated = assets.bind(self.host, db, pid, original | options)
            require(updated["revision"] == current["revision"], "REVISION_CONFLICT", "Project permissions changed")
            cancelled = []
            if any(current[field] != updated[field] for field in ("selection", "assets")):
                cancelled = self.narrow(db, link, current, updated["assets"])
                current.update(updated, generation=current.get("generation", 0) + 1)
                link["workspace_json"] = encode(current)
                db.execute("UPDATE remote_provider_links SET workspace_json=? WHERE id=?", (link["workspace_json"], link["id"]))
                event(db, "provider.changed", project_id=pid, session_id=link["local_session_id"],
                      data={"provider": link["remote_provider"]})
            result = self.projections.summary(link)
            record(db, peer, "link.workspace", key, request, result)
            db.execute("UPDATE peer_receipts SET project_id=? WHERE peer_id=? AND op='link.workspace' AND key=?",
                       (pid, peer, key))
            return result, cancelled
        result, cancelled = await self.store.call(change, transaction=True)
        self.wake_cancelled(cancelled)
        self.host.notify()
        self.peers.notify()
        return result

    def narrow(self, db, link, current, after):
        """Once removed, a grant cannot be reacquired by the same in-flight turn."""
        cancelled = []
        turns = rows(db, "SELECT turn_id,policy_json FROM provider_work_turns WHERE link_id=? AND state='active'",
                     (link["id"],))
        if not turns:
            return cancelled
        before = assets.selected_assets(self.host, db, link["local_project_id"],
                                        dict(current["selection"], required=[]), current["assets"])
        for turn in turns:
            policy = json.loads(turn["policy_json"])
            ceiling = policy.get("assets", before)
            policy["assets"] = {kind: {k: v for k, v in grants.items() if before[kind].get(k) == v == after[kind].get(k)}
                                for kind, grants in ceiling.items()}
            db.execute("UPDATE provider_work_turns SET policy_json=? WHERE link_id=? AND turn_id=?",
                       (encode(policy), link["id"], turn["turn_id"]))
            cancelled.extend(item["id"] for item in rows(db, """UPDATE remote_workspace_approvals
                SET status='cancelled',resolved_at=? WHERE peer_id=? AND remote_run_id=? AND status='pending'
                AND tool_name='mcp' AND json_extract(payload_json,'$.server_id') NOT IN (SELECT key FROM json_each(?))
                RETURNING id""", (now_ms(), link["remote_peer_id"], run_id(link, turn["turn_id"]),
                                  encode(policy["assets"]["mcp_servers"]))))
        return cancelled

    def reserve(self, db, peer, key, params, identity, binding):
        """Enable read-only discovery while the native client creates its first thread."""
        prior = receipt(db, peer, "link.prepare", key, params)
        if prior is not None:
            if prior.get("ready"):
                return
            require(prior.get("id") == identity, "IDEMPOTENCY_CONFLICT", "Binding changed")
            db.execute("UPDATE peer_receipts SET status='preparing' WHERE peer_id=? AND op='link.prepare' AND key=?",
                       (peer, key))
            return
        snapshot = {"id": identity, "binding": binding, "session": params["session_id"], "provider": params["provider_id"]}
        db.execute("""INSERT INTO peer_receipts(peer_id,op,key,request_hash,status,result_json,created_at,project_id)
                   VALUES(?,'link.prepare',?,?,'preparing',?,?,?)""",
                   (peer, key, fingerprint(params), encode(snapshot), now_ms(), params["project_id"]))

    async def suspend(self, peer, key):
        await self.store.call(lambda db: db.execute("""UPDATE peer_receipts SET status='uncertain'
            WHERE peer_id=? AND op='link.prepare' AND key=? AND status='preparing'""", (peer, key)))

    def discovery(self, db, peer, params):
        device(db, peer)
        if params.get("opening"):
            row = one(db, """SELECT result_json,project_id FROM peer_receipts WHERE peer_id=?
                      AND op='link.prepare' AND key=? AND status='preparing'""", (peer, params["opening"]))
            require(row, "PERMISSION_DENIED", "No active preparation")
            saved = json.loads(row["result_json"])
            link = dict(id=saved["id"], local_project_id=row["project_id"], local_session_id=saved["session"],
                        remote_provider=saved["provider"])
            binding = saved["binding"]
            current = one(db, "SELECT workspace_json FROM remote_provider_links WHERE id=?", (link["id"],))
            if current:
                require(json.loads(current["workspace_json"]).get("generation") == binding.get("generation"),
                        "REVISION_CONFLICT", "Project grants changed during resume")
        else:
            link = one(db, """SELECT l.* FROM remote_provider_links l
                       WHERE l.remote_peer_id=? AND l.remote_dir_token=? AND l.state='active'
                       AND l.workspace_json IS NOT NULL AND (? OR EXISTS (
                           SELECT 1 FROM provider_work_turns t WHERE t.link_id=l.id AND t.state='active'))
                       AND NOT EXISTS (SELECT 1 FROM provider_work_turns t WHERE t.link_id=l.id
                           AND t.state='active' AND json_type(t.policy_json,'$.assets') IS NOT NULL)""",
                       (peer, params["dir_token"], int((peer, params["dir_token"]) in self.opening)))
            require(link, "PERMISSION_DENIED", "Binding unavailable")
            binding = json.loads(link["workspace_json"])
        require(self.projections.remote_tool(peer, link["remote_provider"])["available"],
                "PERMISSION_DENIED", "Program unavailable")
        pid = link["local_project_id"]
        self.projections.local_group(db, pid, link["local_session_id"])
        env = assets.environment(self.host, db, pid, binding, scope_id(link), run_id(link, "initial"))
        return link, binding, {}, env

    def begin(self, db, link, key, params):
        require(isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key), "INVALID_REQUEST", "Use a stable key")
        existing = one(db, "SELECT request_hash FROM provider_work_turns WHERE link_id=? AND turn_id=?", (link["id"], key))
        if existing:
            require(existing["request_hash"] == fingerprint(params), "IDEMPOTENCY_CONFLICT", "Turn changed")
            return None
        current = one(db, "SELECT * FROM remote_provider_links WHERE id=? AND state='active'", (link["id"],))
        require(current and current["workspace_json"] == link["workspace_json"], "REVISION_CONFLICT", "Workspace changed")
        binding = json.loads(current["workspace_json"])
        pid = current["local_project_id"]
        self.projections.local_group(db, pid, current["local_session_id"])
        device(db, current["remote_peer_id"])
        pinned = binding["assets"]
        self.check_assets(db, pid, binding)
        env = assets.environment(self.host, db, pid, binding, scope_id(link), run_id(link, key))
        env.available()
        images = params.get("image_ids") or []
        if images:
            require(isinstance(images, list) and len(images) <= 4 and len(set(images)) == len(images),
                    "INVALID_REQUEST", "Choose up to four images")
            self.host.artifacts.uploaded_images(db, pid, current["local_session_id"], images)
        db.execute("""INSERT INTO provider_work_turns VALUES(?,?,?,'active',?,?)""",
                   (link["id"], key, fingerprint(params), encode(dict(binding["policy"], images=images)), now_ms()))
        if binding.get("generation") or binding["assets"] != pinned:
            return dict(binding["policy"], catalog_revision=assets.catalog_revision(binding))
        return binding["policy"]

    async def not_started(self, link_id, key):
        """Release only a reservation the native writer explicitly declined before submission."""
        await self.store.call(lambda db: db.execute("""DELETE FROM provider_work_turns
            WHERE link_id=? AND turn_id=? AND state='active'""", (link_id, key)))

    def check_assets(self, db, pid, binding):
        binding["assets"] = assets.selected_assets(self.host, db, pid, binding["selection"], binding["assets"])

    def authorize_service(self, db, intent, service):
        """A controller connection can finish opening after a turn is stopped."""
        link = one(db, """SELECT l.*,t.policy_json FROM remote_provider_links l JOIN provider_work_turns t ON t.link_id=l.id
                     WHERE l.id=? AND l.local_project_id=? AND l.state='active' AND t.turn_id=? AND t.state='active'""",
                   (intent["consumer_id"].removeprefix("provider:"), intent["project_id"], service["workspace_turn"]))
        require(link, "PERMISSION_DENIED", "Workspace turn ended")
        device(db, link["remote_peer_id"])
        self.projections.local_group(db, intent["project_id"], link["local_session_id"])
        binding, _ = self.turn_binding(link)
        assets.authorized_settings(self.host, db, intent["project_id"], binding)
        self.check_assets(db, intent["project_id"], binding)
        require(binding["assets"]["mcp_servers"].get(service["server_id"]) == service["revision"],
                "PERMISSION_DENIED", "Project service changed")

    async def revalidate_approvals(self, server_id=None):
        """Withdraw stale MCP prompts on service or plugin changes, even before the first wait."""
        if not self.peers.connections:
            return
        def cancel(db):
            pending = rows(db, """SELECT id,peer_id,project_id,payload_json FROM remote_workspace_approvals
                WHERE status='pending' AND tool_name='mcp'
                AND (? IS NULL OR json_extract(payload_json,'$.server_id')=?)""", (server_id, server_id))
            cancelled = []
            for row in pending:
                payload = json.loads(row["payload_json"])
                try:
                    _, binding, _, _ = self.validate(db, row["peer_id"], payload)
                    self.check_assets(db, row["project_id"], binding)
                    if payload.get("server_id") in binding["assets"]["mcp_servers"]:
                        continue
                except RuntimeFault:
                    # The original binding or a required component is no longer valid.
                    pass
                db.execute("""UPDATE remote_workspace_approvals SET status='cancelled',resolved_at=?
                              WHERE id=? AND status='pending'""", (now_ms(), row["id"]))
                cancelled.append(row["id"])
            return cancelled
        self.wake_cancelled(await self.store.call(cancel, transaction=True))

    def wake_cancelled(self, cancelled):
        for identity in cancelled:
            if identity in self.waiters:
                self.waiters[identity][1].set()
        if cancelled:
            self.peers.inbox.notify()

    @staticmethod
    def turn_binding(link):
        binding, policy = json.loads(link["workspace_json"]), json.loads(link["policy_json"])
        if "assets" in policy:
            binding["assets"] = policy["assets"]
            # Newly required components only gate the next submission.
            binding["selection"]["required"] = []
        return binding, policy

    def validate(self, db, peer, request):
        device(db, peer)
        link = one(db, """SELECT l.*,t.policy_json FROM remote_provider_links l JOIN provider_work_turns t
                       ON t.link_id=l.id AND t.turn_id=? AND t.state='active'
                       WHERE l.remote_peer_id=? AND l.remote_dir_token=? AND l.state='active'""",
                   (request["turn_id"], peer, request["dir_token"]))
        require(link and link["workspace_json"], "PERMISSION_DENIED", "Turn unavailable")
        pid = link["local_project_id"]
        self.projections.local_group(db, pid, link["local_session_id"])
        binding, policy = self.turn_binding(link)
        env = assets.environment(self.host, db, pid, binding, scope_id(link), run_id(link, request["turn_id"]))
        return link, binding, policy, env

    async def finish(self, peer, token, turn=None, *, state="stopped"):
        def stop(db):
            active = rows(db, """SELECT l.id,l.local_project_id,t.turn_id FROM remote_provider_links l JOIN provider_work_turns t
                          ON t.link_id=l.id WHERE l.remote_peer_id=? AND l.remote_dir_token=?
                          AND t.state='active' AND (? IS NULL OR t.turn_id=?)""", (peer, token, turn, turn))
            for item in active:
                # Revoke dispatch first. An interrupted close must not leave a false stop receipt.
                db.execute("UPDATE provider_work_turns SET state='uncertain' WHERE link_id=? AND turn_id=?",
                           (item["id"], item["turn_id"]))
                db.execute("""UPDATE remote_workspace_approvals SET status='cancelled',resolved_at=?
                              WHERE peer_id=? AND remote_run_id=? AND status='pending'""",
                           (now_ms(), peer, run_id(item, item["turn_id"])))
                item["calls"] = []
                for key in tuple(self.services.get(run_id(item, item["turn_id"]), ())):
                    call = one(db, """UPDATE tool_intents SET cancel_requested_at=COALESCE(cancel_requested_at,?)
                              WHERE project_id=? AND consumer_id=? AND idempotency_key=?
                              AND NOT EXISTS (SELECT 1 FROM actions WHERE intent_id=tool_intents.id
                                              AND state IN ('completed','failed')) RETURNING id""",
                               (now_ms(), item["local_project_id"], "provider:" + item["id"], key))
                    if call:
                        item["calls"].append(call["id"])
                        event(db, "mcp.call.cancel_requested", intent_id=call["id"])
            return active
        for item in await self.store.call(stop, transaction=True):
            run = run_id(item, item["turn_id"])
            commands = [self.sessions.live[key]["record"] for key in self.sessions.by_run.get(run, ())]
            for call_id in item["calls"]:
                await self.host.tools.cancel(call_id, wait=False)
            await self.sessions.stop_run(run, "run_finished" if state == "finished" else "permission_changed")
            for identity, (bound, waiting) in tuple(self.waiters.items()):
                if bound == run:
                    waiting.set()
            if state != "uncertain" and not item["calls"] and run not in self.active and all(c["process_stopped"] for c in commands):
                await self.store.call(lambda db: db.execute("""UPDATE provider_work_turns SET state=?
                    WHERE link_id=? AND turn_id=? AND state='uncertain'""", (state, item["id"], item["turn_id"])))

    async def interrupt(self, peer):
        await self.store.call(lambda db: db.execute("""UPDATE peer_receipts SET status='uncertain'
            WHERE peer_id=? AND op='link.prepare' AND status='preparing'""", (peer,)))
        await self.revalidate(peer, interrupt=True)

    async def revalidate(self, peer=None, *, interrupt=False, project_id=None):
        def changed(db):
            items = rows(db, """SELECT l.remote_peer_id AS peer,l.remote_dir_token AS dir_token,t.turn_id,l.state
                        FROM provider_work_turns t JOIN remote_provider_links l ON l.id=t.link_id WHERE t.state='active'
                        AND (? IS NULL OR l.remote_peer_id=?) AND (? IS NULL OR l.local_project_id=?)""",
                        (peer, peer, project_id, project_id))
            for item in items:
                if not interrupt and item["state"] == "active":
                    try:
                        self.validate(db, item["peer"], item)
                        continue
                    except RuntimeFault:
                        pass
                yield item
        for item in await self.store.call(lambda db: list(changed(db))):
            await self.finish(item["peer"], item["dir_token"], item["turn_id"], state="uncertain")

    async def resolve(self, phone, request_id, approve):
        def decide(db):
            self.projections.owner_access(db, phone)
            row = one(db, "SELECT * FROM remote_workspace_approvals WHERE id=?", (request_id,))
            require(row, "NOT_FOUND", "Request unavailable")
            if row["status"] != "pending":
                return row["status"]
            payload = json.loads(row["payload_json"])
            require("turn_id" in payload, "PERMISSION_DENIED", "Legacy request unavailable")
            _, binding, _, _ = self.validate(db, row["peer_id"], payload)
            if row["tool_name"] == "mcp" and approve:
                self.check_assets(db, row["project_id"], binding)
                require(payload.get("server_id") in binding["assets"]["mcp_servers"],
                        "PERMISSION_DENIED", "Project service changed")
            status = "approved" if approve else "rejected"
            db.execute("UPDATE remote_workspace_approvals SET status=?,resolved_at=? WHERE id=?",
                       (status, now_ms(), request_id))
            return status
        status = await self.store.call(decide, transaction=True)
        if request_id in self.waiters:
            self.waiters[request_id][1].set()
        self.peers.inbox.notify()
        return {"request_id": request_id, "status": status}

    async def invoke(self, peer, params):
        tool, args, identity = params["tool"], params["arguments"], params["action_id"]
        require(isinstance(tool, str) and isinstance(args, dict) and isinstance(identity, str)
                and 0 < len(identity) <= 256, "INVALID_REQUEST", "Invalid work action")
        system = tool in SCHEMAS
        if system:
            self.host.tools.prepare(tool, args)
        key = digest(params["dir_token"], params["turn_id"], identity)
        op = "workspace.invoke"

        def claim(db):
            link, binding, policy, env = self.validate(db, peer, params)
            pid = link["local_project_id"]
            request = work_request(params, link, env)
            args, run = request["arguments"], request["run_id"]
            prior = receipt(db, peer, op, key, request)
            if prior is not None:
                return prior
            grant = binding["selection"]
            if tool in ("exec_command", "write_stdin"):
                require(grant["commands"], "PERMISSION_DENIED", "Commands unavailable")
            mcp = None
            if not system:
                self.check_assets(db, pid, binding)
                server, name = assets.mcp_tool(db, binding, tool)
                mcp = (server, name, binding["assets"]["mcp_servers"][server])
            changes = not system or not read_only(tool, args)
            if changes and tool not in {"exec_command", "write_stdin"}:
                require(policy["write"] and grant["write"], "PERMISSION_DENIED", "Read-only session")
            if tool in {"exec_command", "write_stdin"} and not policy["write"] and grant["write"]:
                narrowed = dict(binding, selection=dict(grant, write=False))
                env = assets.environment(self.host, db, pid, narrowed, scope_id(link), run)
            stage = tool == "edit_file" and args["operation"] in {"write", "discard"}
            if changes and policy["confirm"] and not stage:
                display = args
                if tool == "edit_file" and (args.get("draft_id") or args.get("event_id")):
                    saved = one(db, """SELECT result_json FROM peer_receipts
                                WHERE peer_id=? AND op=? AND key=? AND status='draft'""",
                                (peer, run, args.get("draft_id") or args.get("event_id")))
                    require(saved, "NOT_FOUND", "Draft unavailable")
                    draft = json.loads(saved["result_json"])
                    display = dict(args, path=draft["path"], content=draft["text"])
                approval_digest = fingerprint(dict(request, arguments=display))
                row = one(db, """SELECT * FROM remote_workspace_approvals WHERE peer_id=? AND remote_run_id=?
                              AND remote_action_id=?""", (peer, run, key))
                if row:
                    require(json.loads(row["payload_json"])["digest"] == approval_digest,
                            "IDEMPOTENCY_CONFLICT", "Action changed")
                    if row["status"] == "pending":
                        return row["id"]
                    require(row["status"] == "approved", "PERMISSION_DENIED", "Approval unavailable")
                else:
                    details, summary = preview(tool, display) if system else (
                        {"kind": "tool", "target": mcp[1], "detail": encode(args)}, mcp[1])
                    if tool == "write_stdin":
                        # Show the original, redacted command instead of a process handle.
                        launch = one(db, """SELECT json_extract(payload_json,'$.preview.target') AS command
                            FROM remote_workspace_approvals WHERE peer_id=? AND remote_run_id=?
                            AND remote_action_id=? AND tool_name='exec_command' AND status='approved'""",
                            (peer, run, args["command_session_id"].removeprefix("call_")))
                        if launch:
                            details["detail"] = launch["command"]
                    details["agent_name"] = link["display_name"]
                    approval = new_id("workspace")
                    payload = {"turn_id": params["turn_id"], "dir_token": params["dir_token"],
                               "digest": approval_digest, "preview": self.host.redact(details)}
                    if mcp:
                        payload["server_id"] = mcp[0]
                    db.execute("""INSERT INTO remote_workspace_approvals(id,peer_id,project_id,remote_run_id,
                               remote_action_id,tool_name,summary,payload_json,status,created_at)
                               VALUES(?,?,?,?,?,?,?,?,'pending',?)""",
                               (approval, peer, pid, run, key, tool if system else "mcp", self.host.redact(summary),
                                encode(payload), now_ms()))
                    return approval
            record(db, peer, op, key, request, None)
            return request, env, mcp

        result = await self.store.call(claim, transaction=True)
        if isinstance(result, str):
            self.peers.inbox.notify()
            return {"awaiting_approval": result}
        if isinstance(result, dict):
            return page(result)
        request, env, mcp = result
        run = request["run_id"]
        self.active[run] = self.active.get(run, 0) + 1
        try:
            if system:
                env.paths.materialize()
                value = await execute(self, peer, request, env, request["run_id"], "call_" + key)
            else:
                server, name, revision = mcp
                self.services.setdefault(run, set()).add(key)
                outcome = await self.host.mcp.call_workspace(server, name, args, key, request=request, revision=revision)
                value = {k: outcome[k] for k in ("state", "result", "error")}
        except RuntimeFault as error:
            value = {"isError": True, "error": {"code": error.code, "safe_message": error.safe_message}}
        finally:
            if mcp:
                self.services[run].discard(key)
                if not self.services[run]:
                    del self.services[run]
            self.active[run] -= 1
            if not self.active[run]:
                del self.active[run]
        value = self.host.redact(value)
        def commit(db):
            db.execute("UPDATE peer_receipts SET status='done',result_json=? WHERE peer_id=? AND op=? AND key=?",
                       (encode(value), peer, op, key))
            if db.changes():
                event(db, "peer.tool_completed", project_id=request["project_id"], data={"peer_id": peer, "tool": tool})
        await self.store.call(commit, transaction=True)
        try:
            await self.store.call(lambda db: self.validate(db, peer, params))
        except RuntimeFault:
            if tool == "exec_command":
                await self.sessions.stop_run(run, "permission_changed")
            raise
        return page(value)

    async def dispatch(self, peer, action, params):
        common = {"dir_token", "turn_id"}
        if action in DISCOVERY:
            common.add("opening")
        if action in {"finish", "interrupt"}:
            check_fields(params, common)
            require(isinstance(params.get("turn_id"), str) and params["turn_id"],
                    "INVALID_REQUEST", "Identify the original turn")
            await self.finish(peer, params["dir_token"], params["turn_id"],
                              state="finished" if action == "finish" else "uncertain")
            return {}
        if action == "invoke":
            check_fields(params, common | {"tool", "arguments", "action_id"})
            return await self.invoke(peer, params)
        if action == "receipt":
            check_fields(params, common | {"tool", "arguments", "action_id"})
            key = digest(params["dir_token"], params["turn_id"], params["action_id"])
            def recover(db):
                link, _, _, env = self.validate(db, peer, params)
                return receipt(db, peer, "workspace.invoke", key, work_request(params, link, env))
            saved = await self.store.call(recover)
            require(saved is not None, "UNCERTAIN", "No confirmed work result")
            return page(saved)
        if action == "result":
            check_fields(params, common | {"action_id", "offset"})
            return await self.result(peer, params)
        declarations = action == "catalog" and params.get("declarations") is True
        if declarations:
            check_fields(params, common | {"declarations", "snapshot"})

        def load(db):
            if action in DISCOVERY and params.get("turn_id") is None:
                link, binding, policy, env = self.discovery(db, peer, params)
            else:
                link, binding, policy, env = self.validate(db, peer, params)
            pid = link["local_project_id"]
            if action in {"catalog", "skill"}:
                self.check_assets(db, pid, binding)
            if declarations:
                tools = assets.extension_tools(db, binding)
                if params.get("snapshot") is True:
                    selected = binding["selection"]
                    return {"tools": tools, "catalog_revision": assets.catalog_revision(binding),
                            "required_skills": sorted(set(selected["skills"]) & set(selected["required"]))}
                return tools
            return link, binding, policy, env
        resolved = await self.store.call(load)
        if declarations:
            return resolved
        link, binding, policy, env = resolved
        pid, run = link["local_project_id"], run_id(link, params["turn_id"])
        args = {k: v for k, v in params.items() if k not in common}
        if action == "describe":
            check_fields(args, set())
            return dict(assets.description(env, binding), catalog_revision=assets.catalog_revision(binding))
        if action == "inspect":
            check_fields(args, {"path", "operation", "offset"})
            require(type(args.get("offset", 0)) is int and 0 <= args.get("offset", 0) < 2**63,
                    "INVALID_REQUEST", "Invalid file offset")
            env.paths.resolve(args["path"])
            env.paths.materialize()
            return await env.observe_files(dict(args, kind=args["operation"], operation="workspace_read"))
        if action == "catalog":
            check_fields(args, {"offset", "name"})
            return await self.store.call(lambda db: assets.catalog_page(self.host, db, pid, binding, **args))
        if action == "skill":
            check_fields(args, {"skill_id", "path", "offset", "limit"})
            revision = binding["assets"]["skills"].get(args["skill_id"])
            require(revision, "PERMISSION_DENIED", "Skill unavailable")
            result = await self.host.skills.read(project_id=pid, revision=revision, **args)
            _, latest, _, _ = await self.store.call(load)
            require(latest["assets"]["skills"].get(args["skill_id"]) == revision,
                    "PERMISSION_DENIED", "Skill unavailable")
            return {k: result[k] for k in ("text", "next_offset")}
        if action == "pull":
            check_fields(args, {"offset", "artifact_id"})
            return await files.pull(self, peer, dict(params, project_id=pid, run_id=run, agent_id=link["id"]))
        if action == "image":
            check_fields(args, {"offset", "artifact_id"})
            require(args["artifact_id"] in policy["images"], "PERMISSION_DENIED", "Image unavailable")
            image = (await self.store.call(lambda db: self.host.artifacts.uploaded_images(
                db, pid, link["local_session_id"], [args["artifact_id"]])))[0]
            offset = args.get("offset", 0)
            require(type(offset) is int and 0 <= offset < image["bytes"], "INVALID_REQUEST", "Invalid offset")
            def chunk():
                with open(image["path"], "rb") as stream:
                    stream.seek(offset)
                    return stream.read(192 * 1024)
            data = await asyncio.to_thread(chunk)
            require(data, "ARTIFACT_CHANGED", "Image unavailable")
            return {"data": base64.b64encode(data).decode(), "sha256": image["sha256"], "mime_type": image["media_type"],
                    "next_offset": offset + len(data) if offset + len(data) < image["bytes"] else None}
        if action == "wait":
            check_fields(args, {"approval_id"})
            aid = args["approval_id"]
            def status(db):
                row = one(db, """SELECT status FROM remote_workspace_approvals WHERE peer_id=? AND remote_run_id=?
                              AND id=?""", (peer, run, aid))
                require(row, "NOT_FOUND", "Approval unavailable")
                return row["status"]
            _, waiting = self.waiters.setdefault(aid, (run, asyncio.Event()))
            try:
                if await self.store.call(status) == "pending":
                    try:
                        await asyncio.wait_for(waiting.wait(), 35)
                    except TimeoutError:
                        return {"status": "pending"}
                return {"status": await self.store.call(status)}
            finally:
                self.waiters.pop(aid, None)
        raise RuntimeFault("PERMISSION_DENIED", "Unknown workspace action")

    async def result(self, peer, params):
        """A closed turn can still supply a saved result, never dispatch the action again."""
        key = digest(params["dir_token"], params["turn_id"], params["action_id"])
        offset = params.get("offset", 0)
        require(type(offset) is int and 0 <= offset < 2**63 - 1, "INVALID_REQUEST", "Invalid offset")
        def lookup(db):
            device(db, peer)
            link = one(db, """SELECT l.local_project_id AS pid,l.local_session_id AS sid FROM remote_provider_links l
                       JOIN provider_work_turns t ON t.link_id=l.id WHERE l.remote_dir_token=? AND l.remote_peer_id=?
                       AND l.state='active' AND t.turn_id=?""", (params["dir_token"], peer, params["turn_id"]))
            require(link, "NOT_FOUND", "Conversation unavailable")
            self.projections.local_group(db, link["pid"], link["sid"], write=False)
            return one(db, """SELECT substr(result_json,?,65536) AS part,length(result_json) AS size
                       FROM peer_receipts WHERE peer_id=? AND op='workspace.invoke' AND key=? AND project_id=?""",
                       (offset + 1, peer, key, link["pid"]))
        saved = await self.store.call(lookup)
        require(saved and saved["size"], "UNCERTAIN", "No confirmed result")
        require(offset < saved["size"], "INVALID_REQUEST", "Invalid result offset")
        end = offset + len(saved["part"])
        if not offset and end == saved["size"]:
            return json.loads(saved["part"])
        return {"chunk": saved["part"], "offset": offset, "next_offset": end if end < saved["size"] else None}
