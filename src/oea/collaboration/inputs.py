"""Durable reply requests; LangGraph retains ownership of every continuation."""

import hashlib
import json
from contextvars import ContextVar

from oea.catalog.service import need
from oea.contracts.domain import MessageSpec
from oea.contracts.errors import RuntimeFault, require
from oea.interfaces.registry import operation_context
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows


continuing_input = ContextVar("oea_continuing_input", default=None)


class Inputs:
    def __init__(self, host):
        self.host = host

    @staticmethod
    def registration(db, source, session_id=None):
        if source.get("kind") == "external" and source.get("registration_no"):
            return source["registration_no"]
        if source.get("kind") or source.get("user_initiated") or not source.get("consumer_id"):
            return None
        consumer = source["consumer_id"]
        login = one(db, """SELECT registration_no FROM chat_logins WHERE consumer_id=? AND connection_id=?
            AND (bound_session IS NULL OR bound_session=?)""",
            (consumer, source.get("connection_id") or "sdk:" + consumer, session_id))
        return login["registration_no"] if login else None

    @staticmethod
    def eligible(db, instance=None, workflow=None):
        if workflow:
            return bool(need(db, "workflow_runs", workflow)["human_participated"])
        if instance["workflow_run_id"]:
            return bool(need(db, "workflow_runs", instance["workflow_run_id"])["human_participated"])
        return bool(need(db, "instances", instance["id"])["human_participated"])

    @staticmethod
    def controller(db, run, source=None):
        if source is None:
            source = json.loads(need(db, "messages", run["source_message_id"])["source_json"]) if run.get("source_message_id") else json.loads(run.get("input_source_json") or "{}")
        if source.get("kind") == "external" and source.get("consumer_id"):
            return source["consumer_id"]
        if run.get("root_workflow_run_id"):
            owner = need(db, "workflow_runs", run["root_workflow_run_id"])
            return json.loads(owner["controller_json"]).get("consumer_id")
        owner = run.get("root_run_id") or run["id"]
        root = need(db, "runs", owner)
        accepted_source = json.loads(root.get("input_source_json") or "{}")
        if accepted_source.get("kind") == "external" and accepted_source.get("consumer_id"):
            return accepted_source["consumer_id"]
        if accepted_source.get("kind") == "user":
            return None
        fact = one(db, "SELECT data_json FROM events WHERE run_id=? AND kind='run.accepted' ORDER BY position LIMIT 1", (owner,))
        origin = json.loads(fact["data_json"]).get("operation", {}) if fact else {}
        return origin.get("consumer_id") if not origin.get("user_initiated") else None

    @staticmethod
    def reply_route(db, source):
        route = dict(source)
        if source.get("kind") == "instance":
            contact = one(db, "SELECT i.name,i.parent_instance_id,b.id AS reply_board_id FROM instances i LEFT JOIN boards b ON b.owner_instance_id=i.id AND b.scope='inbox' WHERE i.id=? AND i.removed_at IS NULL", (source["instance_id"],))
            if contact:
                route["reply_board_id"] = contact["reply_board_id"]
                prefix = (contact["parent_instance_id"] or "") + ":"
                route["name"] = contact["name"][len(prefix):] if contact["parent_instance_id"] and contact["name"].startswith(prefix) else contact["name"]
        return route

    def contacts(self, db, run):
        """Accepted requester identity and reply route, without injecting business text."""
        message = need(db, "messages", run["source_message_id"]) if run.get("source_message_id") else None
        origin = json.loads(message["source_json"]) if message else json.loads(run.get("input_source_json") or "{}")
        parent = need(db, "runs", run["parent_run_id"]) if run.get("parent_run_id") else None
        requester = self.reply_route(db, origin) if origin else None
        if not requester and parent:
            owner = need(db, "instances", parent["instance_id"])
            requester = self.reply_route(db, {"kind": "instance", "instance_id": owner["id"], "agent_id": owner["agent_id"], "name": owner["name"]})
        if requester and requester.get("kind") == "external" and not requester.get("consumer_id"):
            requester = None
        if requester and requester.get("kind") == "external" and requester.get("consumer_id") and message:
            target = one(db, "SELECT m.id,b.id AS reply_board_id FROM external_members m JOIN boards b ON b.session_id=m.session_id AND b.scope='session' WHERE b.id=? AND m.registration_no=? AND m.is_alias=0 AND m.left_at IS NULL", (message["board_id"], requester.get("registration_no")))
            if target:
                requester.update(member_id=target["id"], reply_board_id=target["reply_board_id"])
        if requester and message:
            requester.update(message_id=message["id"], request_board_id=message["board_id"])
        return {"controller_consumer_id": self.controller(db, run, origin), "requester": requester,
                "task_parent_instance_id": parent["instance_id"] if parent else None}

    def _open(self, db, *, owner_key, project_id, session_id, mode, prompt, run_id=None,
              instance_id=None, workflow_run_id=None, node_id=None, step_id=None,
              recipient_instance_id=None, recipient_consumer_id=None, recipient_registration_no=None, handoff=()):
        require(mode in {"human", "agent"}, "INVALID_REQUEST", "Choose human or agent reply mode explicitly")
        require(isinstance(prompt, str) and 0 < len(prompt) <= 1024, "INVALID_REQUEST", "Supply a concise input request")
        instance = need(db, "instances", instance_id) if instance_id else None
        if mode == "human":
            require(not recipient_instance_id and not recipient_consumer_id and recipient_registration_no is None, "INVALID_REQUEST", "Human requests have no Agent recipient")
            require(self.eligible(db, instance, workflow_run_id), "HUMAN_NOT_PARTICIPATING",
                    "No real client user has directly participated in this conversation; request an Agent reply instead")
        else:
            require(recipient_consumer_id is None or isinstance(recipient_consumer_id, str) and 0 < len(recipient_consumer_id) <= 128, "INVALID_REQUEST", "Use the external Agent's bounded consumer ID")
            require(sum((bool(recipient_instance_id), bool(recipient_consumer_id), recipient_registration_no is not None)) == 1, "INVALID_REQUEST", "Choose one instance, external account, or conversation")
            require(recipient_registration_no is None or recipient_registration_no > 0 and one(db, "SELECT 1 FROM external_accounts WHERE registration_no=? AND deleted_at IS NULL", (recipient_registration_no,)), "INVALID_REQUEST", "Use a registered external account number")
            if recipient_instance_id:
                require(instance is not None, "PERMISSION_DENIED", "A standalone workflow wait addresses an external Agent")
                target = need(db, "instances", recipient_instance_id)
                require(target["id"] != instance_id, "INVALID_REQUEST", "Do not request a reply from yourself")
                if instance["purpose"] == "workflow":
                    from oea.orchestration.ownership import same_node
                    require(same_node(instance, target) and (target["parent_instance_id"] is not None or instance["parent_instance_id"] is not None),
                            "PERMISSION_DENIED", "Workflow requests remain within this node's auxiliary family")
        fingerprint = hashlib.sha256(encode({"mode": mode, "prompt": prompt,
            "recipient_instance_id": recipient_instance_id, "recipient_consumer_id": recipient_consumer_id, **({"recipient_registration_no": recipient_registration_no} if recipient_registration_no is not None else {}),
            "handoff": handoff}).encode()).hexdigest()
        previous = one(db, "SELECT * FROM input_requests WHERE owner_key=?", (owner_key,))
        if previous:
            require(previous["input_hash"] == fingerprint, "IDEMPOTENCY_CONFLICT", "Input request changed at its saved boundary")
            return previous
        if mode == "agent" and recipient_consumer_id and need(db, "sessions", session_id)["source"] != "application":
            alias = one(db, "SELECT registration_no FROM external_account_aliases WHERE consumer_id=?", (recipient_consumer_id,))
            if alias:
                recipient_registration_no = alias["registration_no"]
            if run_id:
                run = need(db, "runs", run_id)
                owner = need(db, "runs", run["root_run_id"]) if run["root_run_id"] else run
                origin = json.loads(need(db, "messages", owner["source_message_id"])["source_json"]) if owner.get("source_message_id") else json.loads(owner.get("input_source_json") or "{}")
                if origin.get("consumer_id") == recipient_consumer_id and origin.get("registration_no"):
                    recipient_registration_no = origin["registration_no"]
        identity = new_id("input")
        db.execute("INSERT INTO input_requests(id,project_id,session_id,instance_id,run_id,workflow_run_id,node_id,step_id,owner_key,mode,prompt,recipient_instance_id,recipient_consumer_id,handoff_json,input_hash,created_at,updated_at,recipient_registration_no) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (identity, project_id, session_id, instance_id, run_id, workflow_run_id, node_id, step_id, owner_key,
             mode, self.host.redact(prompt), recipient_instance_id, recipient_consumer_id, encode(handoff), fingerprint, now_ms(), now_ms(), recipient_registration_no))
        if recipient_instance_id:
            board = one(db, "SELECT id FROM boards WHERE owner_instance_id=? AND scope='inbox'", (recipient_instance_id,))
            message, _ = self.host.messages._send(db, MessageSpec(board_id=board["id"], content=prompt,
                mentions=(recipient_instance_id,), idempotency_key="input:" + identity), source_run_id=run_id)
            require(not json.loads(message["issues_json"]), "NOT_DELIVERED", "The requested Agent could not receive this question")
            if instance["purpose"] == "workflow":
                busy = one(db, "SELECT 1 FROM runs WHERE instance_id=? AND (state IN ('accepted','running','waiting') OR stopped_at IS NULL) LIMIT 1", (recipient_instance_id,))
                if not busy:
                    require(target["parent_instance_id"] is not None, "RECIPIENT_NOT_RUNNING", "The owning node has ended; contact its external Agent")
                    context = self.host.active[run_id]
                    context.check_tool_policy("assign_work")
                    self.host.coordination.check(db, run_id, "assign_work", {"instance_id": recipient_instance_id})
                    from oea.contracts.domain import RunSpec
                    child, _ = self.host.runs._submit(db, RunSpec(instance_id=recipient_instance_id, input="", parent_run_id=run_id,
                        idempotency_key="input:" + identity), source_message_id=message["id"], source_instance_id=instance_id)
                    db.execute("UPDATE deliveries SET run_id=? WHERE message_id=? AND instance_id=?", (child["id"], message["id"], recipient_instance_id))
            db.execute("UPDATE input_requests SET request_message_id=? WHERE id=?", (message["id"], identity))
        event(db, "input.requested", project_id=project_id, session_id=session_id, instance_id=instance_id,
              run_id=run_id, data={"request_id": identity, "workflow_run_id": workflow_run_id, "mode": mode})
        return need(db, "input_requests", identity)

    async def wait(self, context, args, *, action_id):
        try:
            if context.scope.source == "application":
                require(not args.get("recipient_registration_no") and not args.get("recipient_instance_id") and args.get("recipient_consumer_id") in {None, context.scope.app_id}, "PERMISSION_DENIED", "Application input returns only to its owning application")
            if args.get("recipient_instance_id"):
                await self.host.authorize(context.run["id"], "send_message")
        except RuntimeFault as error:
            return {"isError": True, "error": error.as_dict()}
        def open_request(db):
            instance = need(db, "instances", context.instance["id"])
            recipient = args.get("recipient_consumer_id")
            if args["mode"] == "agent" and not args.get("recipient_instance_id") and not recipient and not args.get("recipient_registration_no"):
                recipient = context.scope.app_id if context.scope.source == "application" else self.controller(db, context.run)
            request = self._open(db, owner_key=action_id, project_id=instance["project_id"], session_id=instance["session_id"],
                run_id=context.run["id"], instance_id=instance["id"], workflow_run_id=instance["workflow_run_id"],
                node_id=instance["workflow_node_id"], mode=args["mode"], prompt=args["prompt"],
                recipient_instance_id=args.get("recipient_instance_id"), recipient_consumer_id=recipient, recipient_registration_no=args.get("recipient_registration_no"))
            result = {"wait": {"kind": "input", "mode": request["mode"], "prompt": request["prompt"], "request_id": request["id"]}}
            if request["request_message_id"]:
                result.update(request_message_id=request["request_message_id"], deliveries=self.host.messages.receipt(db, need(db, "messages", request["request_message_id"]))["deliveries"])
            return self.host.tools.commit_owned(db, action_id, context.run["id"], result)
        try:
            result = await self.host.store.call(open_request, transaction=True)
        except RuntimeFault as error:
            # The request, message, child acceptance and owned receipt rolled back together.
            return {"isError": True, "error": error.as_dict()}
        await self.dispatch(result["wait"]["request_id"])
        self.host.notify()
        return result

    async def dispatch(self, request_id):
        request = await self.host.store.call(lambda db: need(db, "input_requests", request_id))
        if request["request_message_id"]:
            receipt = await self.host.store.call(lambda db: self.host.messages.receipt(db, need(db, "messages", request["request_message_id"])))
            for delivery in receipt["deliveries"]:
                if delivery["run_id"]:
                    self.host.launch(delivery["run_id"])
            await self.ready(message_id=request["request_message_id"])

    async def arm(self, run_id, wait):
        """Custom graphs and programs use the same enforced input boundary."""
        if wait.get("kind") != "input":
            return wait
        if wait.get("recipient_instance_id"):
            await self.host.authorize(run_id, "send_message")
        def prepare(db):
            run = need(db, "runs", run_id)
            instance = need(db, "instances", run["instance_id"])
            if wait.get("request_id"):
                request = need(db, "input_requests", wait["request_id"])
                require(request["run_id"] == run_id, "PERMISSION_DENIED", "Input request belongs to another Run")
                return wait
            mode = wait.get("mode", "human")
            scope = self.host.applications.scope(db, instance["session_id"])
            external = scope.app_id if scope.source == "application" else self.controller(db, run)
            require(scope.source != "application" or not wait.get("recipient_registration_no") and not wait.get("recipient_instance_id") and wait.get("recipient_consumer_id") in {None, external}, "PERMISSION_DENIED", "Application input returns to its own application")
            request = self._open(db, owner_key="interrupt:" + run_id + ":" + wait["interrupt_id"],
                project_id=instance["project_id"], session_id=instance["session_id"], run_id=run_id,
                instance_id=instance["id"], workflow_run_id=instance["workflow_run_id"], node_id=instance["workflow_node_id"],
                mode=mode, prompt=wait.get("prompt") or "Provide input to continue",
                recipient_instance_id=wait.get("recipient_instance_id"),
                recipient_consumer_id=wait.get("recipient_consumer_id") or (external if mode == "agent" and not wait.get("recipient_instance_id") and not wait.get("recipient_registration_no") else None), recipient_registration_no=wait.get("recipient_registration_no"))
            return {**wait, "mode": mode, "request_id": request["id"]}
        result = await self.host.store.call(prepare, transaction=True)
        if not wait.get("request_id"):
            await self.dispatch(result["request_id"])
        return result

    @staticmethod
    def _owner(db, request):
        session = need(db, "sessions", request["session_id"])
        require(session["source"] != "application", "PERMISSION_DENIED", "Application inputs belong to their OAP identity")

    @staticmethod
    def _view(db, request):
        instance = need(db, "instances", request["instance_id"]) if request["instance_id"] else None
        workflow = one(db, "SELECT w.id,w.name,r.graph_json FROM workflow_runs r JOIN workflows w ON w.id=r.workflow_id WHERE r.id=?", (request["workflow_run_id"],)) if request["workflow_run_id"] else None
        node = next((n for n in json.loads(workflow["graph_json"])["nodes"] if n["id"] == request["node_id"]), {}) if workflow else {}
        return {key: request[key] for key in ("id", "project_id", "session_id", "instance_id", "run_id", "workflow_run_id", "node_id", "mode", "prompt", "state", "recipient_instance_id", "recipient_consumer_id", "recipient_registration_no", "request_message_id", "created_at", "updated_at")} | {
            "agent_id": instance["agent_id"] if instance else None, "instance_name": instance["name"] if instance else None,
            "workflow_id": workflow["id"] if workflow else None, "workflow_name": workflow["name"] if workflow else None,
            "node_title": node.get("title") or request["node_id"], "handoff": json.loads(request["handoff_json"])}

    async def list(self, project_id: str, *, cursor: int = 0, limit: int = 25, mode: str | None = None):
        """Page pending reply requests; OAP business never enters platform supervision."""
        require(0 <= cursor < 2**63 and 1 <= limit <= 100 and mode in {None, "human", "agent"}, "INVALID_REQUEST", "Use a bounded input request page")
        from oea.catalog.reading import reader
        consumer = reader(required=False)
        def read(db):
            need(db, "projects", project_id)
            values = rows(db, "SELECT q.rowid AS position,q.*,p.read_at FROM input_requests q JOIN sessions s ON s.id=q.session_id LEFT JOIN runs r ON r.id=q.run_id LEFT JOIN workflow_runs w ON w.id=q.workflow_run_id LEFT JOIN input_request_reads p ON p.request_id=q.id AND p.consumer_id=? WHERE q.project_id=? AND s.source!='application' AND s.archived=0 AND q.state='pending' AND COALESCE(r.state,w.state) IN ('accepted','running','waiting') AND COALESCE(r.cancel_requested_at,w.cancel_requested_at) IS NULL AND q.rowid>? AND (? IS NULL OR q.mode=?) ORDER BY q.rowid LIMIT ?", (consumer, project_id, cursor, mode, mode, limit + 1))
            return {"items": [{**self._view(db, q), "unread": q["read_at"] is None if consumer else None} for q in values[:limit]], "cursor": values[limit - 1]["position"] if len(values) > limit else None}
        return await self.host.store.call(read)

    async def get(self, request_id: str, *, project_id: str):
        """Read one question and the exact predecessor handoff versions."""
        from oea.catalog.reading import reader
        consumer = reader(required=False)
        def read(db):
            request = need(db, "input_requests", request_id)
            require(request["project_id"] == project_id, "PERMISSION_DENIED", "Input belongs to another project")
            self._owner(db, request)
            seen = one(db, "SELECT read_at FROM input_request_reads WHERE request_id=? AND consumer_id=?", (request_id, consumer)) if consumer else None
            return {**self._view(db, request), "unread": seen is None if consumer else None, "reply": json.loads(request["reply_json"]) if request["reply_json"] is not None else None, "reply_source": json.loads(request["responder_json"]) if request["responder_json"] else None}
        result = await self.host.store.call(read)
        for handoff in result["handoff"]:
            handoff["result"] = await self.host.workflows.node_result(result["workflow_run_id"], handoff["node_id"], project_id=project_id,
                step_id=handoff["step_id"], version=handoff["version"])
        return result

    async def mark_read(self, request_id: str, *, project_id: str):
        """Mark a displayed question read for this reader without answering it."""
        from oea.catalog.reading import reader
        consumer = reader()
        def write(db):
            request = need(db, "input_requests", request_id)
            require(request["project_id"] == project_id, "PERMISSION_DENIED", "Input belongs to another project")
            self._owner(db, request)
            db.execute("INSERT INTO input_request_reads(consumer_id,request_id,read_at) VALUES(?,?,?) ON CONFLICT(consumer_id,request_id) DO NOTHING", (consumer, request_id, now_ms()))
            if db.changes():
                event(db, "input.read", project_id=project_id, session_id=request["session_id"], data={"request_id": request_id, "consumer_id": consumer})
            return {"request_id": request_id, "unread": False}
        result = await self.host.store.call(write, transaction=True)
        self.host.notify()
        return result

    @staticmethod
    def reply_origin(source):
        if source.get("user_initiated") or source.get("kind") == "user":
            return {"kind": "user", "name": "user"}
        if source.get("kind") == "instance":
            return {key: source[key] for key in ("kind", "name", "instance_id", "agent_id", "run_id") if key in source}
        if source.get("application_id"):
            return {"kind": "application", "application_id": source["application_id"]}
        name = source.get("agent_name") or source.get("name")
        return {"kind": "external", "consumer_id": source.get("consumer_id"), "name": name if name and name != "external" else "外部 Agent", **({"registration_no": source["registration_no"], "product": source.get("product")} if source.get("registration_no") else {})}

    def record_reply(self, db, request, value, *, source=None, key=None):
        source = source or operation_context.get() or {}
        internal = continuing_input.get() == request["id"]
        number = self.registration(db, source, request["session_id"])
        if not internal:
            if request["mode"] == "human":
                require(source.get("user_initiated") or source.get("kind") == "user", "PERMISSION_DENIED", "This input requires a real client user's reply")
            elif request["recipient_instance_id"]:
                require(source.get("kind") == "instance" and source.get("instance_id") == request["recipient_instance_id"], "PERMISSION_DENIED", "Reply must come from the requested instance")
            elif request.get("recipient_registration_no"):
                require(not source.get("user_initiated") and number == request["recipient_registration_no"], "PERMISSION_DENIED", "Reply must come from the registered external account")
            else:
                require(not source.get("user_initiated") and (source.get("consumer_id") == request["recipient_consumer_id"]
                        or source.get("application_id") == request["recipient_consumer_id"]), "PERMISSION_DENIED", "Reply must come from the requested external Agent")
        if number and not source.get("registration_no"):
            account = one(db, "SELECT * FROM external_accounts WHERE registration_no=?", (number,))
            source = {**source, "registration_no": number, "name": account["name"], "product": account["product"]}
        encoded = encode(self.host.redact(value))
        require(len(encoded.encode()) <= 1024 * 1024, "INVALID_REQUEST", "Reply with large files by reference")
        if request["state"] == "answered":
            require(request["reply_json"] == encoded and (internal or request["reply_key"] == key), "INPUT_ALREADY_REPLIED", "This request already has a different reply")
            return
        require(request["state"] == "pending", "INPUT_CLOSED", "This question no longer accepts replies")
        db.execute("UPDATE input_requests SET state='answered',reply_json=?,reply_key=?,responder_json=?,updated_at=? WHERE id=?",
            (encoded, key, encode(self.reply_route(db, self.reply_origin(source))), now_ms(), request["id"]))
        event(db, "input.replied", project_id=request["project_id"], session_id=request["session_id"], instance_id=request["instance_id"], run_id=request["run_id"], data={"request_id": request["id"], "workflow_run_id": request["workflow_run_id"]})

    def resume_input(self, db, request_id, value, *, key, reuse_saved=False):
        request = need(db, "input_requests", request_id)
        if reuse_saved:
            require(request["state"] == "answered" and request["reply_json"] == encode(self.host.redact(value)), "INPUT_CHANGED", "Recovery must retain the already accepted reply")
        else:
            self.record_reply(db, request, value, key=key)
        db.execute("UPDATE input_requests SET applied_at=COALESCE(applied_at,?),updated_at=? WHERE id=?", (now_ms(), now_ms(), request_id))
        event(db, "input.closed", project_id=request["project_id"], session_id=request["session_id"], instance_id=request["instance_id"], run_id=request["run_id"], data={"request_id": request_id, "workflow_run_id": request["workflow_run_id"]})

    async def reply(self, request_id: str, input: str | dict, idempotency_key: str, *, project_id: str):
        """Answer the original request as its real user or designated controller."""
        require(0 < len(idempotency_key) <= 256, "INVALID_REQUEST", "Use a stable reply key")
        def accept(db):
            request = need(db, "input_requests", request_id)
            require(request["project_id"] == project_id, "PERMISSION_DENIED", "Input belongs to another project")
            self._owner(db, request)
            self.record_reply(db, request, input, key=idempotency_key)
        await self.host.store.call(accept, transaction=True)
        await self.wake(request_id)
        self.host.notify()
        return await self.get(request_id, project_id=project_id)

    def receive(self, db, message):
        """A directed message from the selected sender can answer an armed wait."""
        source = json.loads(message["source_json"])
        for request in rows(db, "SELECT q.* FROM input_requests q JOIN deliveries d ON d.instance_id=q.instance_id JOIN runs r ON r.id=q.run_id WHERE r.state IN ('accepted','running','waiting') AND r.cancel_requested_at IS NULL AND d.message_id=? AND q.state='pending' AND q.created_at<=? AND (q.mode='human' AND ?='user' OR q.mode='agent' AND (q.recipient_instance_id=? OR q.recipient_registration_no=? OR q.recipient_registration_no IS NULL AND q.recipient_consumer_id=?)) ORDER BY q.rowid", (message["id"], message["created_at"], source.get("kind"), source.get("instance_id"), source.get("registration_no"), source.get("consumer_id"))):
            if request["request_message_id"] == message["id"]:
                continue
            if source.get("kind") == "instance":
                from oea.contracts.configuration import RunConfiguration, AgentDefinition, manager_snapshot
                run = need(db, "runs", request["run_id"])
                instance = need(db, "instances", request["instance_id"])
                before = RunConfiguration.model_validate_json(run["config_json"])
                current = AgentDefinition.model_validate_json(need(db, "agent_definitions", instance["agent_id"])["config_json"])
                if instance["role"] == "manager":
                    current = manager_snapshot(current)
                from oea.collaboration.messages import Messages
                allowed = Messages.partner_ids(db, run, instance, before, current)
                if source["agent_id"] not in allowed:
                    continue
            self.record_reply(db, request, message["body"], source=source, key="message:" + message["id"])
            db.execute("UPDATE input_requests SET reply_message_id=? WHERE id=?", (message["id"], request["id"]))

    async def wake(self, request_id):
        request = await self.host.store.call(lambda db: need(db, "input_requests", request_id))
        if request["state"] != "answered" or request["applied_at"]:
            return
        token = continuing_input.set(request_id)
        try:
            if request["run_id"]:
                run = await self.host.runs.get(request["run_id"])
                if run["state"] == "waiting" and (run["wait"] or {}).get("request_id") == request_id:
                    if request["reply_message_id"]:
                        await self.host.store.call(lambda db: self.host.runs._resume(db, run["id"], "input:" + request_id,
                            input=json.loads(request["reply_json"]), source_message_id=request["reply_message_id"], refresh_capabilities=request["mode"] == "human"), transaction=True)
                        self.host.reviewing.discard(run["id"])
                        self.host.launch(run["id"])
                        self.host.notify()
                    else:
                        await self.host.runs.resume(run["id"], "input:" + request_id, input=json.loads(request["reply_json"]), refresh_capabilities=True)
            else:
                run = await self.host.workflows.get_run(request["workflow_run_id"], project_id=request["project_id"])
                selected = next((item["id"] for item in (run["wait"] or {}).get("interrupts", ()) if item.get("request_id") == request_id), None)
                if selected and run["state"] == "waiting":
                    await self.host.workflows.resume(run["id"], "input:" + request_id, project_id=request["project_id"], input=json.loads(request["reply_json"]), interrupt_id=selected)
        finally:
            continuing_input.reset(token)

    async def ready(self, *, run_id=None, workflow_run_id=None, message_id=None):
        if message_id:
            query, params = "reply_message_id=?", (message_id,)
        elif run_id:
            query, params = "run_id=?", (run_id,)
        else:
            query, params = "workflow_run_id=?", (workflow_run_id,)
        pending = await self.host.store.call(lambda db: rows(db, "SELECT id FROM input_requests WHERE state='answered' AND applied_at IS NULL AND " + query, params))
        for request in pending:
            await self.wake(request["id"])

    def close(self, db, *, run_id=None, workflow_run_id=None):
        column, identity = ("run_id", run_id) if run_id else ("workflow_run_id", workflow_run_id)
        pending = rows(db, "SELECT * FROM input_requests WHERE " + column + "=? AND state='pending'", (identity,))
        db.execute("UPDATE input_requests SET state='cancelled',updated_at=? WHERE " + column + "=? AND state='pending'", (now_ms(), identity))
        for request in pending:
            event(db, "input.closed", project_id=request["project_id"], session_id=request["session_id"], instance_id=request["instance_id"], run_id=request["run_id"], data={"request_id": request["id"], "workflow_run_id": request["workflow_run_id"]})
