"""Encrypted endpoint material and public, revocable device records."""

import json
import os

from cryptography.fernet import Fernet, InvalidToken

from oea.contracts.errors import RuntimeFault, require
from oea.security.files import atomic_write
from oea.security.secrets import dpapi
from oea.storage.persistence import encode, now_ms, one, rows


class PeerKeys:
    def __init__(self, root):
        self.path = root / "peer-keys.enc"
        self.cipher = None
        if os.name != "nt":
            key = root / "peer.key"
            if not key.exists() and not self.path.exists():
                atomic_write(key, Fernet.generate_key())
            os.chmod(key, 0o600)
            self.cipher = Fernet(key.read_bytes())
        self.values = {}
        if self.path.exists():
            data = self.path.read_bytes()
            try:
                self.values = json.loads(self.cipher.decrypt(data) if self.cipher else dpapi(data, decrypt=True))
            except (InvalidToken, ValueError):
                raise RuntimeFault("SECRET_UNAVAILABLE", "Unable to open the device vault") from None

    def put(self, key, value):
        updated = self.values.copy()
        if value is None:
            updated.pop(key, None)
        else:
            updated[key] = value
        data = encode(updated).encode()
        atomic_write(self.path, self.cipher.encrypt(data) if self.cipher else dpapi(data))
        self.values = updated


def setting(db, key, default=None):
    row = one(db, "SELECT value FROM peer_settings WHERE key=?", (key,))
    return json.loads(row["value"]) if row else default


def save_setting(db, key, value):
    db.execute("INSERT OR REPLACE INTO peer_settings(key,value) VALUES(?,?)", (key, encode(value)))


def remember(db, peer_id, kind, role, name, digest, spec, *, ticket=None, projects=None, persistent=True):
    db.execute("""INSERT INTO peers(peer_id,kind,role,display_name,relay_mode,relay_urls_json,inbound_token_digest,
                  last_ticket_json,allowed_projects_json,remember,state,last_seen_at,created_at)
                  VALUES(?,?,?,?,?,?,?,?,?,?,'active',?,?) ON CONFLICT(peer_id) DO UPDATE SET
                  display_name=excluded.display_name,role=excluded.role,relay_mode=excluded.relay_mode,
                  relay_urls_json=excluded.relay_urls_json,inbound_token_digest=excluded.inbound_token_digest,
                  last_ticket_json=excluded.last_ticket_json,allowed_projects_json=excluded.allowed_projects_json,
                  remember=excluded.remember,state='active',last_seen_at=excluded.last_seen_at
                  WHERE peers.state='revoked' AND peers.kind=excluded.kind""",
               (peer_id, kind, role, name, spec["relay_mode"], encode(spec["relay_urls"]), digest,
                encode(ticket) if ticket else None, encode(projects) if projects is not None else None,
                int(persistent), now_ms(), now_ms()))
    require(one(db, "SELECT changes() AS n")["n"], "PAIRING_UNAVAILABLE", "Device unavailable")


def migrate_mobile(root, db):
    """Convert a remembered protocol 4 pairing while the host is offline."""
    old = root / "mobile-pair.enc"
    if not old.exists():
        return
    data = old.read_bytes()
    saved = json.loads(dpapi(data, decrypt=True) if os.name == "nt"
                       else Fernet((root / "vault.key").read_bytes()).decrypt(data))
    vault = PeerKeys(root)
    require(vault.values.get("endpoint", saved["endpoint"]) == saved["endpoint"],
            "MIGRATION_CONFLICT", "Existing endpoint differs from the saved pairing")
    vault.put("endpoint", saved["endpoint"])
    spec = saved["spec"]
    params = (saved["phone"], "mobile", "owner", "Android", spec["relay_mode"], encode(spec["relay_urls"]),
              bytes.fromhex(saved["token"]), encode({"link_id": saved["id"]}),
              encode(saved["projects"]) if saved["projects"] is not None else None, now_ms())
    db.execute("""INSERT INTO peers(peer_id,kind,role,display_name,relay_mode,relay_urls_json,inbound_token_digest,
                  last_ticket_json,allowed_projects_json,state,created_at) VALUES(?,?,?,?,?,?,?,?,?,'active',?)""", params)
    save_setting(db, "endpoint", {"address": saved["address"], "relay_mode": spec["relay_mode"],
                                  "relay_urls": spec["relay_urls"]})


def device(db, peer_id, *, active=True):
    row = one(db, "SELECT * FROM peers WHERE peer_id=?", (peer_id,))
    if active:
        require(row and row["state"] == "active" and not setting(db, "paused", False),
                "PERMISSION_DENIED", "Device unavailable")
    return row


def allowed_projects(peer):
    return json.loads(peer["allowed_projects_json"]) if peer["allowed_projects_json"] else None


def is_owner(peer):
    return peer["kind"] == "mobile" and peer["role"] == "owner"


def accessible(row, peer):
    if peer["state"] != "active":
        return False
    if is_owner(peer):
        allowed = allowed_projects(peer)
        return allowed is None or allowed.get(row["id"]) == row["created_at"]
    scope = row["share_scope"]
    return row["visibility"] == "shared" and (
        scope == "all_peers" or scope == "selected_peers" and row["rule"] == "allow"
        or scope == "exclude_peers" and row["rule"] != "deny")


PROJECTS = """SELECT p.id,p.name,p.revision,p.created_at,p.visibility,p.share_scope,p.approval_required,p.agent_access_json,r.rule
              FROM projects p LEFT JOIN project_peer_rules r ON p.id=r.project_id AND r.peer_id=?
              WHERE p.archived=0"""


def project(db, peer, project_id):
    row = one(db, PROJECTS + " AND p.id=?", (peer["peer_id"], project_id))
    require(row and accessible(row, peer), "NOT_FOUND", "Project unavailable")
    return row


def visible(db, peer):
    return [r for r in rows(db, PROJECTS, (peer["peer_id"],)) if accessible(r, peer)]


def require_host_session(db, session_id):
    # A local copy of a group from a different host cannot be re-shared.
    require(not one(db, """SELECT 1 FROM instances i JOIN remote_agent_rooms r ON r.instance_id=i.id
                           WHERE i.session_id=? LIMIT 1""", (session_id,)), "NOT_FOUND", "Session unavailable")


def can_use_provider(db, peer, provider_id):
    if is_owner(peer):
        return True
    row = one(db, """SELECT p.visibility,p.share_scope,r.rule FROM provider_share_policies p
                     LEFT JOIN provider_peer_rules r ON p.provider_id=r.provider_id AND r.peer_id=?
                     WHERE p.provider_id IN (?, '*') ORDER BY p.provider_id='*' LIMIT 1""",
              (peer["peer_id"], provider_id))
    return bool(row and accessible(row, peer))


def revoke_projects(db, peer_id, ids):
    for project_id in ids:
        for table in ("remote_cache", "remote_projects"):
            db.execute(f"DELETE FROM {table} WHERE remote_peer_id=? AND remote_project_id=?", (peer_id, project_id))


def cancel_inbox(db, where, values):
    for item in rows(db, f"SELECT id,peer_id,operation,idempotency_key FROM inbox_items WHERE {where}", values):
        result = encode({"request_id": item["id"], "status": "cancelled"})
        db.execute("UPDATE peer_receipts SET result_json=? WHERE peer_id=? AND op=? AND key=?",
                   (result, item["peer_id"], item["operation"], item["idempotency_key"]))
    db.execute(f"UPDATE inbox_items SET status='cancelled',resolved_at=? WHERE {where}", [now_ms(), *values])


def cancel_pending(db, peer_id, project_id=None):
    where = "peer_id=? AND status='pending'"
    params = [now_ms(), peer_id]
    if project_id is not None:
        where += " AND project_id=?"
        params.append(project_id)
    cancel_inbox(db, where, params[1:])
    if project_id is not None:
        # Locally selected provider work is independent of sharing the project.
        where += " AND json_extract(payload_json,'$.turn_id') IS NULL"
    db.execute(f"UPDATE remote_workspace_approvals SET status='cancelled',resolved_at=? WHERE {where}", params)
    db.execute("DELETE FROM hosted_agent_bindings WHERE peer_id=?" +
               (" AND project_id=?" if project_id is not None else ""), params[1:])


def retire(db, peer_id, state):
    db.execute("DELETE FROM usage_peers WHERE peer_id=?", (peer_id,))
    db.execute("UPDATE peers SET state=?,inbound_token_digest=NULL,allowed_projects_json=NULL,last_ticket_json=NULL WHERE peer_id=?",
               (state, peer_id))
    for table in ("remote_projects", "remote_cache"):
        db.execute(f"DELETE FROM {table} WHERE remote_peer_id=?", (peer_id,))
    cancel_pending(db, peer_id)
    db.execute("UPDATE remote_session_members SET left_at=? WHERE peer_id=? AND left_at IS NULL",
               (now_ms(), peer_id))
