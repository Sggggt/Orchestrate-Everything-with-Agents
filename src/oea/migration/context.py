"""Offline input-notification reader state upgrade; execution facts stay intact."""

import hashlib
from pathlib import Path

from oea.contracts.errors import require
from oea.migration.source import file_sha256
from oea.migration.state import upgrade_snapshot


def schema():
    text = Path(__file__).parents[1].joinpath("storage/schema-v8.sql").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def inspect(db, source):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    current = metadata.get("protocol_version") == "8.0" and metadata.get("schema_revision") == "14"
    if not current:
        from oea.migration.external_accounts import inspect as previous
        return {**previous(db, source), "format_version": "8.0", "schema_revision": "14",
                "source_schema_revision": metadata.get("schema_revision"), "changed": True, "schema_changed": True}
    require(metadata.get("schema_sha256") == schema()[1], "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "STATE_INTEGRITY", "Source state needs integrity review")
    return {"format_version": "8.0", "source_protocol": "8.0", "schema_revision": "14", "changed": False,
            "schema_changed": False, "ready_for_apply": True, "applied": False,
            "source_sha256": file_sha256(source / "oea.sqlite"), "history_policy": "retain_original", "budget_policy": "unchanged"}


def convert(db, source, report, *, incomplete=False):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if metadata.get("protocol_version") != "8.0":
        from oea.migration.external_accounts import convert as previous
        previous(db, source, report)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("CREATE TABLE input_request_reads(consumer_id TEXT NOT NULL,request_id TEXT NOT NULL REFERENCES input_requests(id),read_at INTEGER NOT NULL,PRIMARY KEY(consumer_id,request_id))")
        db.execute("CREATE INDEX input_request_reads_request ON input_request_reads(request_id)")
        db.execute("UPDATE metadata SET value='14' WHERE key='schema_revision'")
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else schema()[1],))
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "MIGRATION_REFERENCE_INVALID", "Converted references are invalid")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def upgrade_context(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    return upgrade_snapshot(data_dir, target=target, apply=apply, in_place=in_place, backup_dir=backup_dir,
                            reporter=inspect, converter=convert, schema=schema)
