"""Offline registered-identity conversion and visible historical chat membership."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from oea.collaboration.external_agents import ExternalAgents, product_identity
from oea.contracts.errors import require
from oea.migration.source import file_sha256
from oea.migration.state import upgrade_snapshot
from oea.storage.persistence import encode, new_id, one, rows


def schema():
    text = Path(__file__).parents[1].joinpath("storage/schema-v8.sql").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def inspect(db, source):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if metadata.get("protocol_version") != "8.0":
        from oea.migration.participants import inspect as previous
        return {**previous(db, source), "format_version": "8.0", "schema_revision": "13", "changed": True, "schema_changed": True}
    require(metadata.get("schema_sha256") == schema()[1] and metadata.get("schema_revision") == "13",
            "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "STATE_INTEGRITY", "Source state needs integrity review")
    return {"format_version": "8.0", "source_protocol": "8.0", "schema_revision": "13", "changed": False, "schema_changed": False,
            "ready_for_apply": True, "applied": False, "source_sha256": file_sha256(source / "oea.sqlite"), "history_policy": "retain_original", "budget_policy": "unchanged"}


def backfill(db):
    products, groups = {}, {}

    def account(name, consumer):
        key, product = product_identity(name, consumer)
        if key not in products:
            products[key] = ExternalAgents.create(db, key, product)
        record = products[key]
        if consumer:
            db.execute("INSERT OR IGNORE INTO external_account_aliases VALUES(?,?)", (consumer, record["registration_no"]))
        return record

    old = rows(db, "SELECT * FROM external_members ORDER BY position")
    old_consumers = {(row["session_id"], row["consumer_id"]) for row in old}
    for row in old:
        record = account(row["name"], row["consumer_id"])
        group = groups.setdefault((row["session_id"], record["registration_no"]), {"account": record, "old": [], "history": [], "new_history": False})
        group["old"].append(row)
        db.execute("UPDATE external_members SET registration_no=?,is_alias=1 WHERE id=?", (record["registration_no"], row["id"]))
    history = rows(db, "SELECT m.id,m.project_id,m.session_id,m.created_at,m.source_json FROM messages m JOIN boards b ON b.id=m.board_id JOIN sessions s ON s.id=m.session_id "
                       "WHERE b.scope='session' AND s.source='platform' AND json_extract(m.source_json,'$.kind') IN ('external','leader') ORDER BY m.position")
    for message in history:
        origin = json.loads(message["source_json"])
        record = account(origin.get("name"), origin.get("consumer_id"))
        group = groups.setdefault((message["session_id"], record["registration_no"]), {"account": record, "old": [], "history": [], "new_history": False})
        group["history"].append(message)
        group["new_history"] |= (message["session_id"], origin.get("consumer_id")) not in old_consumers
        origin.update(registration_no=record["registration_no"], product=record["product"])
        db.execute("UPDATE messages SET source_json=? WHERE id=?", (encode(origin), message["id"]))
    for (session, number), group in groups.items():
        account_record, previous, history = group["account"], group["old"], group["history"]
        joined = min([row["joined_at"] for row in previous] + [row["created_at"] for row in history])
        left = max(row["left_at"] for row in previous) if previous and not group["new_history"] and all(row["left_at"] is not None for row in previous) else None
        project = previous[0]["project_id"] if previous else history[0]["project_id"]
        db.execute("INSERT INTO external_members(id,project_id,session_id,consumer_id,name,joined_at,left_at,registration_no) VALUES(?,?,?,?,?,?,?,?)",
                   (new_id("member"), project, session, new_id("identity"), account_record["name"], joined, left, number))
    # Retain the original consumer selector while giving registered identities a
    # stable reply route across reconnects and subsequent conversations.
    db.execute("UPDATE input_requests SET recipient_registration_no=(SELECT registration_no FROM external_account_aliases x WHERE x.consumer_id=input_requests.recipient_consumer_id) "
               "WHERE mode='agent' AND session_id IN (SELECT id FROM sessions WHERE source!='application')")
    return {"registered_accounts": len(products), "historical_members": len(groups), "historical_sources": len(history)}


def convert(db, source, report, *, incomplete=False):
    if report["source_protocol"] != "7.0":
        from oea.migration.participants import convert as previous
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
            for table in ("external_accounts", "external_account_logins", "external_account_aliases", "external_account_intents"):
                for (statement,) in reference.execute("SELECT sql FROM sqlite_master WHERE tbl_name=? AND sql IS NOT NULL ORDER BY type DESC", (table,)):
                    db.execute(statement)
        db.execute("ALTER TABLE external_members ADD COLUMN registration_no INTEGER REFERENCES external_accounts(registration_no)")
        db.execute("ALTER TABLE external_members ADD COLUMN is_alias INTEGER NOT NULL DEFAULT 0 CHECK(is_alias IN (0,1))")
        db.execute("ALTER TABLE input_requests ADD COLUMN recipient_registration_no INTEGER REFERENCES external_accounts(registration_no)")
        report.update(backfill(db))
        db.execute("CREATE UNIQUE INDEX external_members_account ON external_members(session_id,registration_no) WHERE is_alias=0")
        for table in ("runs", "workflow_runs"):
            db.execute(f"UPDATE {table} SET execution_version='8.0' WHERE execution_version='7.0'")
        db.execute("UPDATE metadata SET value='8.0' WHERE key='protocol_version'")
        db.execute("UPDATE metadata SET value='13' WHERE key='schema_revision'")
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else schema()[1],))
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "MIGRATION_REFERENCE_INVALID", "Converted references are invalid")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    finally:
        db.execute("PRAGMA legacy_alter_table=OFF")
        db.execute("PRAGMA foreign_keys=ON")


def upgrade_external_accounts(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    return upgrade_snapshot(data_dir, target=target, apply=apply, in_place=in_place, backup_dir=backup_dir,
                            reporter=inspect, converter=convert, schema=schema)
