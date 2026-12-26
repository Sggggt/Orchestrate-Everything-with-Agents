"""Offline upgrade to project sharing, peer identities and durable delivery status."""

from contextlib import closing, contextmanager
import hashlib
from pathlib import Path
import shutil
import sqlite3
import tempfile

from oea.contracts.errors import require
from oea.migration import shared_files
from oea.migration.source import file_sha256
from oea.migration.state import upgrade_snapshot
from oea.migration.workflows import rebuild
from oea.security.files import atomic_write


def schema():
    text = Path(__file__).parents[1].joinpath("storage/schema-v9.sql").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def inspect(db, source):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if metadata.get("protocol_version") != "9.0":
        prior = shared_files.inspect(db, source)
        return {**prior, "format_version": "9.0", "schema_revision": "18", "changed": True,
                "schema_changed": True, "source_schema_revision": metadata.get("schema_revision"),
                "existing_project_visibility": "private", "remembered_phone": (source / "mobile-pair.enc").is_file()}
    require(metadata.get("schema_revision") == "18" and metadata.get("schema_sha256") == schema()[1],
            "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "STATE_INTEGRITY", "Source state needs integrity review")
    return {"format_version": "9.0", "source_protocol": "9.0", "schema_revision": "18",
            "schema_changed": False, "changed": False, "applied": False, "ready_for_apply": True,
            "source_sha256": file_sha256(source / "oea.sqlite"), "history_policy": "retain_original",
            "budget_policy": "unchanged"}


@contextmanager
def _phone_files(db, source):
    """Keep inspection read-only and restore vault files if the database rolls back."""
    path = db.execute("PRAGMA database_list").fetchone()[2]
    names = ("peer.key", "peer-keys.enc")
    if not path:
        with tempfile.TemporaryDirectory(prefix="oea-inspect-pairing-") as temp:
            root = Path(temp)
            for name in (*names, "mobile-pair.enc", "vault.key"):
                if (source / name).exists():
                    shutil.copy(source / name, root / name)
            yield root
        return
    root = Path(path).parent
    saved = {root / name: (root / name).read_bytes() if (root / name).exists() else None for name in names}
    try:
        yield root
    except BaseException:
        for file, data in saved.items():
            if data is None:
                file.unlink(missing_ok=True)
            else:
                atomic_write(file, data)
        raise
    (root / "mobile-pair.enc").unlink()


def convert(db, source, report, *, incomplete=False):
    if report["source_schema_revision"] != "17":
        shared_files.convert(db, source, report)
    script, checksum = schema()
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("PRAGMA legacy_alter_table=ON")
    db.execute("BEGIN IMMEDIATE")
    try:
        with closing(sqlite3.connect(":memory:")) as reference:
            reference.executescript(script)
            for table in ("runs", "workflow_runs", "participant_deliveries"):
                rebuild(db, reference, table)
        for statement in script[script.index("ALTER TABLE projects ADD COLUMN visibility"):].split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute("UPDATE projects SET visibility='private'")
        for table in ("runs", "workflow_runs"):
            db.execute(f"UPDATE {table} SET execution_version='9.0' WHERE execution_version='8.0'")
        db.executemany("UPDATE metadata SET value=? WHERE key=?", [
            ("9.0", "protocol_version"), ("18", "schema_revision"),
            ("migration-incomplete" if incomplete else checksum, "schema_sha256")])
        if report["remembered_phone"]:
            from oea.peer.store import migrate_mobile
            with _phone_files(db, source) as root:
                migrate_mobile(root, db)
                _commit(db)
        else:
            _commit(db)
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.execute("PRAGMA legacy_alter_table=OFF")
        db.execute("PRAGMA foreign_keys=ON")


def _commit(db):
    require(not db.execute("PRAGMA foreign_key_check").fetchall() and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
            "MIGRATION_REFERENCE_INVALID", "Converted state needs integrity review")
    db.execute("COMMIT")


def upgrade_peers(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    return upgrade_snapshot(data_dir, target=target, apply=apply, in_place=in_place, backup_dir=backup_dir,
                            reporter=inspect, converter=convert, schema=schema)
