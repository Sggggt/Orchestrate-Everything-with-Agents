"""Stable, bounded file-change cards; attribution is separate from content hashes."""

import json

from oea.storage.persistence import encode
from oea.workspace.file_io import same_revision


class FileFacts:
    @staticmethod
    def actor_visible(context, record):
        if record.get("writer_instance_id") == context.instance["id"]:
            return True
        if context.scope.source == "application":
            return False
        if context.scope.source == "workflow":
            from oea.orchestration.ownership import same_node
            return same_node(context.instance,{"workflow_run_id":record.get("writer_workflow_run_id"),"workflow_node_id":record.get("writer_workflow_node_id"),"node_owner_id":record.get("writer_node_owner_id")})
        allowed = {context.instance["agent_id"]} | (set(context.definition.communication.departments) & set(context.current_definition().communication.departments))
        return record.get("writer_session_id") == context.instance["session_id"] and record.get("writer_agent_id") in allowed

    @classmethod
    def card(cls, context, record):
        baseline, current = json.loads(record["baseline_json"]), json.loads(record["current_json"])
        actor = {"attribution":"unknown"}
        if record.get("event_source") == "managed" and cls.actor_visible(context,record):
            actor = {"attribution":"managed", "claim":"proven_managed_action", "agent_id":record["writer_agent_id"], "instance_id":record["writer_instance_id"],
                     "run_id":record["writer_run_id"], "action_id":record["writer_action_id"]}
        if record.get("event_source") == "managed" and actor["attribution"] == "unknown":
            actor = {"attribution":"not_visible","reason":"outside_current_collaboration"}
        value = {"path":record["path"], "baseline":baseline, "current":current,
                 "content_changed":None if current.get("observation_error") else baseline.get("sha256") != current.get("sha256"), "writer":actor,
                 "observation_status":"unavailable" if current.get("observation_error") else "current" if same_revision(baseline,current) else "changed",
                 "source_changed":None if current.get("observation_error") else True}
        if record.get("event_id") and (actor["attribution"] == "managed" or record.get("event_source") == "metadata"):
            value.update(event_id=record.get("event_id"),evidence={"tool":"edit_file","operation":"event","event_id":record.get("event_id")})
        if actor["attribution"] == "managed" and context.scope.source == "platform" and record.get("reply_board_id"):
            value["contact"] = {"tool":"send_message","board_id":record["reply_board_id"],"mentions":[record["writer_instance_id"]]}
        return value

    @classmethod
    def project(cls, context, records, *, cursor=0, limit=32):
        changed = [record for record in records if record.get("event_id") or not same_revision(json.loads(record["baseline_json"]),json.loads(record["current_json"]))]
        changed.sort(key=lambda record:(record.get("event_position") or 0,record["path"]),reverse=True)
        return {"coverage":"managed", "shell_read_set":"not_observed", "external_writer_attribution":"unknown",
                "items":[cls.card(context,record) for record in changed[cursor:cursor+limit]],
                "next_cursor":cursor+limit if cursor+limit < len(changed) else None, "total":len(changed)}

    @staticmethod
    def messages(value):
        if not value["items"]:
            return []
        return [{"role":"user","content":"Current shared-file observations supersede older file revisions in history or memory. "
                 "A changed input may require review; it does not prove the business result failed. Managed attribution names a proven action; "
                 "unknown does not identify a writer. Read current content, inspect the retained proposal and coordinate through currently granted tools:\n" + encode(value)}]
