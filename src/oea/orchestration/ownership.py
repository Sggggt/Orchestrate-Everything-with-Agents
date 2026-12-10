"""Persisted node ownership shared by workflow execution and auxiliary work."""

from oea.catalog.service import need
from oea.contracts.configuration import AgentDefinition, RunConfiguration
from oea.contracts.errors import require
from oea.storage.persistence import rows


def node_identity(instance):
    return (instance["workflow_run_id"],instance.get("workflow_node_id"),instance.get("node_owner_id")) if instance.get("workflow_run_id") else None


def same_node(left, right):
    identity = node_identity(left)
    return bool(identity and identity == node_identity(right))


def actor(db, run_id):
    run = need(db, "runs", run_id)
    instance = need(db, "instances", run["instance_id"])
    workflow = need(db, "workflow_runs", instance["workflow_run_id"])
    require(instance["purpose"] == "workflow" and run["workflow_run_id"] == workflow["id"]
            and run["state"] == "running" and run["cancel_requested_at"] is None
            and workflow["cancel_requested_at"] is None,
            "PERMISSION_DENIED", "An active node execution is required")
    root = need(db, "workflow_runs", run["root_workflow_run_id"]) if run["root_workflow_run_id"] else need(db, "runs", run["root_run_id"])
    require(root["cancel_requested_at"] is None, "RUN_CANCELLED", "Root work was cancelled")
    before = RunConfiguration.model_validate_json(run["config_json"])
    current = AgentDefinition.model_validate_json(need(db, "agent_definitions", instance["agent_id"])["config_json"])
    require(current.enabled, "AGENT_DISABLED", "Agent is disabled")
    departments = {value["agent_id"] for value in rows(db,
        "SELECT DISTINCT agent_id FROM instances WHERE node_owner_id=? AND removed_at IS NULL",
        (instance["node_owner_id"],))}
    departments.update(value["agent_id"] for value in rows(db, "SELECT agent_id FROM agent_creations WHERE run_id=?", (run_id,)))
    return run, instance, departments, before.creation.enabled and current.creation.enabled


def descendants(db, run_id):
    return rows(db, "WITH RECURSIVE owned(id) AS (SELECT ? UNION ALL SELECT r.id FROM runs r JOIN owned o ON r.parent_run_id=o.id) "
                "SELECT r.id,r.state,r.stopped_at FROM runs r JOIN owned o ON o.id=r.id", (run_id,))
