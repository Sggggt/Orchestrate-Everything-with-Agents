"""Offline workflow-domain conversion; accepted legacy executions are never replayed."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from oea.contracts.configuration import PROTOCOL_VERSION
from oea.contracts.errors import require
from oea.migration.source import file_sha256
from oea.migration.state import upgrade_snapshot
from oea.storage.persistence import encode


def schema():
    text = Path(__file__).parents[1].joinpath("storage/schema-v6.sql").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def inspect(db, source):
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    version = metadata.get("protocol_version")
    if version == "4.0":
        from oea.migration.managers import _report
        return {**_report(db, source), "format_version": "6.0", "schema_revision": "11"}
    require(version in {"5.0", "6.0"}, "MIGRATION_REQUIRED", "Convert earlier state to protocol five first")
    expected = schema()[1] if version == "6.0" else hashlib.sha256(Path(__file__).with_name("schema-v5.sql").read_text(encoding="utf-8").encode()).hexdigest()
    previous_schema = hashlib.sha256(Path(__file__).with_name("schema-v6-r10.sql").read_text(encoding="utf-8").encode()).hexdigest()
    require(metadata.get("schema_sha256") in ({expected, previous_schema} if version == "6.0" else {expected}), "SCHEMA_MISMATCH", "State schema is not a recognized migration source")
    require(not db.execute("PRAGMA foreign_key_check").fetchall() and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
            "STATE_INTEGRITY", "Source state needs integrity review")
    from oea.migration.structure import execution_repairs
    repairs = execution_repairs(db, protocol=version)
    return {"format_version": "6.0", "source_protocol": version, "schema_revision": "11", "source_schema_revision": metadata.get("schema_revision"), "changed": version != "6.0" or metadata.get("schema_revision") != "11" or bool(repairs),
            "schema_changed": version != "6.0" or metadata.get("schema_revision") != "11", "applied": False, "ready_for_apply": True,
            "source_sha256": file_sha256(source / "oea.sqlite"), "history_policy": "retain_original",
            "budget_policy": "unchanged", "execution_tables_repaired": repairs}


def rebuild(db, reference, table):
    temporary = table + "__workflow_upgrade"
    statement = reference.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]
    objects = {row[0]: row[1] for row in db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name=? AND type IN ('index','trigger') AND sql IS NOT NULL", (table,))}
    objects.update({row[0]: row[1] for row in reference.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name=? AND type='index' AND sql IS NOT NULL", (table,))})
    db.execute(statement.replace("CREATE TABLE " + table, "CREATE TABLE " + temporary, 1))
    names = ",".join('"' + row[1] + '"' for row in db.execute('PRAGMA table_info("' + table + '")'))
    db.execute(f'INSERT INTO "{temporary}" (rowid,{names}) SELECT rowid,{names} FROM "{table}"')
    db.execute(f'DROP TABLE "{table}"')
    db.execute(f'ALTER TABLE "{temporary}" RENAME TO "{table}"')
    for statement in objects.values():
        db.execute(statement)


def convert(db, source, report, *, incomplete=False):
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("PRAGMA legacy_alter_table=ON")
    db.execute("BEGIN IMMEDIATE")
    try:
        if report["source_protocol"] == "4.0":
            from oea.migration.managers import _convert
            _convert(db, source, report)
        if report["source_protocol"] == "6.0":
            from oea.migration.structure import repair_execution_tables
            report["execution_tables_repaired"] = repair_execution_tables(db, protocol="6.0")
            if report.get("source_schema_revision") != "11":
                with closing(sqlite3.connect(":memory:")) as reference:
                    reference.executescript(schema()[0])
                    for table in ("instances", "runs", "workflow_runs", "run_resumptions"):
                        rebuild(db, reference, table)
                    for name, statement in reference.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name='input_requests' AND sql IS NOT NULL ORDER BY type DESC"):
                        db.execute(statement)
                backfill_human(db)
                db.execute("UPDATE metadata SET value='11' WHERE key='schema_revision'")
            db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else schema()[1],))
            db.execute("COMMIT")
            return
        with closing(sqlite3.connect(":memory:")) as reference:
            reference.executescript(schema()[0])
            for table in ("sessions", "events", "imported_history", "instances", "runs", "workflow_runs", "run_resumptions"):
                rebuild(db, reference, table)
            db.execute(reference.execute("SELECT sql FROM sqlite_master WHERE name='workflow_handoffs'").fetchone()[0])
            for name, statement in reference.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name='input_requests' AND sql IS NOT NULL ORDER BY type DESC"):
                db.execute(statement)
        report["workflow_instances"] = 0
        report["mixed_instances"] = []
        instances = db.execute("SELECT DISTINCT instance_id FROM runs WHERE workflow_run_id IS NOT NULL").fetchall()
        for (identity,) in instances:
            owners = db.execute("SELECT DISTINCT workflow_run_id FROM runs WHERE instance_id=?", (identity,)).fetchall()
            if len(owners) != 1 or owners[0][0] is None:
                report["mixed_instances"].append(identity)
                continue
            workflow = owners[0][0]
            nodes = db.execute("SELECT DISTINCT node_id FROM workflow_steps WHERE workflow_run_id=? AND json_extract(ref_json,'$.instance_id')=? "
                "UNION SELECT DISTINCT s.node_id FROM workflow_map_members m JOIN workflow_steps s ON s.id=m.step_id WHERE s.workflow_run_id=? AND m.instance_id=?",
                (workflow, identity, workflow, identity)).fetchall()
            if len(nodes) == 1:
                db.execute("UPDATE instances SET purpose='workflow',workflow_run_id=?,workflow_node_id=?,node_owner_id=? WHERE id=?", (workflow, nodes[0][0], identity, identity))
                report["workflow_instances"] += 1
        report["legacy_workflows"] = []
        for row in db.execute("SELECT id,graph_json FROM workflows").fetchall():
            graph = json.loads(row[1])
            if any(node.get("config", {}).get("role") == "manager" for node in graph.get("nodes", ())):
                db.execute("UPDATE workflows SET state='archived' WHERE id=? AND state='active'", (row[0],))
                report["legacy_workflows"].append(row[0])
                continue
            for node in graph.get("nodes", ()):
                node.get("config", {}).pop("role", None)
            graph["format_version"] = 2
            db.execute("UPDATE workflows SET graph_json=? WHERE id=?", (encode(graph), row[0]))
        report["workflow_review"] = [row[0] for row in db.execute("SELECT id FROM workflow_runs WHERE state IN ('accepted','running','waiting','needs_review')")]
        for table, where in (("workflow_runs", ""), ("runs", "workflow_run_id IS NOT NULL AND ")):
            for row in db.execute("SELECT id,state,error_json,execution_version FROM " + table + " WHERE " + where + "state IN ('accepted','running','waiting','needs_review')").fetchall():
                fault = encode({"code": "WORKFLOW_SCOPE_MIGRATED", "safe_message": "The original workflow graph and receipts are retained. Review its execution-domain transition before continuing; do not replay accepted actions.",
                    "details": {"previous_state": row[1], "previous_error": json.loads(row[2]) if row[2] else None, "execution_version": row[3]}})
                db.execute("UPDATE " + table + " SET state='needs_review',error_json=?,handled_at=NULL WHERE id=?", (fault, row[0]))
        report["program_review"] = []
        for row in db.execute("SELECT id,config_json,state FROM runs WHERE workflow_run_id IS NULL AND execution_version='5.0'").fetchall():
            execution = json.loads(row[1]).get("execution", {})
            if execution.get("program") or execution.get("graph", "default") != "default":
                report["program_review"].append(row[0])
                if row[2] in {"accepted", "running", "waiting"}:
                    db.execute("UPDATE runs SET state='needs_review',error_json=? WHERE id=?", (encode({"code": "PROGRAM_PROTOCOL_REVIEW", "safe_message": "Verify the original program or code graph and checkpoint format against the current SDK before continuing."}), row[0]))
            else:
                db.execute("UPDATE runs SET execution_version=? WHERE id=?", (PROTOCOL_VERSION, row[0]))
        db.execute("UPDATE metadata SET value=? WHERE key='protocol_version'", (PROTOCOL_VERSION,))
        backfill_human(db)
        db.execute("UPDATE metadata SET value='11' WHERE key='schema_revision'")
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", ("migration-incomplete" if incomplete else schema()[1],))
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "MIGRATION_REFERENCE_INVALID", "Converted references are invalid")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    finally:
        db.execute("PRAGMA legacy_alter_table=OFF")
        db.execute("PRAGMA foreign_keys=ON")


def upgrade_workflows(data_dir=None, *, target=None, apply=False, in_place=False, backup_dir=None):
    return upgrade_snapshot(data_dir, target=target, apply=apply, in_place=in_place, backup_dir=backup_dir,
                            reporter=inspect, converter=convert, schema=schema)


def backfill_human(db):
    """Only retained client provenance can establish prior human participation."""
    db.execute("UPDATE instances SET human_participated=1 WHERE purpose='work' AND id IN (SELECT d.instance_id FROM deliveries d JOIN messages m ON m.id=d.message_id WHERE json_extract(m.source_json,'$.kind')='user' UNION SELECT r.instance_id FROM runs r JOIN events e ON e.run_id=r.id WHERE r.parent_run_id IS NULL AND r.workflow_run_id IS NULL AND e.kind='run.accepted' AND json_extract(e.data_json,'$.operation.user_initiated')=1)")
    db.execute("UPDATE workflow_runs SET human_participated=1 WHERE id IN (SELECT json_extract(data_json,'$.workflow_run_id') FROM events WHERE kind='workflow.accepted' AND json_extract(data_json,'$.operation.user_initiated')=1)")
