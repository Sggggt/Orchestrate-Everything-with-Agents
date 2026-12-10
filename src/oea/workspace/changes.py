"""Scoped managed-file evidence and private drafts, without directory watchers."""

import asyncio
import base64
import difflib
import hashlib
import json
import os
from functools import wraps
from collections import OrderedDict
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from oea.security.files import atomic_write
from oea.storage.persistence import encode, new_id, now_ms, one, rows
from oea.workspace.file_io import metadata, read_file, same_revision, digest_file, metadata_batch
from oea.workspace.patches import apply_patch, patch_bytes, PATCH_MAX_BYTES


def file_operation(method):
    @wraps(method)
    async def execute(self,*args,**kwargs):
        value = kwargs.get("run_id") or (args[0].get("run_id") if args and isinstance(args[0],dict) else args[0] if args and isinstance(args[0],str) else None)
        context = self.host.active.get(value)
        owner = context.instance["id"] if context else None
        self.busy += 1
        try:
            return await method(self,*args,**kwargs)
        finally:
            self.busy -= 1
            if owner in self.retired_instances:
                self.tracked.discard(owner)
                self.baselines = {identity:record for identity,record in self.baselines.items() if identity[0] != owner}
                for identity in tuple(self.read_cache):
                    if identity[0] == owner:
                        self.read_cache.pop(identity,None)
            self.schedule_gc()
    return execute


class FileResult(dict):
    """Private commit material never becomes part of a model tool result."""
    def __init__(self, value, effects=()):
        super().__init__(value)
        self.file_effects = tuple(effects)


def key(path):
    return os.path.normcase(str(path))


def scope_key(context):
    scope = context.scope
    if scope.source == "application":
        return "application:" + ":".join((scope.app_id, scope.binding_id, scope.conversation_id))
    if scope.source == "workflow":
        from oea.orchestration.ownership import node_identity
        identity = node_identity(context.instance)
        require(identity is not None,"PERMISSION_DENIED","Workflow file evidence requires its persisted node family")
        return "workflow:" + encode(identity)
    return "platform:" + context.instance["project_id"]


def text_page(data, offset=0, limit=8192):
    require(0 <= offset <= len(data), "INVALID_REQUEST", "Use the returned byte cursor")
    end = min(len(data), offset + limit)
    while end > offset:
        try:
            text = data[offset:end].decode("utf-8")
            break
        except UnicodeDecodeError as error:
            require(error.start >= end - offset - 3 and end < len(data), "FILE_NOT_TEXT", "Managed text editing requires UTF-8 text")
            end -= 1
    else:
        text = ""
    return {"text": text, "offset": offset, "offset_unit": "byte", "next_offset": end if end < len(data) else None,
            "bytes": len(data), "truncated": end < len(data)}


class FileChanges:
    def __init__(self, host):
        self.host = host
        self.root = host.root / "file-evidence"
        self.tracked = set()
        self.baselines = {}
        self.garbage = set()
        self.busy = 0
        self.gc_task = None
        self.read_cache = OrderedDict()
        self.material_references = {}
        self.retired_instances = set()

    def schedule_gc(self):
        # This is reference cleanup after actual work, not a watcher or poller.
        if not self.garbage or self.busy or self.host.tools.inflight or self.gc_task is not None and not self.gc_task.done():
            return
        self.gc_task = asyncio.create_task(self.collect())

    async def collect(self):
        if not self.garbage or self.busy or self.host.tools.inflight:
            return
        candidates = tuple(self.garbage)
        def unused(db):
            result = []
            for reference in candidates:
                used = one(db,"SELECT EXISTS(SELECT 1 FROM workspace_file_drafts WHERE base_ref=? OR edit_ref=? UNION ALL "
                    "SELECT 1 FROM workspace_file_reads WHERE base_ref=? UNION ALL SELECT 1 FROM workspace_file_events WHERE before_ref=? OR after_ref=?) AS present",
                    (reference,reference,reference,reference,reference))
                if not used["present"]:
                    result.append(reference)
            return result
        removable = await self.host.store.call(unused)
        if self.busy or self.host.tools.inflight:
            return
        for reference in removable:
            require(len(reference) == 64 and all(c in "0123456789abcdef" for c in reference),"FILE_EVIDENCE_INVALID","Invalid private evidence reference")
            (self.root / reference).unlink(missing_ok=True)
        self.garbage.difference_update(candidates)
        for references in self.material_references.values():
            references.difference_update(removable)

    def retire_project(self, project_id, instances, references):
        self.retired_instances.update(instances)
        self.garbage.update(reference for reference in references if reference)
        self.garbage.update(self.material_references.pop(project_id,set()))
        self.tracked.difference_update(instances)
        self.baselines = {identity:record for identity,record in self.baselines.items() if identity[0] not in instances}
        for identity in tuple(self.read_cache):
            if identity[0] in instances:
                self.read_cache.pop(identity,None)
        self.schedule_gc()

    async def aclose(self):
        if self.gc_task is not None:
            await self.gc_task
        await self.collect()

    async def finish(self, request, result):
        """The file critical section lasts through its original owned receipt."""
        return await self.host.store.call(lambda db:self.host.tools.commit_owned(db,request["action_id"],request["run_id"],result),transaction=True)

    def checkpoint(self, db, instance_id, through, body, previous):
        """Sleep resolved archived reads in the existing summary transaction."""
        from collections import Counter
        if instance_id not in self.tracked:
            return {"references":[],"active":False,"garbage":[]}
        candidates = rows(db,"SELECT f.*,p.folder,(SELECT MAX(position) FROM (SELECT MAX(c.position) AS position FROM conversation c WHERE c.action_id=f.action_id AND c.instance_id=f.instance_id UNION ALL SELECT c.position FROM actions a JOIN conversation c ON c.id=a.operation_key AND c.run_id=a.run_id AND c.instance_id=f.instance_id WHERE a.id=f.action_id)) AS position,"
            "EXISTS(SELECT 1 FROM workspace_file_drafts d WHERE d.instance_id=f.instance_id AND d.path_key=f.path_key AND d.status IN ('ready','conflicted')) AS has_draft "
            "FROM workspace_file_reads f JOIN projects p ON p.id=f.project_id WHERE f.instance_id=? AND "
            "f.active=1",
            (instance_id,))
        normalized = body.replace("\\","/")
        if os.name == "nt":
            normalized = normalized.casefold()
        names = Counter(Path(record["path"]).name.casefold() if os.name == "nt" else Path(record["path"]).name for record in candidates)
        references, garbage = [], []
        for record in candidates:
            path = Path(record["path"])
            forms = [str(path).replace("\\","/")]
            if record["folder"]:
                try:
                    forms.append(str(path.relative_to(Path(record["folder"]))).replace("\\","/"))
                except ValueError:
                    pass
            name = path.name.casefold() if os.name == "nt" else path.name
            if names[name] == 1:
                forms.append(path.name)
            if os.name == "nt":
                forms = [value.casefold() for value in forms]
            referenced = any(value and value in normalized for value in forms)
            active = bool(record["event_id"] or record["has_draft"] or record["position"] is None or record["position"] > through or referenced)
            if active != bool(record["active"]):
                db.execute("UPDATE workspace_file_reads SET active=?,base_ref=CASE WHEN ?=0 THEN NULL ELSE base_ref END WHERE instance_id=? AND path_key=?",(int(active),int(active),instance_id,record["path_key"]))
                if not active and record["base_ref"]:
                    garbage.append(record["base_ref"])
            if active:
                references.append("active-file:" + record["path_key"])
        return {"references":references,"active":bool(references),"garbage":garbage}

    def checkpoint_committed(self, instance_id, state):
        self.garbage.update(state["garbage"])
        self.schedule_gc()
        if state["active"]:
            self.tracked.add(instance_id)
        else:
            self.tracked.discard(instance_id)
        self.baselines = {identity:record for identity,record in self.baselines.items() if identity[0] != instance_id}
        retained = {reference[len("active-file:"):] for reference in state["references"]}
        for identity in tuple(self.read_cache):
            if identity[0] == instance_id and identity[1] not in retained:
                self.read_cache.pop(identity,None)

    async def execute(self, run_id: str, arguments: dict, idempotency_key: str):
        return await self.host.tools.invoke(run_id,"edit_file",arguments,idempotency_key)

    @staticmethod
    def records(db, instance_id, path_key=None):
        statement = ("SELECT f.*,e.position AS event_position,e.source AS event_source,e.instance_id AS writer_instance_id,"
            "e.run_id AS writer_run_id,e.action_id AS writer_action_id,i.agent_id AS writer_agent_id,i.session_id AS writer_session_id,i.workflow_run_id AS writer_workflow_run_id,i.workflow_node_id AS writer_workflow_node_id,i.node_owner_id AS writer_node_owner_id,"
            "(SELECT b.id FROM boards b WHERE b.session_id=i.session_id AND b.scope='session' LIMIT 1) AS reply_board_id "
            "FROM workspace_file_reads f LEFT JOIN workspace_file_events e ON e.id=f.event_id "
            "LEFT JOIN instances i ON i.id=e.instance_id WHERE f.instance_id=? AND f.active=1")
        if path_key is not None:
            statement += " AND f.path_key=?"
        return rows(db,statement,(instance_id,path_key) if path_key is not None else (instance_id,))

    @file_operation
    async def inspect(self, run_id: str, *, cursor: int = 0, limit: int = 32):
        from oea.context.file_facts import FileFacts
        require(cursor >= 0 and 1 <= limit <= 100,"INVALID_REQUEST","Use a valid file-change cursor and limit")
        context = self.context(run_id)
        if not context.definition.workspace.shared_changes or not context.current_definition().workspace.shared_changes or getattr(context,"file_change_enabled",None) is False:
            return {**FileFacts.project(context,(),cursor=cursor,limit=limit),"coverage":"disabled","total":None,"pending_facts":"retained_not_verified"}
        if context.instance["id"] not in self.tracked:
            return FileFacts.project(context,(),cursor=cursor,limit=limit)
        from oea.workspace.environment import ExecutionEnvironment
        paths, settings = await self.host.resolve_workspace(run_id)
        if not settings.shared_changes:
            return {**FileFacts.project(context,(),cursor=cursor,limit=limit),"coverage":"disabled","total":None,"pending_facts":"retained_not_verified"}
        environment = ExecutionEnvironment(paths,settings)
        records = await self.host.store.call(lambda db:self.records(db,context.instance["id"]))
        visible = []
        for record in records:
            try:
                path = paths.resolve(record["path"])
            except RuntimeFault:
                continue
            if self.eligible(environment,path):
                visible.append(record)
        if not visible:
            return FileFacts.project(context,(),cursor=cursor,limit=limit)
        states = await asyncio.to_thread(metadata_batch,paths,[record["path"] for record in visible])
        dirty = []
        for record,state in zip(visible,states):
            current = json.loads(record["current_json"])
            if any(current.get(field) != state.get(field) for field in ("exists","identity","bytes","modified_ns","change_stamp")):
                record["observed_metadata"] = state
                dirty.append(record)
        for record in dirty:
            async def refresh(record=record):
                # A managed writer commits its event before releasing this same
                # short boundary. Reloading here avoids mislabelling that gap.
                latest = await self.host.store.call(lambda db:one(db,"SELECT f.*,e.source AS event_source FROM workspace_file_reads f LEFT JOIN workspace_file_events e ON e.id=f.event_id WHERE f.instance_id=? AND f.path_key=?",(context.instance["id"],record["path_key"])))
                previous = json.loads(latest["current_json"])
                try:
                    if record["observed_metadata"].get("observation_error"):
                        raise RuntimeFault(record["observed_metadata"]["observation_error"],"File metadata is unavailable")
                    if record["observed_metadata"].get("bytes",0) > PATCH_MAX_BYTES:
                        captured = await environment.observe_files({"operation":"file_digest","path":record["path"]}) if settings.sandbox == "native" else await asyncio.to_thread(digest_file,paths,record["path"])
                    else:
                        captured = await self.snapshot(environment,Path(record["path"]))
                except (RuntimeFault,OSError) as error:
                    state = {"exists":None,"identity":None,"sha256":None,"bytes":None,"modified_ns":None,"change_stamp":None,
                             "observation_error":error.code if isinstance(error,RuntimeFault) else "FILE_UNAVAILABLE"}
                    captured = {"before":state,"after":state,"before_content":None,"after_content":None}
                base_ref = latest["base_ref"] if same_revision(previous,json.loads(latest["baseline_json"])) else None
                material = {"before":previous,"after":captured["after"],"before_ref":base_ref,"after_ref":None}
                if base_ref and not same_revision(previous,captured["after"]):
                    saved = await asyncio.to_thread(self.material,captured,(context.instance["project_id"],context.instance["id"]))
                    material["after_ref"] = saved["after_ref"]
                def save(db):
                    event_id = None
                    stamp_changed = previous.get("change_stamp") is not None and material["after"].get("change_stamp") is not None and previous["change_stamp"] != material["after"]["change_stamp"]
                    if not same_revision(previous,material["after"]) or previous.get("observation_error") != material["after"].get("observation_error") or stamp_changed and latest.get("event_source") == "managed":
                        event_id = new_id("file_event")
                        db.execute("INSERT INTO workspace_file_events(id,project_id,scope_key,path_key,path,run_id,kind,source,before_json,after_json,before_ref,after_ref,created_at) VALUES(?,?,?,?,?,?,'observed','metadata',?,?,?,?,?)",
                            (event_id,record["project_id"],record["scope_key"],record["path_key"],record["path"],run_id,encode(previous),encode(material["after"]),material["before_ref"],material["after_ref"],now_ms()))
                    db.execute("UPDATE workspace_file_reads SET current_json=?,event_id=COALESCE(?,event_id) WHERE scope_key=? AND path_key=? AND active=1",
                        (encode(material["after"]),event_id,record["scope_key"],record["path_key"]))
                await self.host.store.call(save,transaction=True)
            await self.host.file_writes.run(Path(record["path"]),refresh,asynchronous=True)
        if dirty:
            updated = await self.host.store.call(lambda db:self.records(db,context.instance["id"]))
            allowed = {record["path_key"] for record in visible}
            visible = [record for record in updated if record["path_key"] in allowed]
        return FileFacts.project(context,visible,cursor=cursor,limit=limit)

    async def messages(self, run_id):
        from oea.context.file_facts import FileFacts
        if run_id not in self.host.active:
            return []
        return FileFacts.messages(await self.inspect(run_id))

    @staticmethod
    def eligible(environment, path):
        if not environment.settings.shared_changes:
            return False
        paths = environment.paths
        if any(path.is_relative_to(root) for root in (paths.work_dir, *((paths.temp_dir,) if paths.temp_dir else ()))):
            return False
        business = (*paths.reference_dirs, *paths.writable_project_dirs, *paths.writable_directories,
                    *((paths.project_dir,) if paths.project_dir else ()))
        return any(path.is_relative_to(root) for root in business)

    def context(self, run_id):
        context = self.host.active.get(run_id)
        require(context is not None, "STALE_RUN", "File evidence requires an active Run")
        return context

    def put(self, encoded, fingerprint, owner=None):
        if encoded is None:
            return None
        if owner is not None:
            require(owner[1] not in self.retired_instances,"OWNER_DELETED","The file-evidence owner was deleted")
            self.material_references.setdefault(owner[0],set()).add(fingerprint)
        target = self.root / fingerprint
        if not target.exists():
            self.root.mkdir(exist_ok=True)
            atomic_write(target, base64.b64decode(encoded))
        return fingerprint

    def bytes(self, reference):
        if reference is None:
            return b""
        require(len(reference) == 64 and all(c in "0123456789abcdef" for c in reference), "FILE_EVIDENCE_INVALID", "File evidence reference is invalid")
        return (self.root / reference).read_bytes()

    def material(self, captured, owner=None):
        before = self.put(captured.get("before_content"), captured["before"].get("sha256"),owner)
        after = before if captured["before"].get("sha256") == captured["after"].get("sha256") else None
        after = self.put(captured.get("after_content"), captured["after"].get("sha256"),owner) or after
        return {"before": captured["before"], "after": captured["after"], "before_ref": before, "after_ref": after, "detail":captured.get("detail",{}), "observed_after":captured.get("observed_after")}

    async def snapshot(self, environment, path):
        if environment.settings.sandbox == "native":
            return await environment.observe_files({"operation":"file_snapshot", "path":str(path), "limit":PATCH_MAX_BYTES})
        return await asyncio.to_thread(read_file, environment.paths, str(path), limit=PATCH_MAX_BYTES)

    async def read_snapshot(self, context, environment, path, *, include_content=False):
        identity = (context.instance["id"],key(path))
        cached = self.read_cache.get(identity)
        if cached:
            state = (await asyncio.to_thread(metadata_batch,environment.paths,[str(path)]))[0]
            if state.get("change_stamp") and all(state.get(field) == cached["state"].get(field) for field in ("exists","identity","bytes","modified_ns","change_stamp")):
                self.read_cache.move_to_end(identity)
                value = {"before":cached["state"],"after":cached["state"],"before_content":base64.b64encode(cached["data"]).decode() if include_content else None,"after_content":None}
                return value,cached["data"]
        captured = await self.snapshot(environment,path)
        data = base64.b64decode(captured["before_content"]) if captured["before_content"] is not None else b""
        self.read_cache[identity] = {"state":captured["after"],"data":data}
        self.read_cache.move_to_end(identity)
        while len(self.read_cache) > 4:
            self.read_cache.popitem(last=False)
        return captured,data

    async def read_change(self, context, previous, current):
        from oea.context.file_facts import FileFacts
        records = await self.host.store.call(lambda db:self.records(db,context.instance["id"],previous["path_key"]))
        record = records[0] if records else {**previous,"event_source":"metadata","event_id":None}
        observed = json.loads(record["current_json"])
        exact = same_revision(observed,current) and observed.get("change_stamp") is not None and observed.get("change_stamp") == current.get("change_stamp")
        if not exact:
            record.update(event_source="metadata",event_id=None)
        record.update(baseline_json=previous["baseline_json"],current_json=encode(current))
        return FileFacts.card(context,record)

    async def baseline(self, context, path, *, include_dormant=False):
        identity = (context.instance["id"], key(path))
        if identity in self.baselines:
            return self.baselines[identity]
        if not include_dormant and context.instance["id"] not in self.tracked:
            return None
        statement = "SELECT * FROM workspace_file_reads WHERE instance_id=? AND path_key=?" + ("" if include_dormant else " AND active=1")
        record = await self.host.store.call(lambda db: one(db,statement,identity))
        if record:
            self.baselines[identity] = record
        return record

    def effect(self, context, request, path, material, kind, **extra):
        return {"project_id":context.instance["project_id"], "instance_id":context.instance["id"],
                "run_id":context.run["id"], "action_id":request["action_id"], "scope_key":scope_key(context),
                "path":str(path), "path_key":key(path), "kind":kind, **material, **extra}

    async def completed_write(self, context, request, path, result, material, *, track=True, draft_update=None):
        """Preserve a proven write separately from a later unowned observation."""
        observed_after = material.get("observed_after")
        changed = observed_after is not None
        draft = None
        if changed:
            result.update(write_completed=True,source_changed_after_write=True,current=observed_after)
            if draft_update is None:
                proposal = None if not material["after"]["exists"] else await asyncio.to_thread(self.bytes,material["after_ref"])
                draft = await asyncio.to_thread(self.draft,context,request,path,material["before"],material["before_ref"],proposal,status="conflicted")
                result["draft_id"] = draft["id"]
            else:
                draft_update = {**draft_update,"status":"conflicted","write_completed":True}
                result["status"] = "conflicted"
        elif draft_update is not None:
            draft_update = {**draft_update,"edit_ref":None}
        event_material = {**material,"after_ref":None}
        if material.get("detail",{}).get("reverse",{}).get("operation") != "add":
            event_material["before_ref"] = None
        effect = self.effect(context,request,path,event_material,"write",track=track,draft=draft,draft_update=draft_update)
        effects = [effect]
        if changed:
            later = {"before":material["after"],"after":observed_after,"before_ref":None,"after_ref":None}
            effects.append(self.effect(context,request,path,later,"observed",track=track))
            result["observed_file_event_id"] = request["action_id"] + ":file:1"
        result["file_event_id"] = request["action_id"] + ":file:0"
        return FileResult(result,effects)

    @file_operation
    async def patch(self, request, environment, writes):
        context = self.context(request["run_id"])
        arguments = request["arguments"]
        path = environment.paths.resolve(arguments["path"], write=True)
        async def write():
            await self.host.authorize(request["run_id"],"apply_patch")
            from oea.workspace.environment import ExecutionEnvironment
            paths, settings = await self.host.resolve_workspace(request["run_id"])
            current = ExecutionEnvironment(paths,settings)
            paths.resolve(str(path),write=True)
            require(self.eligible(current,path),"PERMISSION_DENIED","Shared-file observation was revoked")
            previous = await self.baseline(context, path)
            baseline = json.loads(previous["baseline_json"]) if previous and "expected_sha256" not in arguments else None
            if settings.sandbox == "native":
                result = await current.patch(arguments, baseline=baseline, collect=True)
            else:
                result = await asyncio.to_thread(apply_patch, arguments, paths, baseline=baseline, collect=True)
            material = await asyncio.to_thread(self.material,result.pop("_capture"),(context.instance["project_id"],context.instance["id"]))
            if result.pop("baseline_changed",False):
                draft = await asyncio.to_thread(self.make_conflict_draft,context,request,path,previous,arguments,material)
                material.update(before=baseline,before_ref=previous["base_ref"])
                effect = self.effect(context,request,path,material,"observed",draft=draft)
                value = FileResult({"isError":True,"error":{"code":"FILE_BASELINE_CHANGED","safe_message":"The file changed after this instance's baseline; the original proposal was preserved",
                    "details":{"path":str(path),"draft_id":draft["id"],"baseline":baseline,"current":material["after"],"proposal_action_id":request["action_id"]}},"draft_id":draft["id"],"proposal_status":"not_materialized" if draft["proposal_only"] else "materialized",
                    "proposal_read":{"operation":"read","draft_id":draft["id"],"view":"proposal"}},(effect,))
            else:
                value = await self.completed_write(context,request,path,{**result,"coverage":"managed","environment":current.describe()},material)
            return await self.finish(request,value)
        return await writes.run(path,write,asynchronous=True)

    def make_conflict_draft(self, context, request, path, previous, arguments, material):
        reference = previous["base_ref"] or material["after_ref"]
        baseline = json.loads(previous["baseline_json"]) if previous["base_ref"] else material["after"]
        base = self.bytes(reference)
        proposal_only = False
        try:
            candidate = patch_bytes(arguments,base if baseline["exists"] else None)
        except (RuntimeFault,UnicodeDecodeError):
            candidate = base
            proposal_only = True
        return self.draft(context,request,path,baseline,reference,candidate,status="conflicted",proposal_only=proposal_only)

    def draft(self, context, request, path, baseline, base_ref, data, *, status="ready", proposal_only=False):
        if proposal_only:
            baseline = {**baseline,"proposal_only":True}
        edited = hashlib.sha256(data).hexdigest() if data is not None else None
        reference = self.put(base64.b64encode(data).decode() if data is not None else None, edited,(context.instance["project_id"],context.instance["id"]))
        return {"id":new_id("draft"), "project_id":context.instance["project_id"], "instance_id":context.instance["id"],
                "scope_key":scope_key(context), "path_key":key(path), "path":str(path), "base_json":encode(baseline),
                "base_ref":base_ref, "edit_ref":reference, "status":status, "open_action_id":request["action_id"],
                "proposal_only":proposal_only}

    def commit_effects(self, db, receipt, effects):
        for number, effect in enumerate(effects):
            require(effect["action_id"] == receipt["id"] and effect["run_id"] == receipt["run_id"], "FILE_EVIDENCE_INVALID", "File evidence must belong to its action")
            event_id = receipt["id"] + ":file:" + str(number)
            timestamp = now_ms()
            known = one(db,"SELECT current_json,event_id FROM workspace_file_reads WHERE instance_id=? AND path_key=?",(effect["instance_id"],effect["path_key"])) if effect["kind"] == "observed" else None
            known_state = json.loads(known["current_json"]) if known else None
            exact_observation = known_state is not None and same_revision(known_state,effect["after"]) and known_state.get("change_stamp") is not None and known_state["change_stamp"] == effect["after"].get("change_stamp")
            retained_event = known["event_id"] if known and known["event_id"] and exact_observation else None
            if retained_event:
                event_id = retained_event
            elif effect["kind"] != "read" and (effect["kind"] == "write" or not same_revision(effect["before"], effect["after"])):
                db.execute("INSERT INTO workspace_file_events(id,project_id,scope_key,path_key,path,instance_id,run_id,action_id,kind,source,before_json,after_json,before_ref,after_ref,detail_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (event_id,effect["project_id"],effect["scope_key"],effect["path_key"],effect["path"],
                     effect["instance_id"] if effect["kind"] == "write" else None,effect["run_id"],receipt["id"],effect["kind"],
                     "managed" if effect["kind"] == "write" else "metadata",encode(effect["before"]),encode(effect["after"]),effect["before_ref"],effect["after_ref"],encode(effect.get("detail",{})),timestamp))
                if effect.get("track",True):
                    db.execute("UPDATE workspace_file_reads SET current_json=?,event_id=? WHERE scope_key=? AND path_key=? AND instance_id!=? AND active=1",
                        (encode(effect["after"]),event_id,effect["scope_key"],effect["path_key"],effect["instance_id"]))
            else:
                event_id = None
            draft = effect.get("draft")
            if draft:
                db.execute("INSERT INTO workspace_file_drafts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    draft["id"],draft["project_id"],draft["instance_id"],draft["scope_key"],draft["path_key"],draft["path"],draft["base_json"],draft["base_ref"],draft["edit_ref"],draft["status"],draft["open_action_id"],None,timestamp,timestamp))
            if effect.get("draft_update"):
                update = effect["draft_update"]
                original = one(db,"SELECT base_json,base_ref,edit_ref,status FROM workspace_file_drafts WHERE id=? AND instance_id=?",(update["id"],effect["instance_id"]))
                require(original is not None and original["status"] in {"ready","conflicted"},"DRAFT_CLOSED","Draft is already closed")
                if original["edit_ref"] and original["edit_ref"] != update["edit_ref"]:
                    self.garbage.add(original["edit_ref"])
                closing = update["status"] in {"committed","discarded"}
                if closing and original["base_ref"]:
                    self.garbage.add(original["base_ref"])
                baseline = json.loads(original["base_json"])
                if update.get("materialized"):
                    baseline.pop("proposal_only",None)
                db.execute("UPDATE workspace_file_drafts SET base_json=?,base_ref=?,edit_ref=?,status=?,commit_action_id=?,updated_at=? WHERE id=? AND instance_id=?",
                    (encode(baseline),None if closing else original["base_ref"],update["edit_ref"],update["status"],receipt["id"] if update["status"] == "committed" or update.get("write_completed") else None,timestamp,update["id"],effect["instance_id"]))
            if effect.get("track",True) and effect["kind"] in {"read", "write"}:
                old = one(db,"SELECT base_ref FROM workspace_file_reads WHERE instance_id=? AND path_key=?",(effect["instance_id"],effect["path_key"]))
                if old and old["base_ref"] and old["base_ref"] != effect["after_ref"]:
                    self.garbage.add(old["base_ref"])
                db.execute("INSERT INTO workspace_file_reads VALUES(?,?,?,?,?,?,?,?,?,?,NULL,1) ON CONFLICT(instance_id,path_key) DO UPDATE SET run_id=excluded.run_id,action_id=excluded.action_id,baseline_json=excluded.baseline_json,current_json=excluded.current_json,base_ref=excluded.base_ref,event_id=NULL,active=1",
                    (effect["instance_id"],effect["path_key"],effect["project_id"],effect["scope_key"],effect["path"],effect["run_id"],receipt["id"],encode(effect["after"]),encode(effect["after"]),effect["after_ref"]))
                self.tracked.add(effect["instance_id"])
                self.baselines.pop((effect["instance_id"],effect["path_key"]),None)
            elif effect.get("track",True) and effect["kind"] == "observed":
                db.execute("UPDATE workspace_file_reads SET current_json=?,event_id=COALESCE(?,event_id),active=1 WHERE instance_id=? AND path_key=?",
                    (encode(effect["after"]),event_id,effect["instance_id"],effect["path_key"]))
                if db.changes():
                    self.tracked.add(effect["instance_id"])

    @file_operation
    async def edit(self, request, environment, writes):
        context = self.context(request["run_id"])
        args, operation = request["arguments"], request["arguments"]["operation"]
        if operation in {"read","open"} and "path" in args:
            path = environment.paths.resolve(args["path"])
            async def read():
                await self.host.authorize(request["run_id"],"edit_file")
                from oea.workspace.environment import ExecutionEnvironment
                paths,settings = await self.host.resolve_workspace(request["run_id"])
                current = ExecutionEnvironment(paths,settings)
                paths.resolve(str(path))
                tracked = self.eligible(current,path)
                previous = await self.baseline(context,path,include_dormant=True) if tracked else None
                captured,data = await self.read_snapshot(context,current,path,include_content=operation == "open")
                if operation == "read":
                    require(captured["after"]["exists"],"NOT_FOUND","File does not exist")
                    changed = previous is not None and not same_revision(json.loads(previous["baseline_json"]),captured["after"])
                    offset = 0 if changed else args.get("offset",0)
                    value = {"path":str(path),"baseline":captured["after"],"coverage":"managed" if tracked else "private_or_untracked",**text_page(data,offset,args.get("limit",32768))}
                    if changed:
                        value["changes_since_last_read"] = await self.read_change(context,previous,captured["after"])
                        if args.get("offset",0):
                            value["cursor_reset"] = True
                    material = {"before":captured["before"],"after":captured["after"],"before_ref":None,"after_ref":None}
                    result = FileResult(value,(self.effect(context,request,path,material,"read"),) if tracked else ())
                else:
                    data.decode("utf-8")
                    material = await asyncio.to_thread(self.material,captured,(context.instance["project_id"],context.instance["id"]))
                    draft = await asyncio.to_thread(self.draft,context,request,path,material["after"],material["after_ref"],data)
                    value = {"draft_id":draft["id"],"path":str(path),"baseline":material["after"],**text_page(data,limit=args.get("limit",32768))}
                    if previous and not same_revision(json.loads(previous["baseline_json"]),captured["after"]):
                        value["changes_since_last_read"] = await self.read_change(context,previous,captured["after"])
                    result = FileResult(value,(self.effect(context,request,path,material,"read" if tracked else "draft",draft=draft,track=tracked),))
                return await self.finish(request,result)
            return await writes.run(path,read,asynchronous=True)
        if operation == "event":
            return await self.event(context,request,environment)
        if operation == "undo":
            return await self.undo(context,request,environment,writes)
        draft = await self.host.store.call(lambda db: one(db,"SELECT * FROM workspace_file_drafts WHERE id=? AND instance_id=? AND scope_key=?",(args["draft_id"],context.instance["id"],scope_key(context))))
        require(draft is not None,"NOT_FOUND","Draft does not belong to this instance")
        path = Path(draft["path"]) if operation == "discard" else environment.paths.resolve(draft["path"],write=operation in {"write","commit"})
        require(draft["status"] in {"ready","conflicted"},"DRAFT_CLOSED","Draft is already closed; use its original action and file event")
        data = await asyncio.to_thread(self.bytes,draft["edit_ref"])
        material = {"before":json.loads(draft["base_json"]),"after":json.loads(draft["base_json"]),"before_ref":draft["base_ref"],"after_ref":draft["base_ref"]}
        if operation in {"read","diff"}:
            view = "diff" if operation == "diff" else args.get("view","draft")
            proposal_only = bool(json.loads(draft["base_json"]).get("proposal_only"))
            if view == "proposal":
                original = await self.host.store.call(lambda db:one(db,"SELECT a.input_json FROM actions a JOIN runs r ON r.id=a.run_id WHERE a.id=? AND r.instance_id=?",(draft["open_action_id"],context.instance["id"])))
                require(original is not None,"FILE_EVIDENCE_UNAVAILABLE","The original proposal action is unavailable")
                data = original["input_json"].encode("utf-8")
            elif view == "base":
                data = await asyncio.to_thread(self.bytes,draft["base_ref"])
            elif view == "diff":
                previous = (await asyncio.to_thread(self.bytes,draft["base_ref"])).decode("utf-8")
                data = "".join(difflib.unified_diff(previous.splitlines(True),data.decode("utf-8").splitlines(True),fromfile="baseline",tofile="draft")).encode("utf-8")
            return {"draft_id":draft["id"],"status":draft["status"],"view":view,"proposal_status":"not_materialized" if proposal_only else "materialized", "proposal_action_id":draft["open_action_id"],**text_page(data,args.get("offset",0),args.get("limit",8192))}
        if operation == "write":
            original_data = data
            data = patch_bytes({"operation":"update","hunks":args["hunks"]},data) if "hunks" in args else data + args["content"].encode("utf-8")
            require(len(data) <= PATCH_MAX_BYTES,"FILE_TOO_LARGE","Managed drafts are limited to 8 MiB")
            fingerprint = hashlib.sha256(data).hexdigest()
            reference = await asyncio.to_thread(self.put,base64.b64encode(data).decode(),fingerprint,(context.instance["project_id"],context.instance["id"]))
            update = {"id":draft["id"],"edit_ref":reference,"status":draft["status"],"materialized":data != original_data}
            return FileResult({"draft_id":draft["id"],"status":draft["status"],"bytes":len(data),"sha256":fingerprint},
                (self.effect(context,request,path,material,"draft",draft_update=update,track=self.eligible(environment,path)),))
        if operation == "discard":
            update = {"id":draft["id"],"edit_ref":None,"status":"discarded"}
            return FileResult({"draft_id":draft["id"],"status":"discarded"},(self.effect(context,request,path,material,"draft",draft_update=update,track=self.eligible(environment,path)),))
        require(operation == "commit","INVALID_REQUEST","Unknown managed edit operation")
        baseline = json.loads(draft["base_json"])
        require(not baseline.get("proposal_only"),"DRAFT_PROPOSAL_NOT_MATERIALIZED","Read the original proposal and explicitly reconstruct or merge the candidate before committing",
                details={"draft_id":draft["id"],"proposal_action_id":draft["open_action_id"],"proposal_read":{"operation":"read","draft_id":draft["id"],"view":"proposal"}})
        before = (await asyncio.to_thread(self.bytes,draft["base_ref"])).decode("utf-8")
        arguments = {"path":str(path),"operation":"update","hunks":[{"old_text":before,"new_text":data.decode("utf-8")}]} if baseline["exists"] and before else {"path":str(path),"operation":"add","content":data.decode("utf-8")}
        if draft["edit_ref"] is None and baseline["exists"]:
            arguments = {"path":str(path),"operation":"delete","expected_sha256":baseline["sha256"]}
        elif baseline["exists"] and not before:
            arguments = {"path":str(path),"operation":"update","hunks":[],"replacement":data.decode("utf-8")}
        async def write():
            await self.host.authorize(request["run_id"],"edit_file")
            from oea.workspace.environment import ExecutionEnvironment
            paths, settings = await self.host.resolve_workspace(request["run_id"])
            current = ExecutionEnvironment(paths,settings)
            paths.resolve(str(path),write=True)
            if settings.sandbox == "native":
                result = await current.patch(arguments,baseline=baseline,collect=True)
            else:
                result = await asyncio.to_thread(apply_patch,arguments,paths,baseline=baseline,collect=True)
            material = await asyncio.to_thread(self.material,result.pop("_capture"),(context.instance["project_id"],context.instance["id"]))
            conflict = result.pop("baseline_changed",False)
            update = {"id":draft["id"],"edit_ref":draft["edit_ref"] if conflict else None,"status":"conflicted" if conflict else "committed"}
            if conflict:
                material.update(before=baseline,before_ref=draft["base_ref"])
            effect = self.effect(context,request,path,material,"observed" if conflict else "write",draft_update=update,track=self.eligible(current,path))
            value = FileResult({"isError":True,"draft_id":draft["id"],"error":{"code":"FILE_BASELINE_CHANGED","safe_message":"The target changed; the private draft remains available","details":{"baseline":baseline,"current":material["after"]}}},(effect,)) if conflict else await self.completed_write(context,request,path,{**result,"draft_id":draft["id"],"status":"committed","coverage":"managed"},material,track=self.eligible(current,path),draft_update={**update,"edit_ref":draft["edit_ref"]})
            return await self.finish(request,value)
        return await writes.run(path,write,asynchronous=True)

    async def undo(self,context,request,environment,writes):
        event = await self.host.store.call(lambda db: one(db,"SELECT * FROM workspace_file_events WHERE id=? AND instance_id=? AND scope_key=? AND source='managed'",(request["arguments"]["event_id"],context.instance["id"],scope_key(context))))
        require(event is not None,"NOT_FOUND","Undo requires this instance's original managed write")
        path = environment.paths.resolve(event["path"],write=True)
        after = json.loads(event["after_json"])
        reverse = json.loads(event["detail_json"]).get("reverse")
        require(reverse,"FILE_EVIDENCE_UNAVAILABLE","The original action has no retained reverse edit")
        if reverse["operation"] == "delete":
            arguments = {"path":str(path),"operation":"delete","expected_sha256":after["sha256"]}
        elif reverse["operation"] == "add":
            old = (await asyncio.to_thread(self.bytes,event["before_ref"])).decode("utf-8")
            arguments = {"path":str(path),"operation":"add","content":old}
        else:
            arguments = {"path":str(path),**reverse}
        async def write():
            await self.host.authorize(request["run_id"],"edit_file")
            from oea.workspace.environment import ExecutionEnvironment
            paths, settings = await self.host.resolve_workspace(request["run_id"])
            current = ExecutionEnvironment(paths,settings)
            paths.resolve(str(path),write=True)
            if settings.sandbox == "native":
                result = await current.patch(arguments,baseline=after,collect=True)
            else:
                result = await asyncio.to_thread(apply_patch,arguments,paths,baseline=after,collect=True)
            material = await asyncio.to_thread(self.material,result.pop("_capture"),(context.instance["project_id"],context.instance["id"]))
            conflict = result.pop("baseline_changed",False)
            if conflict:
                material.update(before=after,before_ref=event["after_ref"])
            value = FileResult({"isError":True,"error":{"code":"FILE_BASELINE_CHANGED","safe_message":"Undo did not match the current revision; no reverse edit was applied"}},(self.effect(context,request,path,material,"observed",track=self.eligible(current,path)),)) if conflict else await self.completed_write(context,request,path,{**result,"reversed_event_id":event["id"]},material,track=self.eligible(current,path))
            return await self.finish(request,value)
        return await writes.run(path,write,asynchronous=True)

    async def event(self,context,request,environment):
        from oea.context.file_facts import FileFacts
        record = await self.host.store.call(lambda db:one(db,"SELECT e.*,e.source AS event_source,e.instance_id AS writer_instance_id,"
            "e.run_id AS writer_run_id,e.action_id AS writer_action_id,i.agent_id AS writer_agent_id,i.session_id AS writer_session_id,i.workflow_run_id AS writer_workflow_run_id,i.workflow_node_id AS writer_workflow_node_id,i.node_owner_id AS writer_node_owner_id "
            "FROM workspace_file_events e LEFT JOIN instances i ON i.id=e.instance_id WHERE e.id=? AND e.scope_key=?",
            (request["arguments"]["event_id"],scope_key(context))))
        require(record is not None,"NOT_FOUND","File event is outside this execution scope")
        path = environment.paths.resolve(record["path"])
        readable = FileFacts.actor_visible(context,record)
        if record["source"] == "managed":
            require(readable,"PERMISSION_DENIED","Managed file-event details are outside current collaboration permissions")
        else:
            observed = await self.host.store.call(lambda db:one(db,"SELECT 1 FROM workspace_file_reads WHERE instance_id=? AND event_id=?",(context.instance["id"],record["id"])))
            require(observed is not None,"PERMISSION_DENIED","This file-change observation is not assigned to the instance")
        public = {"event_id":record["id"],"path":str(path),"source":record["source"],"before":json.loads(record["before_json"]),"after":json.loads(record["after_json"])}
        if readable and record["source"] == "managed":
            public.update(writer={"agent_id":record["writer_agent_id"],"instance_id":record["instance_id"],"run_id":record["run_id"],"action_id":record["action_id"]},
                          original_action_id=record["action_id"],detail=text_page(record["detail_json"].encode("utf-8"),request["arguments"].get("offset",0),request["arguments"].get("limit",8192)))
        else:
            public["writer"] = {"attribution":"unknown"}
        return public
