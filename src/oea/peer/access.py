"""Host-owned per-project interaction grants. Invitations alone confer no Agent access."""

import json

from pydantic import StrictBool

from oea.contracts.configuration import Configuration
from oea.contracts.errors import require
from oea.peer.store import device, project
from oea.storage.persistence import encode, rows


class AgentAccess(Configuration):
    agent_id: str
    allow_chat: StrictBool = False
    allow_mentions: StrictBool = False


def candidates(db, project_id):
    return rows(db, """SELECT id,json_extract(config_json,'$.name') AS name FROM agent_definitions
                       WHERE project_id=? AND NOT coalesce(json_extract(config_json,'$.removed'),0)
                       AND NOT coalesce(json_extract(config_json,'$.remote_workspace'),0)
                       ORDER BY rowid""", (project_id,))


def interaction_view(db, project_id, saved):
    granted = {grant["agent_id"]: grant for grant in json.loads(saved)}
    return [dict(agent, allow_chat=granted.get(agent["id"], {}).get("allow_chat", False),
                 allow_mentions=granted.get(agent["id"], {}).get("allow_mentions", False))
            for agent in candidates(db, project_id)]


def serialize_access(db, project_id, grants):
    ids = {grant.agent_id for grant in grants}
    require(len(ids) == len(grants), "INVALID_REQUEST", "Duplicate Agent")
    require(ids <= {agent["id"] for agent in candidates(db, project_id)}, "NOT_FOUND", "Agent unavailable")
    return encode([item for item in grants if item.allow_chat or item.allow_mentions])


def allowed_agents(current, permission):
    return {entry["agent_id"] for entry in json.loads(current["agent_access_json"]) if entry[permission]}


def chat_access(db, peer_id, project_id, agent_id):
    current = project(db, device(db, peer_id), project_id)
    require(agent_id in allowed_agents(current, "allow_chat"), "NOT_FOUND", "Agent unavailable")


def mention_access(db, peer_id, project_id, agent_id):
    current = project(db, device(db, peer_id), project_id)
    require(agent_id in allowed_agents(current, "allow_mentions"), "PERMISSION_DENIED", "Agent unavailable")
