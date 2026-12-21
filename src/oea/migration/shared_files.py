"""Offline additive managed-file and conversation directory upgrade; execution facts stay intact."""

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
    revision = metadata.get("schema_revision")
    if revision not in {"16", "17"}:
        from oea.migration.environment import inspect as previous
        return {**previous(db, source), "schema_revision": "17", "changed": True, "schema_changed": True}
    script, checksum = schema()
    if revision == "16":
        checksum = hashlib.sha256(script.split("ALTER TABLE external_accounts", 1)[0].encode()).hexdigest()
    require(metadata.get("protocol_version") == "8.0" and metadata.get("schema_sha256") == checksum,
            "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "STATE_INTEGRITY", "Source state needs integrity review")
    return {"format_version":"8.0", "source_protocol":"8.0", "schema_revision":"17", "changed":revision != "17",
            "schema_changed":revision != "17", "ready_for_apply":True, "applied":False,
            "source_sha256":file_sha256(source / "oea.sqlite"), "history_policy":"retain_original", "budget_policy":"unchanged"}


def convert(db, source, report, *, incomplete=False):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    revision = metadata.get("schema_revision")
    if revision not in {"15", "16"}:
        from oea.migration.environment import convert as previous
        previous(db, source, report)
    db.execute("BEGIN IMMEDIATE")
    try:
        start = "ALTER TABLE external_accounts" if revision == "16" else "CREATE TABLE workspace_file_events"
        script, checksum = schema()
        for statement in script[script.index(start):].split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute("UPDATE metadata SET value='17' WHERE key='schema_revision'")
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else checksum,))
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "MIGRATION_REFERENCE_INVALID", "Converted references are invalid")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def upgrade_shared_files(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    return upgrade_snapshot(data_dir, target=target, apply=apply, in_place=in_place, backup_dir=backup_dir,
                            reporter=inspect, converter=convert, schema=schema)
