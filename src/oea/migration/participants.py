"""Offline external chat membership upgrade, retaining original work and receipts."""

from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3

from oea.contracts.errors import require
from oea.migration.source import file_sha256
from oea.migration.state import upgrade_snapshot


def schema():
    text = Path(__file__).parents[1].joinpath("storage/schema-v7.sql").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def inspect(db, source):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    version = metadata.get("protocol_version")
    if version != "7.0":
        from oea.migration.workflows import inspect as previous
        return {**previous(db, source), "format_version": "7.0", "schema_revision": "12", "changed": True, "schema_changed": True}
    require(metadata.get("schema_sha256") == schema()[1] and metadata.get("schema_revision") == "12",
            "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "STATE_INTEGRITY", "Source state needs integrity review")
    return {"format_version": "7.0", "source_protocol": version, "schema_revision": "12", "changed": False,
            "schema_changed": False, "applied": False, "ready_for_apply": True,
            "source_sha256": file_sha256(source / "oea.sqlite"), "history_policy": "retain_original", "budget_policy": "unchanged"}


def convert(db, source, report, *, incomplete=False):
    if report["source_protocol"] != "6.0" or report.get("source_schema_revision") != "11":
        from oea.migration.workflows import convert as previous
        previous(db, source, report)
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("PRAGMA legacy_alter_table=ON")
    db.execute("BEGIN IMMEDIATE")
    try:
        from oea.migration.workflows import rebuild
        with closing(sqlite3.connect(":memory:")) as reference:
            reference.executescript(schema()[0])
            for table in ("runs", "workflow_runs"):
                rebuild(db, reference, table)
            for table in ("external_members", "participant_deliveries"):
                for (statement,) in reference.execute("SELECT sql FROM sqlite_master WHERE tbl_name=? AND sql IS NOT NULL ORDER BY type DESC", (table,)):
                    db.execute(statement)
        for table, column in (("messages", "source_json"), ("runs", "input_source_json"), ("input_requests", "responder_json")):
            db.execute(f"UPDATE {table} SET {column}=json_set({column},'$.kind','external') WHERE json_extract({column},'$.kind')='leader'")
        for table in ("runs", "workflow_runs"):
            db.execute(f"UPDATE {table} SET execution_version='7.0' WHERE execution_version='6.0'")
        db.execute("UPDATE metadata SET value='7.0' WHERE key='protocol_version'")
        db.execute("UPDATE metadata SET value='12' WHERE key='schema_revision'")
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else schema()[1],))
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "MIGRATION_REFERENCE_INVALID", "Converted references are invalid")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    finally:
        db.execute("PRAGMA legacy_alter_table=OFF")
        db.execute("PRAGMA foreign_keys=ON")


def upgrade_participants(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    return upgrade_snapshot(data_dir, target=target, apply=apply, in_place=in_place, backup_dir=backup_dir,
                            reporter=inspect, converter=convert, schema=schema)
