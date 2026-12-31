"""Durable free-form messages with directed work using ordinary Run acceptance."""

import hashlib
import json
from typing import Literal

from oea.catalog.service import need
from oea.catalog import reading
from oea.collaboration import chat_threads
from oea.collaboration.boards import Boards
from oea.collaboration.external_agents import ExternalAgents
from oea.collaboration.wakes import acknowledge
from oea.contracts.configuration import AgentDefinition, RunConfiguration, manager_snapshot
from oea.contracts.domain import MessageSpec, RunSpec
from oea.contracts.errors import RuntimeFault, require
from oea.context.store import ContextStore
from oea.interfaces.registry import operation_context
from oea.peer.access import allowed_agents
from oea.peer.store import device, is_owner, project
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows


class Messages:
    def __init__(self, host):
        self.host = host

    @staticmethod
    def source(db, run_id, session, *, current_definition=None, delivered_message=None):
        if session["source"] == "workflow":
            from oea.orchestration.ownership import actor
            return actor(db, run_id)
        require(session["source"] == "platform", "PERMISSION_DENIED", "Application execution has no platform communication capability")
        run = need(db, "runs", run_id)
        instance = need(db, "instances", run["instance_id"])
        require(instance["purpose"] == "work", "PERMISSION_DENIED", "Model probes have no platform communication identity")
        delivered_origin = json.loads(delivered_message["source_json"]) if delivered_message else {}
        persisted = (delivered_origin.get("kind") == "instance" and delivered_origin.get("run_id") == run_id
                     and delivered_origin.get("instance_id") == instance["id"] and instance["removed_at"] is None)
        if persisted:
            require(run["cancel_requested_at"] is None, "RUN_CANCELLED", "Original message work was cancelled")
        require(instance["session_id"] == session["id"] and (run["state"] == "running" or persisted) and run["cancel_requested_at"] is None,
                "PERMISSION_DENIED", "Sender does not own an active run in this session")
        before = RunConfiguration.model_validate_json(run["config_json"])
        current = current_definition or AgentDefinition.model_validate_json(need(db, "agent_definitions", instance["agent_id"])["config_json"])
        require(current.enabled and not current.removed, "AGENT_DISABLED", "Sender is disabled")
        if instance["role"] == "manager":
            require(session["mode"] == "collaborative" and current.manager is not None, "MODE_CHANGED", "Manager coordination is disabled")
            current = manager_snapshot(current)
        if run["root_run_id"]:
            require(need(db, "runs", run["root_run_id"])["cancel_requested_at"] is None, "RUN_CANCELLED", "Root intent was cancelled")
        else:
            require(need(db, "workflow_runs", run["root_workflow_run_id"])["cancel_requested_at"] is None, "RUN_CANCELLED", "Root intent was cancelled")
        departments = Messages.partner_ids(db, run, instance, before, current)
        return run, instance, departments, True

    @staticmethod
    def partner_ids(db, run, instance, before, current):
        departments = {instance["agent_id"]} | (set(before.communication.departments) & set(current.communication.departments))
        if before.creation.enabled and current.creation.enabled and "agent-factory" in before.plugins and "agent-factory" in current.plugins:
            departments.update(row["agent_id"] for row in rows(db, "SELECT agent_id FROM agent_creations WHERE run_id=?", (run["id"],)))
        creator = one(db, "SELECT i.agent_id FROM agent_creations c JOIN runs r ON r.id=c.run_id JOIN instances i ON i.id=r.instance_id WHERE c.agent_id=? AND i.session_id=? AND r.root_run_id IS ? AND r.root_workflow_run_id IS ?", (instance["agent_id"], instance["session_id"], run["root_run_id"], run["root_workflow_run_id"]))
        if creator:
            departments.add(creator["agent_id"])
        return departments

    @staticmethod
    def visible(db, board, source=None):
        return Boards.check(db, board["id"], project_id=board["project_id"], instance=source[1] if source else None)

    @staticmethod
    def _agent_recipient(db, board, agent_id, source):
        session_id = board["session_id"] or (source[1]["session_id"] if source else None)
        if session_id is None:
            return None, "SESSION_REQUIRED"
        if source and agent_id not in source[2]:
            return None, "NOT_DELIVERED"
        candidates = rows(db, """SELECT i.id,i.role FROM instances i
            JOIN sessions s ON s.id=i.session_id JOIN agent_definitions a ON a.id=i.agent_id
            WHERE i.session_id=? AND i.agent_id=? AND s.source='platform' AND s.mode='collaborative' AND i.removed_at IS NULL
            AND json_extract(a.config_json,'$.enabled')=1
            AND i.role='manager' AND i.purpose='work' AND json_type(a.config_json,'$.manager')='object'
            AND (? != 'inbox' OR EXISTS(SELECT 1 FROM board_readers r WHERE r.board_id=? AND r.instance_id=i.id))
            ORDER BY (i.role='manager') DESC LIMIT 2""", (session_id, agent_id, board["scope"], board["id"]))
        if not candidates:
            return None, "NOT_DELIVERED"
        if len(candidates) == 1:
            return candidates[0]["id"], None
        return None, "RECIPIENT_AMBIGUOUS"

    def _send(self, db, spec, *, source_run_id=None, unavailable_refs=(), remote=None):
        board = need(db, "boards", spec.board_id)
        source = None
        if source_run_id:
            run = need(db, "runs", source_run_id)
            sender = need(db, "instances", run["instance_id"])
            source = self.source(db, source_run_id, need(db, "sessions", sender["session_id"]))
            if sender["purpose"] == "workflow":
                spec = spec.model_copy(update={"notify_only": True})
        Boards.check(db, spec.board_id, project_id=source[1]["project_id"] if source else board["project_id"],
                     instance=source[1] if source else None, write=True, departments=source[2] if source else None)
        fingerprint = hashlib.sha256(encode({"spec": spec.model_dump(mode="json", exclude_defaults=True), "source_run_id": source_run_id}).encode("utf-8")).hexdigest()
        previous = one(db, "SELECT * FROM messages WHERE board_id=? AND idempotency_key=?", (spec.board_id, spec.idempotency_key))
        if previous:
            require(previous["input_hash"] == fingerprint, "IDEMPOTENCY_CONFLICT", "Message key has different content or ownership")
            caller = operation_context.get() or {}
            prior_origin = json.loads(previous["source_json"])
            if not source and caller.get("consumer_id") and not caller.get("user_initiated") and prior_origin.get("registration_no"):
                account = ExternalAgents.logged_in(db, required=True, session_id=board["session_id"])
                require(account["registration_no"] == prior_origin["registration_no"], "IDEMPOTENCY_CONFLICT", "Message key belongs to another registered external identity")
            if source:
                recipients = rows(db, "SELECT i.agent_id FROM deliveries d JOIN instances i ON i.id=d.instance_id WHERE d.message_id=?", (previous["id"],))
                require(all(item["agent_id"] in source[2] for item in recipients), "PERMISSION_DENIED", "An original recipient is no longer reachable")
            return previous, True
        identity = new_id("message")
        context = operation_context.get() or {}
        origin = ({"kind": "user", "name": "user"} if context.get("user_initiated") else {
            "kind": "external", "name": self.host.redact(context.get("agent_name") or "External Agent"), "consumer_id": context.get("consumer_id")}) if not source else {
            "kind": "instance", "instance_id": source[1]["id"], "name": source[1]["name"], "agent_id": source[1]["agent_id"], "run_id": source[0]["id"]}
        if remote:
            origin = remote
        if origin["kind"] == "external" and origin.get("consumer_id"):
            account = ExternalAgents.logged_in(db, required=board["scope"] == "session", session_id=board["session_id"])
            if account:
                origin.update(registration_no=account["registration_no"], product=account["product"], name=account["name"])
            if board["scope"] == "session":
                member = one(db, """SELECT m.id,c.id AS conversation FROM external_members m
                    LEFT JOIN chat_threads t ON t.member_id=m.id
                    LEFT JOIN provider_conversations c ON c.provider=t.provider AND c.session_id=m.session_id
                       AND c.folder=t.folder AND c.thread_id=t.thread_id AND c.registration_no=m.registration_no
                    WHERE m.session_id=? AND m.registration_no=? AND m.is_alias=0 AND m.left_at IS NULL""",
                    (board["session_id"], account["registration_no"]))
                require(member is not None, "EXTERNAL_MEMBER_REQUIRED", "Explicitly join this chat with members.join before sending")
                origin["member_id"] = member["id"]
                if member["conversation"] is not None:
                    origin["provider_conversation"] = member["conversation"]
        if spec.image_ids:
            require(not source and board["scope"] == "session" and len(set(spec.image_ids)) == len(spec.image_ids)
                    and not set(spec.image_ids).intersection(spec.artifact_ids)
                    and len(spec.artifact_ids) + len(spec.image_ids) <= 32,
                    "INVALID_REQUEST", "Attach images once to a session chat")
            self.host.artifacts.uploaded_images(db, board["project_id"], board["session_id"], spec.image_ids)
            origin["image_ids"] = spec.image_ids
        db.execute("INSERT INTO messages(id,project_id,session_id,board_id,source_json,body,root_run_id,root_workflow_run_id,idempotency_key,input_hash,created_at,notify_only) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (identity, board["project_id"], board["session_id"], board["id"], encode(origin), self.host.redact(spec.content),
             source[0]["root_run_id"] if source else None, source[0]["root_workflow_run_id"] if source else None, spec.idempotency_key, fingerprint, now_ms(), int(spec.notify_only)))
        origin_peer = (remote["peer_id"] if remote else source[0].get("origin_peer_id") if source
                       else context.get("origin_peer_id"))
        mention_grants = None
        if origin_peer:
            db.execute("UPDATE messages SET origin_peer_id=?,origin_member_id=? WHERE id=?",
                       (origin_peer, origin.get("member_id"), identity))
            if not source and (spec.mentions or spec.agent_mentions) and origin["kind"] != "remote_provider":
                peer = device(db, origin_peer)
                current = project(db, peer, board["project_id"])
                if not is_owner(peer):
                    mention_grants = allowed_agents(current, "allow_mentions")
        # The outer envelope has been accepted. Optional references and mentions
        # report their own failures without losing the original body.
        issues, accepted_refs, accepted_artifacts = [], [], []
        for field in ("reply_to", "topic_id"):
            target = getattr(spec, field)
            if not target:
                continue
            previous = one(db, "SELECT board_id FROM messages WHERE id=?", (target,))
            if previous and previous["board_id"] == board["id"]:
                db.execute("UPDATE messages SET " + field + "=? WHERE id=?", (target, identity))
            else:
                issues.append({"field": field, "target": target, "reason": "REFERENCE_UNAVAILABLE"})
        for reference in dict.fromkeys(spec.context_refs):
            evidence = one(db, "SELECT * FROM context_sources WHERE id=?", (reference,))
            try:
                require(reference not in unavailable_refs and evidence and evidence["project_id"] == board["project_id"], "REFERENCE_UNAVAILABLE", "Reference is unavailable")
                if source:
                    ContextStore.check_access(db, source[1], evidence)
                db.execute("INSERT INTO message_context_refs VALUES(?,?)", (identity, reference))
                accepted_refs.append(reference)
            except RuntimeFault:
                issues.append({"field": "context_refs", "target": reference, "reason": "REFERENCE_UNAVAILABLE"})
        for artifact_id in dict.fromkeys(spec.artifact_ids + spec.image_ids):
            artifact = one(db, "SELECT project_id,instance_id FROM artifacts WHERE id=?", (artifact_id,))
            if artifact and artifact["project_id"] == board["project_id"] and (not source or artifact["instance_id"] == source[1]["id"] or one(db, "SELECT 1 FROM run_artifacts WHERE run_id=? AND artifact_id=?", (source_run_id, artifact_id))):
                db.execute("INSERT INTO message_artifacts VALUES(?,?)", (identity, artifact_id))
                accepted_artifacts.append(artifact_id)
            else:
                issues.append({"field": "artifact_ids", "target": artifact_id, "reason": "REFERENCE_UNAVAILABLE"})
        targets = {}
        exact = ([board["owner_instance_id"]] if board["scope"] == "inbox" else []) + list(spec.mentions)
        for target in dict.fromkeys(exact):
            recipient = one(db, "SELECT * FROM instances WHERE id=?", (target,))
            available = recipient and recipient["purpose"] in {"work", "workflow"} and recipient["removed_at"] is None and Boards.can_read(db, board, recipient)
            if available and mention_grants is not None:
                available = recipient["agent_id"] in mention_grants
            if source and available:
                available = recipient["session_id"] == source[1]["session_id"] and recipient["agent_id"] in source[2]
                if source[1]["purpose"] == "workflow":
                    from oea.orchestration.ownership import same_node
                    available = available and same_node(source[1], recipient)
            if available:
                config = one(db, "SELECT config_json FROM agent_definitions WHERE id=?", (recipient["agent_id"],))
                definition = json.loads(config["config_json"]) if config else {}
                available = definition.get("enabled") and not definition.get("remote_workspace")
                if available and recipient["role"] == "manager":
                    available = need(db, "sessions", recipient["session_id"])["mode"] == "collaborative" and json.loads(config["config_json"]).get("manager") is not None
            if not available:
                issues.append({"field": "mentions", "target": target, "reason": "NOT_DELIVERED"})
                continue
            targets[target] = None
        for agent_id in dict.fromkeys(spec.agent_mentions):
            if mention_grants is not None and agent_id not in mention_grants:
                target, reason = None, "NOT_DELIVERED"
            else:
                target, reason = self._agent_recipient(db, board, agent_id, source)
            if reason:
                issues.append({"field": "agent_mentions", "target": agent_id, "reason": reason})
            else:
                targets[target] = None
        for target in targets:
            db.execute("INSERT INTO deliveries(message_id,instance_id,delivered_at) VALUES(?,?,?)", (identity, target, now_ms()))
            for reference in accepted_refs:
                db.execute("INSERT OR IGNORE INTO context_grants VALUES(?,?,?)", (reference, target, identity))
            if not spec.notify_only:
                self._start_recipient(db, identity, target, source, accepted_artifacts, issues)
        participant_count, participant_ids = 0, set()
        for target in dict.fromkeys(spec.external_mentions):
            recipient = one(db, """SELECT m.id,m.name,l.registration_no IS NOT NULL AS online
                FROM external_members m
                JOIN external_members target ON target.registration_no=m.registration_no AND target.session_id=m.session_id
                LEFT JOIN chat_logins l ON l.registration_no=m.registration_no
                    AND (l.bound_session IS NULL OR l.bound_session=m.session_id)
                WHERE target.id=? AND m.session_id=? AND m.is_alias=0 AND m.left_at IS NULL""",
                (target, board["session_id"]))
            if not recipient:
                recipient = self.host.peers.chat.recipient(db, board, target)
            if board["scope"] != "session" or source and source[1]["purpose"] != "work" or not recipient:
                issues.append({"field": "external_mentions", "target": target, "reason": "NOT_DELIVERED"})
                continue
            if recipient["id"] in participant_ids:
                continue
            participant_ids.add(recipient["id"])
            db.execute("INSERT INTO participant_deliveries(message_id,member_id,kind,name,delivered_at,status) VALUES(?,?,?,?,?,?)",
                       (identity, recipient["id"], recipient.get("member_kind", "external"), recipient["name"], now_ms(),
                        "delivered" if recipient["online"] else "queued_offline"))
            participant_count += 1
        if origin["kind"] in {"user", "remote_user"} and targets:
            db.executemany("UPDATE instances SET human_participated=1 WHERE id=? AND purpose='work'", ((target,) for target in targets))
        self.host.inputs.receive(db, need(db, "messages", identity))
        db.execute("UPDATE messages SET issues_json=? WHERE id=?", (encode(issues), identity))
        event(db, "message.accepted", project_id=board["project_id"], session_id=board["session_id"], data={"message_id": identity, "board_id": board["id"], "notification_count": len(targets) + participant_count})
        return need(db, "messages", identity), False

    def _start_recipient(self, db, message_id, instance_id, source, artifact_ids, issues):
        # Accepted work and persistent waits already own this instance's context.
        # Leave their delivery unread for the existing incremental inbox path.
        if one(db, "SELECT 1 FROM runs WHERE instance_id=? AND (state IN ('accepted','running','waiting') OR stopped_at IS NULL) LIMIT 1", (instance_id,)):
            return
        recipient = need(db, "instances", instance_id)
        if source:
            definition = AgentDefinition.model_validate_json(need(db, "agent_definitions", recipient["agent_id"])["config_json"])
            if recipient["role"] == "manager":
                definition = manager_snapshot(definition) if definition.manager else definition
            if source[1]["agent_id"] not in {recipient["agent_id"], *definition.communication.departments}:
                issues.append({"field": "mentions", "target": instance_id, "reason": "WORK_NOT_ACCEPTED", "code": "PERMISSION_DENIED"})
                return
        # Preserve the message even when its requested work cannot be accepted.
        # Each recipient's acceptance (including budget/artifact allocation) is atomic.
        db.execute("SAVEPOINT message_work")
        try:
            run, _ = self.host.runs._submit(db, RunSpec(instance_id=instance_id, input="",
                artifact_ids=artifact_ids, parent_run_id=source[0]["id"] if source else None,
                idempotency_key="message:" + message_id), source_message_id=message_id)
            db.execute("UPDATE deliveries SET run_id=? WHERE message_id=? AND instance_id=?", (run["id"], message_id, instance_id))
            return run["id"]
        except RuntimeFault as error:
            db.execute("ROLLBACK TO message_work")
            issues.append({"field": "mentions", "target": instance_id, "reason": "WORK_NOT_ACCEPTED", "code": error.code})
        finally:
            db.execute("RELEASE message_work")

    def accept_pending(self, db, instance):
        """Accept an unread handling request in the same transaction as idle handoff."""
        if instance["purpose"] != "work" or need(db, "sessions", instance["session_id"])["source"] != "platform":
            return
        if one(db, "SELECT 1 FROM runs WHERE instance_id=? AND (state IN ('accepted','running','waiting') OR stopped_at IS NULL) LIMIT 1", (instance["id"],)):
            return
        while True:
            message = one(db, "SELECT m.* FROM deliveries d JOIN messages m ON m.id=d.message_id "
                "WHERE d.instance_id=? AND d.read_at IS NULL AND d.run_id IS NULL AND m.notify_only=0 "
                "AND NOT EXISTS(SELECT 1 FROM json_each(m.issues_json) issue WHERE json_extract(issue.value,'$.target')=? "
                "AND json_extract(issue.value,'$.reason')='WORK_NOT_ACCEPTED') ORDER BY m.position LIMIT 1", (instance["id"], instance["id"]))
            if message is None:
                return
            issues = json.loads(message["issues_json"])
            try:
                board = need(db, "boards", message["board_id"])
                require(Boards.can_read(db, board, instance), "PERMISSION_DENIED", "Message is no longer readable by this instance")
                origin = json.loads(message["source_json"])
                source = None
                if origin.get("kind") == "instance":
                    sender = need(db, "instances", origin["instance_id"])
                    source = self.source(db, origin["run_id"], need(db, "sessions", sender["session_id"]), delivered_message=message)
                    require(instance["session_id"] == sender["session_id"] and instance["agent_id"] in source[2],
                            "PERMISSION_DENIED", "Recipient is no longer reachable by the original sender")
                    Boards.check(db, board["id"], project_id=sender["project_id"], instance=sender, write=True, departments=source[2])
                artifacts = tuple(value["artifact_id"] for value in rows(db, "SELECT artifact_id FROM message_artifacts WHERE message_id=? ORDER BY artifact_id", (message["id"],)))
                identity = self._start_recipient(db, message["id"], instance["id"], source, artifacts, issues)
            except RuntimeFault as error:
                identity = None
                issues.append({"field": "mentions", "target": instance["id"], "reason": "WORK_NOT_ACCEPTED", "code": error.code})
            db.execute("UPDATE messages SET issues_json=? WHERE id=?", (encode(issues), message["id"]))
            if identity:
                event(db, "message.work_accepted", project_id=instance["project_id"], session_id=instance["session_id"],
                      instance_id=instance["id"], run_id=identity, data={"message_id": message["id"]})
                return identity

    @staticmethod
    def _view(row):
        return {key: row[key] for key in ("id", "position", "project_id", "session_id", "board_id", "root_run_id", "root_workflow_run_id", "reply_to", "topic_id", "created_at")} | {
            "content": row["body"], "notify_only": bool(row["notify_only"]), "source": json.loads(row["source_json"]), "issues": json.loads(row["issues_json"])}

    def receipt(self, db, row):
        identity = row["id"]
        view = self._view(row)
        for issue in view["issues"]:
            if issue["reason"] == "WAKE_PENDING" and (identity, issue["target"]) not in self.host.providers.pending_wakes:
                issue.update(reason="WAKE_UNCONFIRMED", code="LOGIN_CHANGED")
        deliveries = rows(db, """SELECT d.*,i.name AS instance_name,'instance' kind,'delivered' status,
            r.state AS run_state,json_extract(r.error_json,'$.code') AS run_error_code
            FROM deliveries d JOIN instances i ON i.id=d.instance_id LEFT JOIN runs r ON r.id=d.run_id
            WHERE d.message_id=? ORDER BY d.rowid""", (identity,))
        deliveries += rows(db, """SELECT d.message_id,d.member_id,d.kind,d.name,d.delivered_at,d.read_at,
            d.status,d.run_state,d.run_error_code,e.registration_no,NULL AS instance_id,NULL AS run_id
            FROM participant_deliveries d LEFT JOIN external_members e ON e.id=d.member_id
            WHERE d.message_id=? ORDER BY d.rowid""", (identity,))
        rejected = {issue["target"] for issue in view["issues"] if issue["reason"] == "WORK_NOT_ACCEPTED"}
        for item in deliveries:
            if item["run_state"]:
                item["work_accepted"] = True
            elif item["instance_id"] in rejected:
                item["work_accepted"] = False
        return view | {"deliveries": deliveries,
            "context_refs": [item["source_id"] for item in rows(db, "SELECT source_id FROM message_context_refs WHERE message_id=?", (identity,))],
            "artifact_ids": [item["artifact_id"] for item in rows(db, "SELECT artifact_id FROM message_artifacts WHERE message_id=?", (identity,))]}

    async def send(self, spec: MessageSpec):
        self.host.assert_open()
        return await self._accept(MessageSpec.model_validate(spec))

    async def send_public(self, spec: MessageSpec, check_scope, *, phone_id=None):
        """Accept a paired user's broadcast with a transactional scope check."""
        self.host.assert_open()
        token = operation_context.set({"operation": "messages.send", "user_initiated": True, "origin_peer_id": phone_id})
        try:
            return await self._accept(spec, check_scope=check_scope)
        finally:
            operation_context.reset(token)

    async def send_from(self, run_id, spec, *, action_id=None):
        require(run_id in self.host.active, "STALE_RUN", "Sender no longer owns execution")
        spec = MessageSpec.model_validate(spec)
        context, unavailable = self.host.active[run_id], []
        for reference in spec.context_refs:
            try:
                await self.host.contexts.authorize_reference(context.run, context.instance, reference, self.host.authorize)
            except RuntimeFault:
                unavailable.append(reference)
        return await self._accept(spec, source_run_id=run_id, action_id=action_id, unavailable_refs=unavailable)

    async def _accept(self, spec, *, source_run_id=None, action_id=None, unavailable_refs=(), check_scope=None):
        def accept(db):
            checked = check_scope(db) if check_scope else None
            remote = checked if isinstance(checked, dict) and checked.get("peer_id") else None
            row, reused = self._send(db, spec, source_run_id=source_run_id, unavailable_refs=unavailable_refs, remote=remote)
            receipt = self.receipt(db, row) | {"reused": reused}
            changed = []
            sender = receipt["source"]
            if (not reused and row["reply_to"] and sender.get("member_id")
                    and sender["kind"] in ("external", "remote_provider")):
                changed = acknowledge(db, dict(sender, session_id=row["session_id"]), message_id=row["reply_to"])
                if changed:
                    event(db, "member.read", project_id=row["project_id"], session_id=row["session_id"],
                          data={"member_id": sender["member_id"], "message_id": row["reply_to"]})
            if action_id:
                receipt = self.host.tools.commit_owned(db, action_id, source_run_id, receipt)
            wake = []
            if spec.external_mentions and not spec.notify_only and not reused:
                wake = chat_threads.recipients(db, row["id"])
            return receipt, wake, changed
        receipt, wake, changed = await self.host.store.call(accept, transaction=True)
        self.host.providers.acknowledge(changed)
        for target in wake:
            self.host.providers.wake(target, receipt)
        for delivery in receipt["deliveries"]:
            if delivery["run_id"]:
                self.host.launch(delivery["run_id"])
        if not receipt["reused"] and receipt.get("session_id"):
            self.host.peers.chat.changed(receipt["session_id"])
            if spec.external_mentions and not spec.notify_only:
                await self.host.peers.chat.deliver(receipt)
        await self.host.inputs.ready(message_id=receipt["id"])
        self.host.notify()
        return receipt

    async def get(self, message_id: str, *, project_id: str):
        def read(db):
            row = need(db, "messages", message_id)
            Boards.check(db, row["board_id"], project_id=project_id)
            return self.receipt(db, row)
        return await self.host.store.call(read)

    @staticmethod
    def scope(db, board_id, project_id, session_id=None, instance=None):
        require((board_id is None) != (session_id is None), "INVALID_REQUEST", "Choose one board or session message scope")
        if board_id is not None:
            return Boards.check(db, board_id, project_id=project_id, instance=instance)
        require(instance is None, "PERMISSION_DENIED", "Session-wide message supervision is a controller capability")
        require(need(db, "sessions", session_id)["project_id"] == project_id, "PERMISSION_DENIED", "Session belongs to another project")
        return None

    def page(self, db, board_id, *, project_id, after=0, limit=25, topic_id=None, order="asc", before=None, instance=None, session_id=None):
        max_limit = 250 if session_id is not None else 100
        require(type(after) is int and 0 <= after < 2**63 and (before is None or type(before) is int and 0 <= before < 2**63) and 1 <= limit <= max_limit and order in {"asc", "desc"}, "INVALID_REQUEST", "Read a bounded message page")
        self.scope(db, board_id, project_id, session_id, instance)
        query = "SELECT m.*,b.scope AS board_scope,b.name AS board_name,b.owner_instance_id AS inbox_owner_id,i.name AS inbox_owner_name FROM messages m JOIN boards b ON b.id=m.board_id LEFT JOIN instances i ON i.id=b.owner_instance_id WHERE "
        query += "m.board_id=?" if board_id is not None else "m.session_id=?"
        query += " AND m.position>?"
        params = [board_id if board_id is not None else session_id, after]
        if before is not None:
            query += " AND m.position<?"
            params.append(before)
        if topic_id:
            query += " AND (m.topic_id=? OR m.id=?)"
            params.extend((topic_id, topic_id))
        values = rows(db, query + " ORDER BY m.position " + ("DESC" if order == "desc" else "ASC") + " LIMIT ?", (*params, limit + 1))
        return {"items": [self.receipt(db, row) | ({"board": {"id": row["board_id"], "name": row["board_name"], "scope": row["board_scope"],
                    "owner_instance_id": row["inbox_owner_id"], "owner_name": row["inbox_owner_name"]}} if session_id is not None else {}) for row in values[:limit]],
                "cursor": values[limit - 1]["position"] if len(values) > limit else None,
                "next_position": values[min(limit, len(values)) - 1]["position"] if values else after}

    async def list(self, board_id: str | None = None, *, project_id: str, after: int = 0, limit: int = 25, topic_id: str | None = None,
                   order: Literal["asc", "desc"] = "asc", before: int | None = None, session_id: str | None = None):
        return await self.host.store.call(lambda db: self.page(db, board_id, project_id=project_id, after=after, limit=limit, topic_id=topic_id, order=order, before=before, session_id=session_id), transaction="read")

    @staticmethod
    def save_position(db, board_id, consumer_id, position):
        require(type(position) is int and 0 <= position < 2**63, "INVALID_REQUEST", "Use a saved message position")
        require(position == 0 or one(db, "SELECT 1 FROM messages WHERE board_id=? AND position=?", (board_id, position)), "INVALID_REQUEST", "Read position belongs to another board")
        db.execute("INSERT INTO board_read_positions VALUES(?,?,?,?) ON CONFLICT(consumer_id,board_id) DO UPDATE SET position=MAX(position,excluded.position),updated_at=excluded.updated_at", (consumer_id, board_id, position, now_ms()))
        return one(db, "SELECT position FROM board_read_positions WHERE consumer_id=? AND board_id=?", (consumer_id, board_id))["position"]

    async def mark_read(self, board_id: str | None, consumer_id: str, position: int, *, project_id: str, session_id: str | None = None):
        consumer_id = reading.reader(consumer_id)
        def write(db):
            board = self.scope(db, board_id, project_id, session_id)
            if board is not None:
                saved = self.save_position(db, board_id, consumer_id, position)
                owner = board["session_id"]
                result = {"board_id": board_id, "position": saved}
            else:
                require(type(position) is int and 0 <= position < 2**63 and (position == 0 or one(db,
                    "SELECT 1 FROM messages WHERE session_id=? AND position=?", (session_id, position))), "INVALID_REQUEST", "Read position belongs to another session")
                db.execute("INSERT INTO board_read_positions(consumer_id,board_id,position,updated_at) "
                    "SELECT ?,board_id,MAX(position),? FROM messages WHERE session_id=? AND position<=? GROUP BY board_id "
                    "ON CONFLICT(consumer_id,board_id) DO UPDATE SET position=MAX(position,excluded.position),updated_at=excluded.updated_at",
                    (consumer_id, now_ms(), session_id, position))
                owner, saved = session_id, position
                result = {"session_id": session_id, "position": saved, "positions": self.session_positions(db, session_id, consumer_id)}
            event(db, "message.read", project_id=project_id, session_id=owner, data={"board_id": board_id, "consumer_id": consumer_id, "position": saved})
            return result | {"summary": reading.summary(db, owner, project_id, consumer_id) if owner else None}
        result = await self.host.store.call(write, transaction=True)
        self.host.notify()
        return result

    @staticmethod
    def session_positions(db, session_id, consumer_id):
        return {item["board_id"]: item["position"] for item in rows(db,
            "SELECT p.board_id,p.position FROM board_read_positions p JOIN boards b ON b.id=p.board_id WHERE p.consumer_id=? AND b.session_id=?", (consumer_id, session_id))}

    async def unread(self, board_id: str | None, consumer_id: str, *, project_id: str, session_id: str | None = None):
        consumer_id = reading.reader(consumer_id)
        def read(db):
            self.scope(db, board_id, project_id, session_id)
            if session_id is not None:
                positions = self.session_positions(db, session_id, consumer_id)
                count = one(db, "SELECT COUNT(*) AS count FROM messages m LEFT JOIN board_read_positions p ON p.board_id=m.board_id AND p.consumer_id=? WHERE m.session_id=? AND m.position>COALESCE(p.position,0)", (consumer_id, session_id))["count"]
                return {"session_id": session_id, "position": max(positions.values(), default=0), "positions": positions, "count": count}
            cursor = one(db, "SELECT position FROM board_read_positions WHERE consumer_id=? AND board_id=?", (consumer_id, board_id))
            position = cursor["position"] if cursor else 0
            return {"position": position, "count": one(db, "SELECT COUNT(*) AS count FROM messages WHERE board_id=? AND position>?", (board_id, position))["count"]}
        return await self.host.store.call(read)
