"""Offline role conversion to protocol five; original configurations stay archived."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3

from oea.contracts.configuration import AgentDefinition, RunConfiguration
from oea.contracts.errors import require
from oea.migration.box import hold_imported_work
from oea.migration.settings import inspect_v4, rename_configurations
from oea.migration.source import file_sha256, inventory_files, offline_source, verify_files
from oea.migration.structure import execution_repairs, repair_execution_tables
from oea.security.lock import WorkspaceLock
from oea.storage.persistence import encode, new_id, now_ms
from oea.workspace.paths import external_path, require_local_state, resolve_data_dir


def schema():
    script = Path(__file__).parents[1].joinpath("storage/schema-v5.sql").read_text(encoding="utf-8")
    return script, hashlib.sha256(script.encode()).hexdigest()


def configuration(value):
    value = dict(value)
    if value.get("manager") is not None:
        manager = dict(value["manager"])
        execution = manager.pop("execution", None) or value.get("execution", {})
        manager.setdefault("budget", execution.get("budget", {}))
        for field in ("tools", "skills", "workspace"):
            manager.pop(field, None)
        value["manager"] = manager
    return value


def _commands(source):
    stopped = {}
    for path in (source / "commands").glob("*/session.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        identity = record["run_id"]
        stopped[identity] = stopped.get(identity, True) and record.get("process_stopped") is True
    return stopped


def _artifacts(db, source, files):
    material = {item["relative_path"]: item for item in files}
    for row in db.execute("SELECT id,path,bytes,sha256 FROM artifacts"):
        path = Path(row[1]).resolve()
        require(path.is_relative_to(source / "artifacts"), "MIGRATION_ARTIFACT_INVALID", "Artifact is outside managed storage")
        item = material.get(path.relative_to(source).as_posix())
        require(item and item["bytes"] == row[2] and item["sha256"] == row[3], "MIGRATION_ARTIFACT_INVALID", "Artifact bytes differ from the original receipt")


def _convert(db, source, report):
    original_counts = {table: db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
        for table in ("agent_definitions", "instances", "runs", "workflow_runs", "messages", "actions", "usage", "budgets", "artifacts")}
    migration = new_id("migration")
    session_sources = dict(db.execute("SELECT id,source FROM sessions"))
    db.execute("ALTER TABLE imported_history ADD COLUMN source TEXT NOT NULL DEFAULT 'platform' CHECK(source IN ('platform','application'))")
    db.execute("UPDATE imported_history SET source='application' WHERE session_id IN (SELECT id FROM sessions WHERE source='application')")
    db.execute("INSERT INTO imported_migrations VALUES(?,?,?,?,?)", (migration, report["source_sha256"], 4, now_ms(), encode({"format_version": "5.0", "configuration_policy": "archive_original"})))
    for table in ("agent_definitions", "instances", "runs"):
        for row in db.execute("SELECT * FROM " + table).fetchall():
            original = dict(row)
            owner = db.execute("SELECT project_id,session_id FROM instances WHERE id=?", (original.get("instance_id"),)).fetchone() if table == "runs" else None
            session_id = original.get("session_id") or (owner[1] if owner else None)
            origin = session_sources.get(session_id, "platform")
            archive_table = table + "_v4"
            raw = encode(original)
            db.execute("INSERT INTO imported_history(migration_id,table_name,row_key,row_json,sha256,project_id,session_id,instance_id,review_state,created_at,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (migration, archive_table, original["id"], raw, hashlib.sha256(raw.encode()).hexdigest(),
                 original.get("project_id") or (owner[0] if owner else None), session_id,
                 original["id"] if table == "instances" else original.get("instance_id"), "history", now_ms(), origin))
            value = configuration(json.loads(original["config_json"]))
            if table != "runs":
                converted = AgentDefinition.model_validate(value).model_dump_json()
            elif original["model_role"] == "main" and "id" in value and "name" in value:
                converted = RunConfiguration.model_validate(value).model_dump_json()
                db.execute("UPDATE runs SET execution_version='5.0' WHERE id=? AND execution_version='4.0'", (original["id"],))
            else:
                continue  # Retired manager snapshots remain original, readable facts.
            db.execute("UPDATE " + table + " SET config_json=? WHERE id=?", (converted, original["id"]))
    report.update(rename_configurations(db), schema_changed=True)
    from oea.plugins.contracts import OFFICIAL
    for identity, specification in OFFICIAL.items():
        plugin = db.execute("SELECT version,revision,manifest_json,official,source FROM plugins WHERE id=?", (identity,)).fetchone()
        if plugin is not None and plugin[3] and plugin[4] == "official:" + identity and plugin[0] != specification["version"]:
            manifest = json.loads(plugin[2])
            manifest["version"] = specification["version"]
            revision = plugin[1] + 1
            db.execute("UPDATE plugins SET version=?,revision=?,manifest_json=?,updated_at=? WHERE id=?", (specification["version"], revision, encode(manifest), now_ms(), identity))
            db.execute("INSERT INTO plugin_versions VALUES(?,?,?,NULL)", (identity, revision, encode(manifest)))
    report["execution_tables_repaired"] = repair_execution_tables(db, protocol="5.0")
    db.execute("ALTER TABLE instances ADD COLUMN purpose TEXT NOT NULL DEFAULT 'work' CHECK(purpose IN ('work','model_probe'))")
    probe_ids = db.execute("SELECT DISTINCT r.instance_id FROM runs r JOIN events e ON e.run_id=r.id WHERE e.kind='run.accepted' AND json_extract(e.data_json,'$.purpose')='model_probe'").fetchall()
    for (identity,) in probe_ids:
        mixed = db.execute("SELECT 1 FROM runs r WHERE r.instance_id=? AND NOT EXISTS(SELECT 1 FROM events e WHERE e.run_id=r.id AND e.kind='run.accepted' AND json_extract(e.data_json,'$.purpose')='model_probe') LIMIT 1", (identity,)).fetchone()
        require(not mixed, "MIGRATION_INSTANCE_PURPOSE_CONFLICT", "A probe identity also owns business work; review it before migration", details={"instance_id": identity})
        db.execute("UPDATE instances SET purpose='model_probe' WHERE id=?", (identity,))
    report["probe_instances"] = db.execute("SELECT COUNT(*) FROM instances WHERE purpose='model_probe'").fetchone()[0]
    duplicates = db.execute("SELECT session_id,agent_id FROM instances WHERE role='manager' AND purpose='work' AND removed_at IS NULL GROUP BY session_id,agent_id HAVING COUNT(*)>1").fetchall()
    require(not duplicates, "MIGRATION_MANAGER_CONFLICT", "Choose one active manager per Agent and session before migration", details={"groups": [list(row) for row in duplicates]})
    db.execute("DROP INDEX instances_identity")
    db.execute("CREATE UNIQUE INDEX instances_identity ON instances(session_id,agent_id,name,role,purpose) WHERE removed_at IS NULL")
    db.execute("CREATE UNIQUE INDEX instances_manager ON instances(session_id,agent_id) WHERE role='manager' AND purpose='work' AND removed_at IS NULL")
    report["continuation_review"] = hold_imported_work(db)
    stopped = _commands(source)
    report["unconfirmed_manager_runs"] = []
    for row in db.execute("SELECT r.id,r.error_json FROM runs r JOIN instances i ON i.id=r.instance_id WHERE i.role='manager' AND r.execution_version!='5.0' AND r.state='needs_review'").fetchall():
        fault = {"code": "MANAGER_ROLE_MIGRATED", "safe_message": "The original business checkpoint is archived. Inspect its receipts and assign necessary business work to an ordinary instance.",
                 "details": {"previous_error": json.loads(row[1]) if row[1] else None}}
        db.execute("UPDATE runs SET error_json=? WHERE id=?", (encode(fault), row[0]))
        if stopped.get(row[0], True):
            # The offline host lock proves the model/context writer is gone;
            # commands additionally need their own persisted stop observation.
            db.execute("UPDATE runs SET stopped_at=COALESCE(stopped_at,?) WHERE id=?", (now_ms(), row[0]))
            db.execute("UPDATE instances SET active_run_id=NULL WHERE active_run_id=?", (row[0],))
        else:
            report["unconfirmed_manager_runs"].append(row[0])
    db.execute("UPDATE workflow_runs SET execution_version='5.0' WHERE execution_version='4.0'")
    for table, count in original_counts.items():
        require(db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0] == count, "MIGRATION_COUNT_MISMATCH", "Migration changed retained domain record counts", details={"table": table})
    report["table_counts"] = original_counts
    report["configuration_archive"] = migration
    db.execute("UPDATE metadata SET value='5.0' WHERE key='protocol_version'")
    db.execute("UPDATE metadata SET value='9' WHERE key='schema_revision'")


def _report(db, source):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    _, checksum = schema()
    if metadata.get("protocol_version") == "5.0":
        require(metadata.get("schema_sha256") == checksum, "SCHEMA_MISMATCH", "State schema differs from this application")
        repairs = execution_repairs(db, protocol="5.0")
        return {"format_version": "5.0", "source_protocol": "5.0", "schema_revision": "9", "changed": bool(repairs), "schema_changed": False,
                "applied": False, "ready_for_apply": True, "execution_tables_repaired": repairs, "history_policy": "unchanged",
                "source_sha256": file_sha256(source / "oea.sqlite")}
    inspect_v4(db)
    require(not db.execute("PRAGMA foreign_key_check").fetchall() and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "STATE_INTEGRITY", "Source state needs integrity review")
    return {"format_version": "5.0", "source_protocol": "4.0", "schema_revision": "9", "changed": True, "schema_changed": True,
            "applied": False, "ready_for_apply": True, "source_sha256": file_sha256(source / "oea.sqlite"),
            "history_policy": "archive_original", "budget_policy": "unchanged", "models_imported": 0,
            "legacy_model_fields_removed": 0, "orphan_credentials_removed": 0}


def _transaction(db, source, report, *, incomplete=False):
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("PRAGMA legacy_alter_table=ON")
    db.execute("BEGIN IMMEDIATE")
    try:
        if report["source_protocol"] == "5.0":
            report["execution_tables_repaired"] = repair_execution_tables(db, protocol="5.0")
        else:
            _convert(db, source, report)
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else schema()[1],))
        require(not db.execute("PRAGMA foreign_key_check").fetchall() and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "MIGRATION_REFERENCE_INVALID", "Converted references are invalid")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    finally:
        db.execute("PRAGMA legacy_alter_table=OFF")
        db.execute("PRAGMA foreign_keys=ON")


def upgrade_roles(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    source = resolve_data_dir(data_dir)
    require((source / "oea.sqlite").is_file(), "STATE_UNAVAILABLE", "Choose an existing state directory")
    selected = backup_dir if in_place else target
    destination = external_path(selected) if selected is not None else None
    require(not (in_place and target is not None) and not (not in_place and backup_dir is not None), "MIGRATION_TARGET_INVALID", "Use --backup-dir with --in-place, otherwise --target")
    if destination is not None:
        require_local_state(destination)
        require(not destination.is_relative_to(source) and not source.is_relative_to(destination), "MIGRATION_TARGET_INVALID", "Choose a directory separate from source")
        if not in_place:
            require(not destination.exists(), "MIGRATION_TARGET_EXISTS", "Choose an absent target directory")
    require(not apply or destination is not None, "MIGRATION_BACKUP_REQUIRED" if in_place else "MIGRATION_TARGET_REQUIRED", "Choose a backup or new target before applying")
    if in_place and not apply:
        return upgrade_roles(source, apply=False)
    if in_place:
        lock = WorkspaceLock(source)
        lock.acquire()
        try:
            with closing(sqlite3.connect(source / "oea.sqlite", isolation_level=None)) as original:
                original.row_factory = sqlite3.Row
                original.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                report = _report(original, source)
                if not report["changed"]:
                    return report
                require(not destination.exists(), "MIGRATION_TARGET_EXISTS", "Choose an absent backup directory")
                files = inventory_files(source)
                _artifacts(original, source, files)
                destination.mkdir(parents=True)
                shutil.copyfile(source / "oea.sqlite", destination / "oea.sqlite")
                require(file_sha256(destination / "oea.sqlite") == report["source_sha256"], "MIGRATION_SOURCE_CHANGED", "Backup database bytes differ from source")
                with closing(sqlite3.connect((destination / "oea.sqlite").as_uri() + "?mode=ro&immutable=1", uri=True)) as backup:
                    require(backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "STATE_INTEGRITY", "Backup integrity verification failed")
                for item in files:
                    relative = Path(item["relative_path"])
                    if len(relative.parts) == 1 and relative.name.startswith("oea.sqlite"):
                        continue
                    copied = destination / relative
                    copied.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / relative, copied)
                    require(file_sha256(copied) == item["sha256"], "MIGRATION_SOURCE_CHANGED", "Backup bytes differ from source")
                _transaction(original, source, report)
                report.update(applied=True, backup_dir=str(destination))
                (destination / "migration-report.json").write_text(encode(report), encoding="utf-8")
                return report
        finally:
            lock.release()
    with offline_source(source) as check, closing(sqlite3.connect((source / "oea.sqlite").as_uri() + "?mode=ro&immutable=1", uri=True)) as original:
        original.row_factory = sqlite3.Row
        report = _report(original, source)
        if not report["changed"]:
            return report
        files = inventory_files(source)
        _artifacts(original, source, files)
        if apply:
            destination.mkdir(parents=True)
        with closing(sqlite3.connect(destination / "oea.sqlite" if apply else ":memory:", isolation_level=None)) as output:
            output.row_factory = sqlite3.Row
            original.backup(output)
            _transaction(output, source, report, incomplete=apply)
            if apply:
                for row in output.execute("SELECT id,path FROM artifacts").fetchall():
                    original_path = Path(row["path"]).resolve()
                    require(original_path.is_relative_to(source / "artifacts"), "MIGRATION_ARTIFACT_INVALID", "Artifact is outside managed storage")
                    output.execute("UPDATE artifacts SET path=? WHERE id=?", (str(destination / original_path.relative_to(source)), row["id"]))
        if apply:
            for item in files:
                relative = Path(item["relative_path"])
                if len(relative.parts) == 1 and relative.name.startswith("oea.sqlite"):
                    continue
                copied = destination / relative
                copied.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / relative, copied)
                require(file_sha256(copied) == item["sha256"], "MIGRATION_SOURCE_CHANGED", "Copied bytes differ from source")
        check()
        verify_files(source, files)
        if apply:
            with closing(sqlite3.connect(destination / "oea.sqlite")) as output, output:
                output.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", (schema()[1],))
            report["applied"] = True
            (destination / "migration-report.json").write_text(encode(report), encoding="utf-8")
        return report
