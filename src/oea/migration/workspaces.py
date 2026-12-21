"""Offline consolidation of platform and workflow private directories."""

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile

from oea.contracts.errors import require
from oea.migration.shared_files import inspect, schema
from oea.migration.source import file_sha256, offline_source
from oea.migration.state import protect_storage, upgrade_snapshot
from oea.storage.persistence import encode
from oea.workspace.lifecycle import managed_paths
from oea.workspace.paths import resolve_data_dir


def _present(path):
    require(path.is_absolute() and ".." not in path.parts, "WORKSPACE_UNSAFE", "Invalid workspace binding")
    for part in (path, *path.parents):
        require(not part.is_symlink() and not part.is_junction(), "MIGRATION_LINK",
                "Resolve links in private workspaces before migration")
    try:
        path.stat()
    except FileNotFoundError:
        return False
    require(path.is_dir() and not path.is_mount(), "WORKSPACE_CONFLICT", "Expected a private directory, not a file or mount")
    return True


def _files(root):
    """Reject links before copying. Include empty directories and verify each file."""
    result = {}
    for child in root.iterdir():
        require(not child.is_symlink() and not child.is_junction() and not child.is_mount(),
                "MIGRATION_LINK", "Private workspace contains a link or mount")
        if child.is_dir():
            result[child.name] = _files(child)
        else:
            require(child.is_file(), "WORKSPACE_UNSAFE", "Private workspace contains a special file")
            result[child.name] = file_sha256(child)
    return result


def _copy(source, target):
    material = _files(source)
    if target.exists():
        # A prior process may have finished the rename before committing its binding.
        require(_files(target) == material, "WORKSPACE_CONFLICT",
                "Existing private files differ from the source. Both copies were kept.")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".workspace-") as scratch:
        stage = Path(scratch) / "copy"
        shutil.copytree(source, stage, symlinks=True)
        require(_files(stage) == material and _files(source) == material, "MIGRATION_SOURCE_CHANGED",
                "Private files changed during migration")
        require(not target.exists(), "WORKSPACE_CONFLICT", "Destination appeared during migration")
        stage.rename(target)


def _plan(db, root):
    require(not db.execute("SELECT 1 FROM metadata WHERE key='workspace.move' OR key GLOB 'workspace.delete.*'").fetchone(),
            "WORKSPACE_CLEANUP_PENDING", "Finish pending managed workspace operations first")
    query = """SELECT i.id,i.workspace_json,s.source,
        (s.archived=1 OR json_extract(a.config_json,'$.archived_enabled') IS NOT NULL)
            AND NOT EXISTS(SELECT 1 FROM metadata WHERE key='workspace.defer.'||i.id) AS archived,
        EXISTS(SELECT 1 FROM runs r WHERE r.instance_id=i.id) AS used
        FROM instances i JOIN sessions s ON s.id=i.session_id JOIN agent_definitions a ON a.id=i.agent_id
        WHERE i.removed_at IS NULL AND s.archived!=2 AND s.source IN ('platform','workflow')
        AND (NOT coalesce(json_extract(a.config_json,'$.removed'),0)
             OR json_extract(a.config_json,'$.archived_enabled') IS NOT NULL)"""
    for identity, raw, source, archived, used in db.execute(query):
        binding = json.loads(raw)
        if not binding.get("work_dir") and not used:
            continue  # No storage for an unused instance.
        workflow = source == "workflow"
        work, temp = managed_paths(root, identity, workflow=workflow)
        target, target_temp = (managed_paths(root, identity, workflow=workflow, archived=True)
                               if archived else (work, temp))
        previous = Path(binding["work_dir"]) if binding.get("work_dir") else work
        # Archive moves retain the active path in the binding.
        old = target if previous == work else previous
        exists = _present(old)
        ready = exists if old == target else _present(target)
        if old != target:
            require(not old.is_relative_to(root) and not root.is_relative_to(old),
                    "WORKSPACE_UNSAFE", "Unexpected workspace ownership within the state directory")
        operations = [(old if exists else None, target)]
        if workflow:
            prior = Path(binding["temp_dir"]) if binding.get("temp_dir") else temp
            prior = target_temp if prior == temp else prior
            if prior != target_temp:
                require(prior == previous.parent / "temp" and not prior.is_relative_to(root),
                        "WORKSPACE_UNSAFE", "Unexpected workflow temporary directory")
            operations.append((prior if _present(prior) else None, target_temp))
        if previous == work and ready and (not workflow or operations[1][0] == target_temp) and binding.get("work_dir"):
            continue
        if binding.get("output_dir"):
            output = Path(binding["output_dir"])
            require(output.parent == previous / "outputs" and output.name not in {"", ".", ".."},
                    "WORKSPACE_UNSAFE", "Unexpected private output directory")
            binding["output_dir"] = str(work / "outputs" / output.name)
        binding.update(work_dir=str(work), temp_dir=str(temp) if temp else None)
        yield identity, binding, operations, archived


def migrate_workspaces(data_dir=None, *, backup_dir=None, apply=False):
    root = resolve_data_dir(data_dir)
    require((root / "oea.sqlite").is_file(), "STATE_UNAVAILABLE", "Choose an existing Host directory")
    plan = []

    def report(db, source):
        revision = db.execute("SELECT value FROM metadata WHERE key='schema_revision'").fetchone()
        require(revision and revision[0] == "17",
                "SCHEMA_MISMATCH", "Run upgrade-state before migrating workspaces")
        value = inspect(db, source)
        plan.extend(_plan(db, source))
        if backup_dir:
            backup = Path(backup_dir).expanduser().resolve()
            require(all(old is None or not backup.is_relative_to(old) for _, _, ops, _ in plan for old, _ in ops),
                    "MIGRATION_TARGET_INVALID", "Keep backups outside the private directories being copied")
        configs = sum(db.execute(f"SELECT count(*) FROM {table} WHERE json_extract({column},?) IS NOT NULL",
                                 (key,)).fetchone()[0] for table, column, key in (
            ("projects", "workspace_json", "$.work"), ("agent_definitions", "config_json", "$.workspace.work"),
            ("instances", "config_json", "$.workspace.work")))
        value.update(changed=bool(plan or configs), configurations=configs, instances=len(plan),
                     copied=sum(src is not None and src != dst for _, _, ops, _ in plan for src, dst in ops[:1]),
                     rebuilt=sum(ops[0][0] is None and not ops[0][1].exists() for _, _, ops, _ in plan),
                     archived=sum(bool(row[3]) for row in plan))
        return value

    def convert(db, source, details):
        originals = set()
        for _, _, operations, _ in plan:
            for old, target in operations:
                if old is None:
                    target.mkdir(parents=True, exist_ok=True)
                elif old != target:
                    _copy(old, target)
                    originals.add(old)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if originals:
                # Retained originals are private backups, never live writable bindings.
                details["protected_storage_roots"] = protect_storage(db, *sorted(originals))
            db.execute("UPDATE projects SET workspace_json=json_remove(workspace_json,'$.work'),revision=revision+1 "
                       "WHERE json_extract(workspace_json,'$.work') IS NOT NULL")
            db.execute("UPDATE agent_definitions SET config_json=json_remove(config_json,'$.workspace.work'),"
                       "revision=revision+1 WHERE json_extract(config_json,'$.workspace.work') IS NOT NULL")
            db.execute("UPDATE instances SET config_json=json_remove(config_json,'$.workspace.work') "
                       "WHERE json_extract(config_json,'$.workspace.work') IS NOT NULL")
            db.executemany("UPDATE instances SET workspace_json=? WHERE id=?",
                           [(encode(binding), identity) for identity, binding, _, _ in plan])
            prior = db.execute("SELECT value FROM metadata WHERE key='protected_storage_exceptions'").fetchone()
            if prior:
                exceptions = json.loads(prior[0])
                for identity, *_ in plan:
                    exceptions.pop(identity, None)
                db.execute("UPDATE metadata SET value=? WHERE key='protected_storage_exceptions'", (encode(exceptions),))
            require(not db.execute("PRAGMA foreign_key_check").fetchone(), "STATE_INTEGRITY", "Invalid state references")

    if not apply:
        with offline_source(root) as check, closing(sqlite3.connect(
                (root / "oea.sqlite").as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            result = report(db, root)
            check()
            return result
    return upgrade_snapshot(root, in_place=True, backup_dir=backup_dir, apply=True,
                            reporter=report, converter=convert, schema=schema)
