"""Offline addition of user task handling, preserving execution facts."""

PRE_HANDLING_SCHEMA = '6e2d834852d8d215408789d4d1966337b806bc96bd9e00dd1e17fe80644ecefa'


def upgrade_handling(db):
    for table in ("runs", "workflow_runs"):
        if "handled_at" not in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN handled_at INTEGER")
    db.execute("CREATE INDEX IF NOT EXISTS usage_attention ON usage(run_id) WHERE state='needs_review'")
