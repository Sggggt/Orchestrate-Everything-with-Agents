"""Offline repair of execution tables inherited from older schema transitions."""

from contextlib import closing
from pathlib import Path
import sqlite3

from oea.contracts.errors import require


TABLES = ("runs", "workflow_runs")


def reference(protocol="4.0", *, schema_revision=None):
    db = sqlite3.connect(":memory:")
    if protocol == "3.0":
        # The API Box conversion rebuilds protocol-three execution tables before stamping four.
        script = "storage/schema-v4.sql"
    elif protocol == "6.0" and schema_revision == "10":
        script = "migration/schema-v6-r10.sql"
    elif protocol == "5.0":
        script = "migration/schema-v5.sql"
    else:
        require(protocol in {"4.0", "6.0", "7.0", "8.0", "9.0"}, "SCHEMA_MISMATCH", "Unknown execution schema")
        script = f"storage/schema-v{protocol.split('.')[0]}.sql"
    db.executescript(Path(__file__).parents[1].joinpath(script).read_text(encoding="utf-8"))
    return db


def columns(db, table):
    return [tuple(row) for row in db.execute(f'PRAGMA table_info("{table}")')]


def execution_repairs(db, *, protocol=None):
    """Recognize the known missing handling field and protocol-three defaults."""
    repairs = []
    if protocol is None:
        protocol = dict(db.execute("SELECT key,value FROM metadata")).get("protocol_version", "4.0")
    with closing(reference(protocol, schema_revision=dict(db.execute("SELECT key,value FROM metadata")).get("schema_revision"))) as expected:
        for table in TABLES:
            actual, target = columns(db, table), columns(expected, table)
            if actual == target:
                continue
            saved = {row[1]: row for row in actual}
            wanted = {row[1]: row for row in target}
            valid = bool(actual) and not (saved.keys() - wanted.keys())
            for name, row in wanted.items():
                prior = saved.get(name)
                if prior is None:
                    valid = valid and name == "handled_at"
                else:
                    valid = valid and prior[1:4] == row[1:4] and prior[5] == row[5]
                    valid = valid and (prior[4] == row[4] or name == "execution_version" and prior[4] in {"'3.0'", "'4.0'", "'5.0'", "'6.0'", "'7.0'"})
            require(valid, "SCHEMA_MISMATCH", "Execution table has an unrecognized structure; retain the original state",
                    details={"table": table})
            repairs.append(table)
    return repairs


def repair_execution_tables(db, *, protocol=None):
    """Rebuild inside the caller's offline transaction, preserving rowids and facts."""
    if protocol is None:
        protocol = dict(db.execute("SELECT key,value FROM metadata")).get("protocol_version", "4.0")
    repairs = execution_repairs(db, protocol=protocol)
    with closing(reference(protocol, schema_revision=dict(db.execute("SELECT key,value FROM metadata")).get("schema_revision"))) as expected:
        for table in repairs:
            temporary = table + "__oea_upgrade"
            statement = expected.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]
            objects = {row[0]: row[1] for row in db.execute(
                "SELECT name,sql FROM sqlite_master WHERE tbl_name=? AND type IN ('index','trigger') AND sql IS NOT NULL", (table,))}
            for name, sql in expected.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name=? AND type='index' AND sql IS NOT NULL", (table,)):
                objects.setdefault(name, sql)
            db.execute(statement.replace("CREATE TABLE " + table, "CREATE TABLE " + temporary, 1))
            names = ",".join('"' + row[1] + '"' for row in columns(db, table))
            db.execute(f'INSERT INTO "{temporary}" (rowid,{names}) SELECT rowid,{names} FROM "{table}"')
            db.execute(f'DROP TABLE "{table}"')
            db.execute(f'ALTER TABLE "{temporary}" RENAME TO "{table}"')
            for sql in objects.values():
                db.execute(sql)
    require(not execution_repairs(db, protocol=protocol), "SCHEMA_MISMATCH", "Execution table repair did not reach the declared structure")
    return repairs
