"""Offline environment-policy upgrade; old execution grants remain explicit."""

import json

from oea.contracts.errors import require
from oea.migration.context import schema
from oea.migration.source import file_sha256
from oea.migration.state import upgrade_snapshot
from oea.storage.persistence import encode


def workspace(value, *, inherit_network=False):
    value = dict(value or {})
    value.pop("work", None)
    for key, default in (("read_scope", "configured"), ("environment_mode", "isolated"), ("network", "deny")):
        if value.get(key) is None and not (key == "network" and inherit_network and value.get("inherit_project", True)):
            value[key] = default
    value.setdefault("denied_directories", [])
    return value


def definition(value, *, inherit_network=False):
    value = dict(value)
    value["workspace"] = workspace(value.get("workspace"), inherit_network=inherit_network)
    return value


def declaration(value):
    return definition(value, inherit_network=True)


def inspect(db, source):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if metadata.get("schema_revision") != "15":
        from oea.migration.context import inspect as previous
        return {**previous(db, source), "schema_revision": "15", "source_schema_revision": metadata.get("schema_revision"),
                "changed": True, "schema_changed": True, "environment_policy": "retain_explicit_legacy_grants"}
    require(metadata.get("protocol_version") == "8.0" and metadata.get("schema_sha256") == schema()[1],
            "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "STATE_INTEGRITY", "Source state needs integrity review")
    return {"format_version": "8.0", "source_protocol": "8.0", "schema_revision": "15", "changed": False,
            "schema_changed": False, "ready_for_apply": True, "applied": False,
            "source_sha256": file_sha256(source / "oea.sqlite"), "history_policy": "retain_original", "budget_policy": "unchanged"}


def convert(db, source, report, *, incomplete=False):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if metadata.get("schema_revision") != "14":
        from oea.migration.context import convert as previous
        previous(db, source, report)
    db.execute("BEGIN IMMEDIATE")
    try:
        for table, column, transform in (("projects", "workspace_json", workspace),
                ("agent_definitions", "config_json", declaration), ("instances", "config_json", declaration),
                ("runs", "config_json", definition), ("application_bindings", "grant_json", definition)):
            condition = " WHERE model_role!='manager' OR execution_version='8.0'" if table == "runs" else ""
            for rowid, saved in db.execute(f"SELECT rowid,{column} FROM {table}" + condition).fetchall():
                original = json.loads(saved)
                normalized = transform(original)
                if normalized != original:
                    db.execute(f"UPDATE {table} SET {column}=? WHERE rowid=?", (encode(normalized), rowid))
        db.execute("UPDATE metadata SET value='15' WHERE key='schema_revision'")
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else schema()[1],))
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "MIGRATION_REFERENCE_INVALID", "Converted references are invalid")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def upgrade_environment(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    return upgrade_snapshot(data_dir, target=target, apply=apply, in_place=in_place, backup_dir=backup_dir,
                            reporter=inspect, converter=convert, schema=schema)
