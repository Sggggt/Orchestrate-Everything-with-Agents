"""Read-only department ownership; it does not grant execution or cancellation."""

from oea.storage.persistence import one, rows


def instance_work_page(db, instance, agent, run, *, cursor=0, limit=25, ordinary_only=False):
    """One bounded roster projection, shared by discovery and manager context."""
    query = ("SELECT i.rowid AS position,i.*,r.id AS latest_run_id,r.state AS latest_state,substr(r.input_json,1,400) AS input_preview "
        "FROM instances i LEFT JOIN runs r ON r.id=COALESCE(i.active_run_id,(SELECT id FROM runs WHERE instance_id=i.id ORDER BY created_at DESC LIMIT 1)) "
        "WHERE i.session_id=? AND i.agent_id=? AND i.rowid>? AND i.removed_at IS NULL AND i.purpose='work'")
    params = [instance["session_id"], agent, cursor]
    if ordinary_only:
        query += " AND i.role='main'"
    if agent != instance["agent_id"]:
        query += " AND EXISTS(SELECT 1 FROM runs r WHERE r.instance_id=i.id AND r.root_run_id IS ? AND r.root_workflow_run_id IS ?)"
        params.extend((run["root_run_id"], run["root_workflow_run_id"]))
    values = rows(db, query + " ORDER BY i.rowid LIMIT ?", (*params, limit + 1))
    return {"items": values[:limit], "cursor": values[limit - 1]["position"] if len(values) > limit else None}


def manages_instance(db, manager, instance_id):
    if manager["role"] != "manager" or manager.get("purpose", "work") != "work" or not instance_id:
        return False
    return one(db, "SELECT 1 FROM instances i JOIN sessions s ON s.id=i.session_id "
        "WHERE i.id=? AND i.agent_id=? AND i.session_id=? AND i.role='main' AND i.purpose='work' AND s.source='platform'",
        (instance_id, manager["agent_id"], manager["session_id"])) is not None
