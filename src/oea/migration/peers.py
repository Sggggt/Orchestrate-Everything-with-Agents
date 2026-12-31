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


SCHEMA_18 = "b3a5866e0e4dc2e6cf282ad316398b7c5d4046b8bde18a5d77f08dbb3d8982e8"
SCHEMA_19 = "bc3bdf69d39f4df8bb5d56d573ba1451bea550252b869138a85a9d0572a8f0c6"
SCHEMA_20 = "95f382aebff0c3422869e7e269d866feca2f2b311c1d5e1f27c2df9f09ec3b53"
REVISION_21_START = "ALTER TABLE projects ADD COLUMN agent_access_json"
REVISION_20_START = "ALTER TABLE provider_conversations ADD COLUMN launch_mode"


def schema():
    text = Path(__file__).parents[1].joinpath("storage/schema-v9.sql").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def inspect(db, source):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if metadata.get("protocol_version") != "9.0":
        prior = shared_files.inspect(db, source)
        return {**prior, "format_version": "9.0", "schema_revision": "21", "changed": True,
                "schema_changed": True, "source_schema_revision": metadata.get("schema_revision"),
                "existing_project_visibility": "private", "remembered_phone": (source / "mobile-pair.enc").is_file()}
    revision = metadata.get("schema_revision")
    prior = revision != "21"
    checksums = {"18": SCHEMA_18, "19": SCHEMA_19, "20": SCHEMA_20, "21": schema()[1]}
    require(revision in checksums and metadata.get("schema_sha256") == checksums[revision],
            "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "STATE_INTEGRITY", "Source state needs integrity review")
    review = [dict(provider=p, peer_id=peer, directory=folder) for p, peer, folder in db.execute(
        "SELECT provider, owner_peer_id, managed_dir FROM hosted_provider_projections WHERE local_project_id IS NULL"
        + (" AND workspace_json IS NULL" if not prior else ""))]
    return {"retained_provider_directories": review, "format_version": "9.0", "source_protocol": "9.0", "schema_revision": "21",
            "schema_changed": prior, "changed": prior, "source_schema_revision": metadata["schema_revision"],
            "remembered_phone": False, "applied": False, "ready_for_apply": True,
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
    revision = report["source_schema_revision"]
    existing = revision in ("18", "19", "20")
    if not existing and report["source_schema_revision"] != "17":
        shared_files.convert(db, source, report)
    script, checksum = schema()
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("PRAGMA legacy_alter_table=ON")
    db.execute("BEGIN IMMEDIATE")
    try:
        if revision not in ("19", "20"):
            with closing(sqlite3.connect(":memory:")) as reference:
                reference.executescript(script[:script.index(REVISION_20_START)])
                rebuild(db, reference, "provider_conversations")
                if not existing:
                    for table in ("runs", "workflow_runs", "participant_deliveries"):
                        rebuild(db, reference, table)
        start = {"20": REVISION_21_START, "19": REVISION_20_START, "18": "CREATE TABLE usage_preferences"}.get(
            revision, "ALTER TABLE projects ADD COLUMN visibility")
        for statement in script[script.index(start):].split(";"):
            if statement.strip():
                db.execute(statement)
        from oea.peer.retirement import retire_agent_sharing
        retire_agent_sharing(db)
        db.execute("UPDATE remote_provider_links SET state='unavailable' WHERE workspace_json IS NULL")
        db.execute("""UPDATE remote_session_members SET left_at=unixepoch('subsec')*1000
                      WHERE member_kind='remote_provider' AND left_at IS NULL""")
        if not existing:
            db.execute("UPDATE projects SET visibility='private'")
            for table in ("runs", "workflow_runs"):
                db.execute(f"UPDATE {table} SET execution_version='9.0' WHERE execution_version='8.0'")
        db.executemany("UPDATE metadata SET value=? WHERE key=?", [
            ("9.0", "protocol_version"), ("21", "schema_revision"),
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
