"""Offline transition from remote Agent execution to host-owned conversations."""

from oea.storage.persistence import now_ms


def retire_agent_sharing(db):
    """Keep original definitions, conversations, receipts and unresolved effects intact."""
    stamp = now_ms()
    db.execute("""UPDATE inbox_items SET status='cancelled',updated_at=?,resolved_at=?,
                  payload_json=json_set(coalesce(payload_json,'{}'),'$.reason','AGENT_HOST_ONLY')
                  WHERE status='pending' AND operation LIKE 'agents.%'""", (stamp, stamp))
    db.execute("""UPDATE peer_receipts AS r SET result_json=(
                    SELECT json_object('request_id',i.id,'status','cancelled','reason','AGENT_HOST_ONLY')
                    FROM inbox_items i WHERE i.id=json_extract(r.result_json,'$.request_id'))
                  WHERE r.op LIKE 'agents.%' AND r.status='done' AND EXISTS (
                    SELECT 1 FROM inbox_items i WHERE i.id=json_extract(r.result_json,'$.request_id')
                    AND i.peer_id=r.peer_id AND i.operation=r.op AND i.idempotency_key=r.key
                    AND json_extract(i.payload_json,'$.reason')='AGENT_HOST_ONLY')""")
    db.execute("""UPDATE peer_outgoing SET status='cancelled',
                  result_json=json_object('request_id',request_id,'status','cancelled','reason','AGENT_HOST_ONLY')
                  WHERE status='awaiting_approval' AND operation LIKE 'agents.%'""")
    db.execute("""UPDATE remote_workspace_approvals SET status='cancelled',resolved_at=?,
                  payload_json=json_set(payload_json,'$.reason','AGENT_HOST_ONLY')
                  WHERE status='pending'""", (stamp,))
    db.execute("""UPDATE remote_session_members SET left_at=?
                  WHERE member_kind IN ('remote_agent','remote_provider') AND left_at IS NULL""", (stamp,))
    # Old clients could select an existing name. Never assign an ambiguous conversation
    # or a host conversation to a peer based on a name or a single sent message.
    db.execute("""WITH creators AS (
                   SELECT p.project_id,json_extract(p.result_json,'$.id') AS instance_id,min(d.peer_id) AS owner
                   FROM plugin_intents p JOIN peers d ON p.consumer_id='peer_'||d.peer_id
                   WHERE p.idempotency_key LIKE 'mobile:instance.create:%'
                   GROUP BY p.project_id,instance_id HAVING count(DISTINCT d.peer_id)=1)
                  UPDATE instances AS i SET chat_peer_id=c.owner FROM creators c
                  JOIN sessions s ON s.source='platform' AND s.project_id=c.project_id
                  WHERE i.id=c.instance_id AND i.session_id=s.id AND i.chat_peer_id IS NULL
                  AND i.purpose='work' AND i.role='main' AND NOT EXISTS (
                    SELECT 1 FROM runs r WHERE r.instance_id=i.id AND r.origin_peer_id IS NOT c.owner)""")
    db.execute("DELETE FROM remote_cache WHERE scope IN ('agents','instances','history','members')")
