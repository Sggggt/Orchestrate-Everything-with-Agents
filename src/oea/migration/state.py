"""Shared offline snapshot, backup and verified-copy boundary for state upgrades."""

from contextlib import closing
import sqlite3
import shutil
from pathlib import Path

from oea.contracts.errors import require
from oea.migration.source import file_sha256, inventory_files, offline_source, verify_files
from oea.security.lock import WorkspaceLock
from oea.storage.persistence import encode
from oea.workspace.paths import external_path, require_local_state, resolve_data_dir

def _artifacts(db, source, files):
    material = {item["relative_path"]: item for item in files}
    for row in db.execute("SELECT id,path,bytes,sha256 FROM artifacts"):
        path = Path(row[1]).resolve()
        require(path.is_relative_to(source / "artifacts"), "MIGRATION_ARTIFACT_INVALID", "Artifact is outside managed storage")
        item = material.get(path.relative_to(source).as_posix())
        require(item and item["bytes"] == row[2] and item["sha256"] == row[3], "MIGRATION_ARTIFACT_INVALID", "Artifact bytes differ from the original receipt")


def upgrade_snapshot(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None, reporter, converter, schema):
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
        return upgrade_snapshot(source, apply=False, reporter=reporter, converter=converter, schema=schema)
    if in_place:
        lock = WorkspaceLock(source)
        lock.acquire()
        try:
            with closing(sqlite3.connect(source / "oea.sqlite", isolation_level=None)) as original:
                original.row_factory = sqlite3.Row
                original.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                report = reporter(original, source)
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
                converter(original, source, report)
                report.update(applied=True, backup_dir=str(destination))
                (destination / "migration-report.json").write_text(encode(report), encoding="utf-8")
                return report
        finally:
            lock.release()
    with offline_source(source) as check, closing(sqlite3.connect((source / "oea.sqlite").as_uri() + "?mode=ro&immutable=1", uri=True)) as original:
        original.row_factory = sqlite3.Row
        report = reporter(original, source)
        if not report["changed"]:
            return report
        files = inventory_files(source)
        _artifacts(original, source, files)
        if apply:
            destination.mkdir(parents=True)
        with closing(sqlite3.connect(destination / "oea.sqlite" if apply else ":memory:", isolation_level=None)) as output:
            output.row_factory = sqlite3.Row
            original.backup(output)
            converter(output, source, report, incomplete=apply)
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
