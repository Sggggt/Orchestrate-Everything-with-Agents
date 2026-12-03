"""One definition of user attention, separate from execution and accounting facts."""

# Callers use the runs alias r. The indexed usage lookup also finds incomplete
# accounting on finished work, which execution-state filters alone would omit.
# CASE keeps keyset pagination in row order instead of combining state indexes
# and sorting the entire history before applying LIMIT.
ATTENTION_REASON = """(CASE WHEN r.state='waiting' AND json_extract(r.wait_json,'$.kind')='input' AND json_extract(r.wait_json,'$.mode')='agent' THEN EXISTS
     (SELECT 1 FROM usage u WHERE u.run_id=r.id AND u.state='needs_review')
    WHEN r.state IN ('waiting','failed','needs_review') THEN 1
    WHEN r.state IN ('completed','cancelled') THEN EXISTS
     (SELECT 1 FROM usage u WHERE u.run_id=r.id AND u.state='needs_review') ELSE 0 END)"""
NEEDS_ATTENTION = "(r.handled_at IS NULL AND " + ATTENTION_REASON + ")"


def execution_attention(state, wait):
    return state in {"failed", "needs_review"} or state == "waiting" and not (
        (wait or {}).get("kind") == "input" and (wait or {}).get("mode") == "agent")
