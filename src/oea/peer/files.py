"""Project-host file tools use the existing native worker and scoped revision checks."""

import asyncio
import base64
import difflib
import json
import mimetypes
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, event, new_id, now_ms, one
from oea.workspace.changes import text_page
from oea.workspace.media import image_type
from oea.workspace.patches import patch_bytes
from oea.workspace.paths import safe_child


class RemoteFiles:
    def __init__(self, workspace, peer_id, request, environment):
        self.workspace, self.peer_id, self.request, self.env = workspace, peer_id, request, environment
        self.host = workspace.host

    @staticmethod
    def eligible(environment, path):
        return False

    async def publish(self, run_id, path, name, *, validate_image=False):
        require(name and Path(name).name == name and name not in {".", ".."}, "ARTIFACT_INVALID", "Use a file name")
        identity = new_id("artifact")
        root = self.host.root / "artifacts"
        root.mkdir(exist_ok=True)
        destination = safe_child(root, identity)
        pid = self.request["project_id"]
        try:
            size, sha = await self.env.copy_to(path, destination, max_bytes=50*1024*1024)
            media = mimetypes.guess_type(name)[0] or "application/octet-stream"
            if validate_image:
                media, verified = await asyncio.to_thread(image_type, destination)
                require(verified == sha, "ARTIFACT_CHANGED", "Image changed")
            info = {"id": identity, "name": name, "project_id": pid, "bytes": size, "sha256": sha, "media_type": media}
            def write(db):
                link, _, _, _ = self.workspace.validate(db, self.peer_id, self.request)
                session = link["local_session_id"]
                # copy_to rejects oversized or incomplete transfers before publication.
                capture = {"peer_id": self.peer_id, "agent_id": self.request["agent_id"],
                           "remote_run_id": self.request["run_id"], "provider_name": link["display_name"],
                           "truncated": False, "observed_bytes": size}
                db.execute("""INSERT INTO artifacts(id,project_id,name,path,sha256,bytes,media_type,created_at,session_id,origin,capture_json)
                              VALUES(?,?,?,?,?,?,?,?,?,'import',?)""", (identity, pid, name, str(destination), sha, size,
                              media, now_ms(), session, encode(capture)))
                event(db, "artifact.published", project_id=pid, session_id=session, data=info)
            await self.host.store.call(write, transaction=True)
        except (RuntimeFault, OSError, ValueError):
            destination.unlink(missing_ok=True)
            raise
        return info

    async def edit(self, request, environment, writes):
        args = request["arguments"]
        op, paths = args["operation"], environment.paths
        if op in {"open", "read"} and "path" in args:
            path = paths.resolve(args["path"])
            snapshot = await self.host.file_changes.snapshot(environment, path)
            data = base64.b64decode(snapshot["before_content"] or "")
            value = {"path": str(path), "baseline": snapshot["after"],
                     **text_page(data, args.get("offset", 0), min(65536, args.get("limit", 32768)))}
            if op == "read":
                require(snapshot["after"]["exists"], "NOT_FOUND", "File unavailable")
                return value
            identity = new_id("draft")
            draft = {"path": str(path), "base": data.decode(), "text": data.decode(), "baseline": snapshot["after"]}
            await self.save(request, identity, draft)
            return dict(value, draft_id=identity)
        identity = args.get("draft_id") or args.get("event_id")
        draft = await self.load(request, identity)
        path = paths.resolve(draft["path"], write=op in {"write", "commit", "undo"})
        if op in {"read", "diff", "event"}:
            value = draft["text"] if args.get("view") != "base" else draft["base"]
            if op == "diff" or args.get("view") == "diff":
                value = "".join(difflib.unified_diff(draft["base"].splitlines(True), draft["text"].splitlines(True)))
            return text_page(value.encode(), args.get("offset", 0), min(65536, args.get("limit", 32768)))
        if op == "discard":
            await self.save(request, identity, None)
            return {"discarded": True}
        if op == "write":
            draft["text"] = args["content"] if "content" in args else patch_bytes(
                {"operation": "update", "hunks": args["hunks"]}, draft["text"].encode()).decode()
            await self.save(request, identity, draft)
            return {"draft_id": identity, "bytes": len(draft["text"].encode())}
        target = {"path": str(path), "operation": "update" if draft["baseline"]["exists"] else "add",
                  "replacement": draft["text"], "content": draft["text"]}
        if draft.get("delete"):
            target = {"path": str(path), "operation": "delete", "expected_sha256": draft["baseline"]["sha256"]}
        async def commit():
            result = await environment.patch(target, baseline=draft["baseline"], collect=True)
            captured = result.pop("_capture")
            require(not result.get("baseline_changed"), "REVISION_CONFLICT", "File changed, review the draft")
            event_id = new_id("change")
            reverse = {"path": str(path), "baseline": captured["after"], "base": draft["text"],
                       "text": draft["base"], "delete": not draft["baseline"]["exists"]}
            await self.save(request, event_id, reverse)
            await self.save(request, identity, None)
            return dict(result, event_id=event_id)
        return await writes.run(path, commit, asynchronous=True)

    async def save(self, request, identity, value):
        def write(db):
            self.workspace.validate(db, self.peer_id, self.request)
            key = (self.peer_id, request["run_id"], identity)
            if value is None:
                db.execute("DELETE FROM peer_receipts WHERE peer_id=? AND op=? AND key=?", key)
            else:
                db.execute("""INSERT OR REPLACE INTO peer_receipts(peer_id,op,key,request_hash,status,result_json,created_at,project_id)
                              VALUES(?,?,?,'','draft',?,?,?)""", (*key, encode(value), now_ms(), self.request["project_id"]))
        await self.host.store.call(write, transaction=True)

    async def load(self, request, identity):
        row = await self.host.store.call(lambda db: one(db, """SELECT result_json FROM peer_receipts
                   WHERE peer_id=? AND op=? AND key=? AND status='draft'""", (self.peer_id, request["run_id"], identity)))
        require(row, "NOT_FOUND", "Draft unavailable")
        return json.loads(row["result_json"])


async def pull(workspace, peer_id, params):
    def read(db):
        workspace.validate(db, peer_id, params)
        row = one(db, """SELECT bytes,sha256,path FROM artifacts WHERE id=? AND project_id=?
                         AND json_extract(capture_json,'$.peer_id')=? AND json_extract(capture_json,'$.agent_id')=?
                         AND json_extract(capture_json,'$.remote_run_id')=?""",
                  (params["artifact_id"], params["project_id"], peer_id, params["agent_id"], params["run_id"]))
        require(row, "NOT_FOUND", "Artifact unavailable")
        return row
    row = await workspace.store.call(read)
    offset = params.get("offset", 0)
    require(type(offset) is int and 0 <= offset <= row["bytes"], "INVALID_REQUEST", "Invalid offset")
    with Path(row["path"]).open("rb") as stream:
        stream.seek(offset)
        data = stream.read(192*1024)
    return {"data": base64.b64encode(data).decode(), "offset": offset, "sha256": row["sha256"],
            "next_offset": offset+len(data) if offset+len(data) < row["bytes"] else None}
