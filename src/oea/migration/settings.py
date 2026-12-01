"""Offline protocol-four schema and settings migration (global plugins/MCP, skill scope)."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from oea.contracts.errors import require
from oea.security.lock import WorkspaceLock
from oea.migration.structure import execution_repairs, repair_execution_tables
from oea.workspace.paths import external_path, resolve_data_dir


PRE_GLOBAL_CAPABILITIES_SCHEMA = "9bb961adcaa838e826106ecb4783e55a7a9103d6b2f13733db9eb40995aba1b7"
PRE_DIRECTED_WORK_SCHEMA = "40507adf37cc87f425d66fa187ba0ea22858bf9c5b6fea487a89f2457556eb4a"
LEGACY_ACCESS_KEY = "expose_to_codex"
ACCESS_KEY = "expose_to_controller"


def current_schema_v4() -> tuple[str, str]:
    script = Path(__file__).parents[1].joinpath("storage/schema-v4.sql").read_text(encoding="utf-8")
    return script, hashlib.sha256(script.encode("utf-8")).hexdigest()


def configuration(value):
    """Normalize retired MCP keys without changing historical receipts or grants."""
    converted = dict(value)
    converted.pop("project_id", None)
    if LEGACY_ACCESS_KEY in converted:
        require(ACCESS_KEY not in converted or converted[ACCESS_KEY] == converted[LEGACY_ACCESS_KEY],
                "MIGRATION_FIELD_CONFLICT", "MCP access settings disagree; inspect the original configuration")
        converted[ACCESS_KEY] = converted.pop(LEGACY_ACCESS_KEY)
    return converted


def _table_columns(db, table: str) -> set[str]:
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})").fetchall()}


def pending(db):
    return db.execute(
        "SELECT id,config_json FROM mcp_servers WHERE "
        "json_type(config_json, '$.expose_to_codex') IS NOT NULL "
        "OR json_type(config_json, '$.project_id') IS NOT NULL"
    ).fetchall()


def _pending_plugin_skills(db):
    if not _table_columns(db, "plugins"):
        return []
    return db.execute(
        "SELECT id,config_json FROM skills WHERE project_id IS NOT NULL AND ("
        "(json_type(config_json, '$.plugin_owner') = 'text' AND json_extract(config_json, '$.plugin_owner') != '') "
        "OR id IN (SELECT target_id FROM plugin_components WHERE kind='skill'))"
    ).fetchall()


def _prepare_mcp(db):
    from oea.mcp.upstream import MCPServer
    values = []
    for identity, raw in pending(db):
        value = configuration(json.loads(raw))
        MCPServer.model_validate(value)
        values.append((json.dumps(value, ensure_ascii=False, separators=(",", ":")), identity))
    return values


def _prepare_skills(db):
    from oea.skills.service import SkillSource
    values = []
    for identity, raw in _pending_plugin_skills(db):
        value = dict(json.loads(raw))
        value["project_id"] = None
        SkillSource.model_validate(value)
        values.append((json.dumps(value, ensure_ascii=False, separators=(",", ":")), identity))
    return values


def rename_configurations(db):
    """Normalize MCP configs and rebuild global mcp_servers / plugins tables inside an open transaction."""
    mcp_updates = _prepare_mcp(db)
    skill_updates = _prepare_skills(db)

    if mcp_updates:
        db.executemany("UPDATE mcp_servers SET config_json=? WHERE id=?", mcp_updates)
    if skill_updates:
        db.executemany("UPDATE skills SET project_id=NULL,config_json=? WHERE id=?", skill_updates)

    schema_changed = False
    if "notify_only" not in _table_columns(db, "messages"):
        db.execute("ALTER TABLE messages ADD COLUMN notify_only INTEGER NOT NULL DEFAULT 1 CHECK(notify_only IN (0,1))")
        schema_changed = True
    if "project_id" in _table_columns(db, "mcp_servers"):
        db.execute("CREATE TABLE mcp_servers__v7(id TEXT PRIMARY KEY,config_json TEXT NOT NULL,revision INTEGER NOT NULL,updated_at INTEGER NOT NULL)")
        db.execute("INSERT INTO mcp_servers__v7(id,config_json,revision,updated_at) SELECT id,config_json,revision,updated_at FROM mcp_servers")
        db.execute("DROP TABLE mcp_servers")
        db.execute("ALTER TABLE mcp_servers__v7 RENAME TO mcp_servers")
        schema_changed = True

    if "project_id" in _table_columns(db, "plugins"):
        db.execute("CREATE TABLE plugins__v7(id TEXT PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,revision INTEGER NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,removed INTEGER NOT NULL DEFAULT 0,official INTEGER NOT NULL DEFAULT 0,source TEXT NOT NULL,manifest_json TEXT NOT NULL,package_path TEXT,updated_at INTEGER NOT NULL)")
        db.execute("INSERT INTO plugins__v7(id,name,version,revision,enabled,removed,official,source,manifest_json,package_path,updated_at) SELECT id,name,version,revision,enabled,removed,official,source,manifest_json,package_path,updated_at FROM plugins")
        db.execute("DROP TABLE plugins")
        db.execute("ALTER TABLE plugins__v7 RENAME TO plugins")
        schema_changed = True

    if _table_columns(db, "plugin_intents"):
        rows_to_move = db.execute(
            "SELECT project_id,consumer_id,idempotency_key,input_hash,result_json,created_at "
            "FROM plugin_intents WHERE project_id!='' AND idempotency_key LIKE 'plugin-%'"
        ).fetchall()
        for row in rows_to_move:
            existing = db.execute(
                "SELECT input_hash,result_json FROM plugin_intents WHERE project_id='' AND consumer_id=? AND idempotency_key=?",
                (row[1], row[2]),
            ).fetchone()
            require(existing is None or tuple(existing) == (row[3], row[4]),
                    "MIGRATION_INTENT_CONFLICT", "Project plugin receipts conflict in global scope; original records are retained")
            db.execute(
                "INSERT OR IGNORE INTO plugin_intents VALUES('',?,?,?,?,?)",
                (row[1], row[2], row[3], row[4], row[5]),
            )
            db.execute(
                "DELETE FROM plugin_intents WHERE project_id=? AND consumer_id=? AND idempotency_key=?",
                (row[0], row[1], row[2]),
            )

    return {"mcp_settings_renamed": len(mcp_updates), "plugin_skills_globalized": len(skill_updates), "schema_changed": schema_changed}


def inspect_v4(db) -> dict:
    _, current_hash = current_schema_v4()
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    require(metadata.get("protocol_version") == "4.0", "SCHEMA_MISMATCH", "Settings migration requires protocol-four state")
    installed_hash = metadata.get("schema_sha256")
    require(installed_hash in {current_hash, PRE_GLOBAL_CAPABILITIES_SCHEMA, PRE_DIRECTED_WORK_SCHEMA}, "SCHEMA_MISMATCH",
            "State schema is not recognized for protocol-four migration")
    mcp_updates = _prepare_mcp(db)
    skill_updates = _prepare_skills(db)
    schema_changed = installed_hash != current_hash or "project_id" in _table_columns(db, "mcp_servers") or "project_id" in _table_columns(db, "plugins") or "notify_only" not in _table_columns(db, "messages")
    execution_tables = execution_repairs(db)
    return {
        "schema_changed": schema_changed,
        "mcp_settings_renamed": len(mcp_updates),
        "plugin_skills_globalized": len(skill_updates),
        "execution_tables_repaired": execution_tables,
        "changed": bool(schema_changed or mcp_updates or skill_updates or execution_tables),
        "current_hash": current_hash,
    }


def migrate_settings(data_dir=None, *, apply=False, backup_dir=None):
    """Hold exclusive host ownership and back up SQLite before an atomic in-place v4 migration."""
    source = resolve_data_dir(data_dir)
    database = source / "oea.sqlite"
    require(database.is_file(), "STATE_UNAVAILABLE", "Choose an existing state directory")
    backup = external_path(backup_dir) if backup_dir is not None else None
    lock = WorkspaceLock(source)
    lock.acquire()
    try:
        with closing(sqlite3.connect(database, isolation_level=None)) as db:
            plan = inspect_v4(db)
            report = {
                "format_version": "4.0",
                "schema_revision": "8" if plan["schema_changed"] else dict(db.execute("SELECT key,value FROM metadata")).get("schema_revision", "8"),
                "schema_changed": plan["schema_changed"],
                "changed": plan["changed"],
                "applied": False,
                "mcp_settings_renamed": plan["mcp_settings_renamed"],
                "plugin_skills_globalized": plan["plugin_skills_globalized"],
                "execution_tables_repaired": plan["execution_tables_repaired"],
                "ready_for_apply": True,
                "history_policy": "unchanged",
                "revision_policy": "unchanged",
            }
            if not plan["changed"]:
                return report
            if backup is not None:
                require(not backup.exists() and not backup.is_relative_to(source) and not source.is_relative_to(backup),
                        "MIGRATION_TARGET_INVALID", "Choose a new backup directory separate from the state")
            require(not apply or backup is not None, "MIGRATION_BACKUP_REQUIRED", "Choose --backup-dir before applying in-place migration")
            if not apply:
                return report
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            require(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "STATE_INTEGRITY", "Inspect the source database before migration")
            backup.mkdir(parents=True)
            with closing(sqlite3.connect(backup / "oea.sqlite")) as copy:
                db.backup(copy)
                require(copy.execute("PRAGMA quick_check").fetchone()[0] == "ok", "STATE_INTEGRITY", "Settings backup verification failed")
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("PRAGMA legacy_alter_table=ON")
            try:
                db.execute("BEGIN IMMEDIATE")
                try:
                    rename_configurations(db)
                    repair_execution_tables(db)
                    if plan["schema_changed"]:
                        db.execute("UPDATE metadata SET value='8' WHERE key='schema_revision'")
                        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", (plan["current_hash"],))
                    require(not db.execute("PRAGMA foreign_key_check").fetchall() and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
                            "MIGRATION_REFERENCE_INVALID", "Migrated database failed integrity checks")
                    db.execute("COMMIT")
                except BaseException:
                    db.execute("ROLLBACK")
                    raise
            finally:
                db.execute("PRAGMA legacy_alter_table=OFF")
                db.execute("PRAGMA foreign_keys=ON")
            report.update(applied=True, backup_dir=str(backup))
            (backup / "migration-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            return report
    finally:
        lock.release()
