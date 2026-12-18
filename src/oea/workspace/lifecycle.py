"""Move managed instance directories and retire them after the owning commit."""

import asyncio
import json
import logging
import os
import re
import shutil
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, one, rows


logger = logging.getLogger(__name__)
_MOVE = "workspace.move"
_DELETE = "workspace.delete."
_DEFER = "workspace.defer."
_BUSY = "('accepted','running','waiting','needs_review')"


def _directory(root, parts):
    """Only internal identities may address an exact managed directory."""
    require((len(parts) == 2 and parts[0] in ("workspaces", "workflow-workspaces"))
            or (len(parts) == 3 and parts[0] == "archive" and parts[1] in ("workspaces", "workflow-workspaces"))
            or (len(parts) == 4 and parts[0] == "application-workspaces"),
            "WORKSPACE_UNSAFE", "Unknown managed directory layout")
    path = root
    for part in parts:
        reserved = os.path.isreserved(part) if hasattr(os.path, "isreserved") else Path(part).is_reserved()
        require(re.fullmatch(r"[a-zA-Z0-9_-]+", part) and not reserved,
                "WORKSPACE_UNSAFE", "Invalid workspace identity")
        path = path / part
        require(not path.is_symlink() and not path.is_junction() and not path.is_mount(),
                "WORKSPACE_UNSAFE", "A managed directory cannot be a link or mount")
    return path


def managed_paths(root, instance_id, *, workflow=False, archived=False):
    parts = ["workflow-workspaces" if workflow else "workspaces", instance_id]
    if archived:
        parts.insert(0, "archive")
    directory = _directory(root, parts)
    if workflow:
        from oea.workspace.paths import safe_child
        return safe_child(directory, "work"), safe_child(directory, "temp")
    return directory, None


def _rename(root, source, target):
    before, after = _directory(root, source), _directory(root, target)
    if not before.exists():
        return
    require(before.is_dir() and not after.exists(), "WORKSPACE_CONFLICT",
            "Both workspace locations exist or the source is not a directory")
    after.parent.mkdir(parents=True, exist_ok=True)
    before.rename(after)


def _rollback(db, root):
    record = one(db, "SELECT value FROM metadata WHERE key=?", (_MOVE,))
    if record:
        for source, target in reversed(json.loads(record["value"])):
            _rename(root, target, source)
        db.execute("DELETE FROM metadata WHERE key=?", (_MOVE,))


def _managed(row, root):
    workflow = row["source"] == "workflow"
    parts = ["workflow-workspaces" if workflow else "workspaces", row["id"]]
    bound = row["work_dir"]
    if bound:
        expected = root.joinpath(*parts)
        if Path(bound) != (expected / "work" if workflow else expected):
            return None
    return parts


def _instances(db, kind, identity):
    field = {"project": "i.project_id", "session": "i.session_id", "agent": "i.agent_id", "instance": "i.id"}[kind]
    busy = (f"EXISTS(SELECT 1 FROM runs r WHERE r.instance_id=i.id AND r.state IN {_BUSY})"
            if kind == "session" else "0")
    return rows(db, f"SELECT i.id,i.removed_at,s.source,s.archived,i.active_run_id,{busy} AS busy,"
                "json_extract(i.workspace_json,'$.work_dir') AS work_dir,"
                "json_extract(a.config_json,'$.archived_enabled') IS NOT NULL AS agent_archived "
                "FROM instances i JOIN sessions s ON s.id=i.session_id JOIN agent_definitions a ON a.id=i.agent_id "
                f"WHERE {field}=? AND s.source IN ('platform','workflow')", (identity,))


def pending(db, kind, identity):
    field = {"session": "i.session_id", "agent": "i.agent_id", "instance": "i.id"}[kind]
    return one(db, "SELECT r.id,r.state,s.source FROM instances i JOIN sessions s ON s.id=i.session_id "
               "JOIN runs r ON r.instance_id=i.id LEFT JOIN workflow_runs w ON w.id=r.root_workflow_run_id "
               f"WHERE {field}=? AND (r.state IN {_BUSY} OR w.state IN {_BUSY} OR i.active_run_id=r.id) LIMIT 1",
               (identity,))


class WorkspaceLifecycle:
    def __init__(self, host):
        self.host = host
        self.root = host.root
        self.deferred = set()

    def move(self, db, kind, identity, archived, write):
        """Run on the single store writer. Journal only renames, never copy trees."""
        moves, deferred, touched = [], set(), set()
        try:
            _rollback(db, self.root)
            for row in _instances(db, kind, identity):
                parts = _managed(row, self.root)
                if parts is None or row["removed_at"] is not None:
                    continue
                touched.add(row["id"])
                if not archived and (row["agent_archived"] if kind == "session" else row["archived"]):
                    continue
                if archived and kind == "session" and (row["active_run_id"] or row["busy"]):
                    deferred.add(row["id"])
                    continue
                archive = ["archive", *parts]
                source, target = (parts, archive) if archived else (archive, parts)
                if _directory(self.root, source).exists():
                    require(not _directory(self.root, target).exists(), "WORKSPACE_CONFLICT",
                            "The destination already contains a workspace")
                    moves.append((source, target))
            if moves:
                db.execute("INSERT INTO metadata VALUES(?,?)", (_MOVE, encode(moves)))
            try:
                with db:
                    for source, target in moves:
                        _rename(self.root, source, target)
                    result = write()
                    if moves:
                        db.execute("DELETE FROM metadata WHERE key=?", (_MOVE,))
                    self._defer(db, touched, deferred)
            except BaseException:
                _rollback(db, self.root)
                raise
        except OSError as error:
            raise RuntimeFault("WORKSPACE_BUSY", "Close files in the workspace and retry the move") from error
        self.deferred.difference_update(touched)
        self.deferred.update(deferred)
        return result

    def _defer(self, db, touched, deferred):
        for identity in (touched & self.deferred) - deferred:
            db.execute("DELETE FROM metadata WHERE key=?", (_DEFER + identity,))
        for identity in deferred - self.deferred:
            db.execute("INSERT INTO metadata VALUES(?, '1')", (_DEFER + identity,))

    def settle(self, db, identity):
        if pending(db, "instance", identity):
            return
        existing = _instances(db, "instance", identity)
        if existing and existing[0]["archived"] == 1 and existing[0]["removed_at"] is None:
            self.move(db, "instance", identity, True, lambda: None)
        else:
            self._defer(db, {identity}, set())
            self.deferred.discard(identity)

    def retire(self, db, kind, identity, *, request=None):
        """Persist only exact owned relative names in the same transaction as deletion."""
        directories = []
        for row in _instances(db, kind, identity):
            parts = _managed(row, self.root)
            if parts:
                directories.extend((parts, ["archive", *parts]))
            if row["id"] in self.deferred:
                db.execute("DELETE FROM metadata WHERE key=?", (_DEFER + row["id"],))
        if kind == "project":
            for item in rows(db, "SELECT c.app_id,c.binding_id,c.id FROM application_conversations c "
                             "JOIN sessions s ON s.id=c.session_id WHERE s.project_id=? AND s.source='application'", (identity,)):
                directories.append(["application-workspaces", item["app_id"], item["binding_id"], item["id"]])
        if directories:
            db.execute("INSERT INTO metadata VALUES(?,?)", (_DELETE + kind + ":" + (request or identity), encode(directories)))

    async def purge(self, kind, identity):
        key = _DELETE + kind + ":" + identity
        record = await self.host.store.call(lambda db: one(db, "SELECT value FROM metadata WHERE key=?", (key,)))
        if record:
            await self._remove(key, record["value"])

    async def _remove(self, key, value):
        def remove():
            for parts in json.loads(value):
                path = _directory(self.root, parts)
                try:
                    shutil.rmtree(path)
                except FileNotFoundError:
                    if path.exists():
                        raise
        try:
            await asyncio.to_thread(remove)
        except (OSError, RuntimeFault) as error:
            raise RuntimeFault("WORKSPACE_CLEANUP_PENDING", "Deletion recorded. Check managed paths and retry cleanup",
                               details={"cause": getattr(error, "code", type(error).__name__)}) from error
        await self.host.store.call(lambda db: db.execute("DELETE FROM metadata WHERE key=?", (key,)), transaction=True)

    async def recover(self):
        def load(db):
            _rollback(db, self.root)
            self.deferred.update(row["key"][len(_DEFER):] for row in rows(db, "SELECT key FROM metadata WHERE key GLOB 'workspace.defer.*'"))
            for identity in tuple(self.deferred):
                try:
                    self.settle(db, identity)
                except RuntimeFault as error:
                    logger.warning("Workspace archive is still pending (%s)", error.code)
            return rows(db, "SELECT key,value FROM metadata WHERE key GLOB 'workspace.delete.*'")
        for item in await self.host.store.call(load):
            try:
                await self._remove(item["key"], item["value"])
            except RuntimeFault as error:
                logger.warning("Managed workspace cleanup is still pending (%s)", error.code)
