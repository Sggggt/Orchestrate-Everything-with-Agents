"""The management boundary excludes application business objects by saved ownership."""

from oea.contracts.errors import require
from oea.storage.persistence import one
import json


OWNERS = {
    "request_id": "SELECT s.source FROM input_requests q JOIN sessions s ON s.id=q.session_id WHERE q.id=?",
    "board_id": "SELECT CASE WHEN s.source='application' THEN 'application' WHEN i.purpose='workflow' THEN 'workflow' ELSE COALESCE(s.source,'platform') END AS source FROM boards b LEFT JOIN sessions s ON s.id=b.session_id LEFT JOIN instances i ON i.id=b.owner_instance_id WHERE b.id=?",
    "message_id": "SELECT s.source FROM messages m JOIN sessions s ON s.id=m.session_id WHERE m.id=?",
    "session_id": "SELECT source FROM sessions WHERE id=?",
    "instance_id": "SELECT CASE WHEN s.source='application' THEN 'application' WHEN i.purpose='workflow' THEN 'workflow' ELSE s.source END AS source FROM instances i JOIN sessions s ON s.id=i.session_id WHERE i.id=?",
    "run_id": "SELECT CASE WHEN s.source='application' THEN 'application' WHEN r.workflow_run_id IS NOT NULL THEN 'workflow' ELSE s.source END AS source,r.wait_json FROM runs r JOIN instances i ON i.id=r.instance_id JOIN sessions s ON s.id=i.session_id WHERE r.id=?",
    "action_id": "SELECT CASE WHEN s.source='application' THEN 'application' WHEN r.workflow_run_id IS NOT NULL THEN 'workflow' ELSE s.source END AS source FROM actions a JOIN runs r ON r.id=a.run_id JOIN instances i ON i.id=r.instance_id JOIN sessions s ON s.id=i.session_id WHERE a.id=?",
    "workflow_run_id": "SELECT CASE WHEN s.source='application' THEN 'application' ELSE 'workflow' END AS source FROM workflow_runs w JOIN sessions s ON s.id=w.session_id WHERE w.id=?",
    "artifact_id": "SELECT s.source FROM artifacts a JOIN sessions s ON s.id=a.session_id WHERE a.id=?",
    "upload_id": "SELECT s.source FROM artifact_uploads a JOIN sessions s ON s.id=a.session_id WHERE a.id=?",
    "budget_id": "SELECT s.source FROM budgets b JOIN sessions s ON s.id=b.session_id WHERE b.id=?",
    "reference": "SELECT s.source FROM context_sources c JOIN instances i ON i.id=c.instance_id JOIN sessions s ON s.id=i.session_id WHERE c.id=?",
}
ALIASES = {"parent_run_id": "run_id", "root_run_id": "run_id", "owner_instance_id": "instance_id"}


def platform_object(db, kind, identity):
    owner = one(db, OWNERS[kind], (identity,))
    require(owner is None or owner["source"] in {"platform", "workflow"}, "PERMISSION_DENIED", "Object is not available through the platform interface")


def objects(params):
    for key in (*OWNERS, *ALIASES):
        value = params.get(key)
        if value:
            yield ALIASES.get(key, key), value
    for key, kind in (("image_ids", "artifact_id"), ("artifact_ids", "artifact_id"), ("context_refs", "reference")):
        for value in params.get(key, ()):
            yield kind, value
    spec = params.get("spec")
    if spec is not None:
        # Only the typed intent's ownership fields are relevant. Business input
        # and arbitrary document dictionaries are never recursively interpreted.
        yield from objects(vars(spec) if hasattr(type(spec), "model_fields") else spec)


def platform_parameters(db, params):
    for kind, identity in objects(params):
        platform_object(db, kind, identity)


class PlatformAccess:
    def __init__(self, host):
        self.host = host

    async def guard(self, operation, params):
        owned = tuple(dict.fromkeys(objects(params)))
        if owned:
            def check(db):
                for kind, identity in owned:
                    owner = one(db, OWNERS[kind], (identity,))
                    require(not owner or owner["source"] in {"platform", "workflow"}, "PERMISSION_DENIED", "Object is not available through the platform interface")
                    continuation = operation == "runs.resume" and kind == "run_id" and json.loads(owner.get("wait_json") or "{}").get("kind") in {"input", "confirmation"} if owner else False
                    require(not owner or owner["source"] != "workflow" or self.host.registry.read_only[operation]
                            or operation.startswith("workflows.") or operation in {"runs.confirm_action", "runs.mark_handled", "inputs.reply"} or continuation,
                            "PERMISSION_DENIED", "Use the workflow engine to manage its execution")
            await self.host.store.call(check)
