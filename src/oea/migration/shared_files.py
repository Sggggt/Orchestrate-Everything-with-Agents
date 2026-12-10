"""Offline additive managed-file evidence upgrade; execution facts stay intact."""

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
    if metadata.get("schema_revision") != "16":
        from oea.migration.environment import inspect as previous
        return {**previous(db, source), "schema_revision": "16", "changed": True, "schema_changed": True}
    require(metadata.get("protocol_version") == "8.0" and metadata.get("schema_sha256") == schema()[1],
            "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "STATE_INTEGRITY", "Source state needs integrity review")
    return {"format_version":"8.0", "source_protocol":"8.0", "schema_revision":"16", "changed":False,
            "schema_changed":False, "ready_for_apply":True, "applied":False,
            "source_sha256":file_sha256(source / "oea.sqlite"), "history_policy":"retain_original", "budget_policy":"unchanged"}


def convert(db, source, report, *, incomplete=False):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if metadata.get("schema_revision") != "15":
        from oea.migration.environment import convert as previous
        previous(db, source, report)
    db.execute("BEGIN IMMEDIATE")
    try:
        statements = schema()[0].split("CREATE TABLE workspace_file_events", 1)[1]
        for statement in ("CREATE TABLE workspace_file_events" + statements).split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute("UPDATE metadata SET value='16' WHERE key='schema_revision'")
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else schema()[1],))
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "MIGRATION_REFERENCE_INVALID", "Converted references are invalid")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def upgrade_shared_files(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    return upgrade_snapshot(data_dir, target=target, apply=apply, in_place=in_place, backup_dir=backup_dir,
                            reporter=inspect, converter=convert, schema=schema)
