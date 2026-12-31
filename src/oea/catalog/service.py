"""Project, configuration, session, and instance ownership services."""

import asyncio
import hashlib
import json
import shutil
from pathlib import Path
from typing import Literal

import apsw

from oea.contracts.configuration import AgentDefinition, CapabilityUse, UsePolicy, Workspace, ProjectWorkspace, ProjectVisibility, manager_snapshot
from oea.contracts.domain import RunHandle, RunSpec
from oea.catalog import reading
from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows
from oea.storage.project_deletion import delete_project, deletion_receipt
from oea.workspace.lifecycle import pending as pending_work


def need(db, table, identity):
    # Table names are service constants, never caller input.
    value = one(db, "SELECT * FROM " + table + " WHERE id=?", (identity,))
    require(value is not None, "NOT_FOUND", "Object does not exist", object_id=identity)
    return value


class Projects:
    def __init__(self, host):
        self.host = host

    @staticmethod
    def view(row):
        return {**{key: value for key, value in row.items() if key not in {"archived", "workspace_json"}},
                "workspace": json.loads(row["workspace_json"]), "approval_required": bool(row["approval_required"])}

    async def create(self, name: str, *, folder: Path | None = None, project_id: str | None = None,
                     workspace: ProjectWorkspace | None = None, visibility: ProjectVisibility = "private"):
        """Create a private project unless sharing is explicitly requested."""
        require(visibility in ("shared", "private"), "INVALID_REQUEST", "Choose shared or private visibility")
        name = name.strip()
        require(0 < len(name) <= 80, "INVALID_REQUEST", "Project name must contain 1 to 80 characters")
        folder = str(Path(folder).expanduser().resolve()) if folder else None
        require(folder is None or Path(folder).is_dir(), "PROJECT_UNAVAILABLE", "Project folder is unavailable")
        identity = project_id or new_id("project")
        explicit_workspace = workspace is not None
        workspace = workspace or ProjectWorkspace()
        def write(db):
            self.host.assert_project_available(identity)
            previous = one(db, "SELECT * FROM projects WHERE id=?", (identity,))
            if previous:
                require(previous["name"] == name and previous["folder"] == folder and previous["visibility"] == visibility, "IDEMPOTENCY_CONFLICT", "Project ID has different configuration")
                require(not explicit_workspace or json.loads(previous["workspace_json"]) == workspace.model_dump(mode="json"), "IDEMPOTENCY_CONFLICT", "Project ID has different environment defaults")
                return previous
            db.execute("INSERT INTO projects(id,name,folder,archived,created_at,workspace_json,visibility) VALUES(?,?,?,0,?,?,?)",
                       (identity, name, folder, now_ms(), workspace.model_dump_json(), visibility))
            event(db, "project.created", project_id=identity)
            return need(db, "projects", identity)
        result = await self.host.store.call(write, transaction=True)
        self.host.notify()
        if self.host.peers.connections or self.host.peers.mobile:
            await self.host.peers.publish()
        return self.view(result)

    async def get(self, project_id: str):
        return self.view(await self.host.store.call(lambda db: need(db, "projects", project_id)))

    async def git_review(self, project_id: str, *, section: Literal["staged", "unstaged", "untracked"] | None = None,
                         path: str | None = None):
        """List Git changes or read one current change by its section and project-relative path."""
        from oea.workspace.git_review import review
        return await review(self.host, project_id, section, path)

    async def update(self, project_id: str, name: str, *, workspace: ProjectWorkspace | None = None, folder: Path | None = None, expected_revision: int | None = None):
        """Rename a project or change inherited execution defaults, without moving files."""
        require(0 < len(name.strip()) <= 80, "INVALID_REQUEST", "Project name must contain 1 to 80 characters")
        folder = str(Path(folder).expanduser().resolve()) if folder is not None else None
        require(folder is None or Path(folder).is_dir(), "PROJECT_UNAVAILABLE", "Project folder is unavailable")
        def write(db):
            current = need(db, "projects", project_id)
            self.host.assert_project_available(project_id)
            require(workspace is None and folder is None or expected_revision == current["revision"], "REVISION_CONFLICT", "Project environment changed; read its current revision")
            effective = workspace.model_dump_json() if workspace is not None else current["workspace_json"]
            db.execute("UPDATE projects SET name=?,workspace_json=?,folder=?,revision=revision+1 WHERE id=?", (name.strip(), effective, folder if folder is not None else current["folder"], project_id))
            event(db, "project.updated", project_id=project_id)
            return need(db, "projects", project_id)
        value = await self.host.store.call(write, transaction=True)
        if workspace is not None or folder is not None:
            for context in self.host.active.values():
                if context.scope.source == "application" and context.instance["project_id"] == project_id:
                    context.application_project = (workspace or ProjectWorkspace.model_validate_json(value["workspace_json"]), value["folder"], value["revision"])
            await self.host.revalidate_commands(project_id=project_id)
        self.host.notify()
        return self.view(value)

    async def delete(self, project_id: str, confirm_name: str, idempotency_key: str):
        """Revoke project work and delete every owned record, including unresolved ledgers."""
        require(isinstance(idempotency_key, str) and 0 < len(idempotency_key) <= 256 and idempotency_key.strip(),
                "INVALID_REQUEST", "Use a stable project deletion key")
        require(isinstance(confirm_name, str) and 0 < len(confirm_name) <= 80,
                "INVALID_REQUEST", "Confirm the current project name")
        key_hash = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        input_hash = hashlib.sha256(encode([project_id, confirm_name]).encode("utf-8")).hexdigest()
        previous = await self.host.store.call(lambda db: deletion_receipt(db, project_id, key_hash, input_hash))
        if previous is None:
            try:
                current = await self.get(project_id)
                require(confirm_name == current["name"], "CONFIRMATION_REQUIRED", "Confirm the current project name to delete it permanently")
                await self.host.prepare_project_deletion(project_id)
            except RuntimeFault:
                # Another caller may have committed this same request while the
                # host's actual-work check was waiting. Read its receipt once.
                previous = await self.host.store.call(lambda db: deletion_receipt(db, project_id, key_hash, input_hash))
                if previous is None:
                    raise
        if previous is None:
            try:
                value = await self.host.store.call(lambda db: delete_project(db, project_id, confirm_name, key_hash, input_hash,
                    assert_inactive=self.host.assert_project_inactive, retire=self.host.workspace_lifecycle.retire), transaction=True)
            except apsw.ConstraintError:
                self.host.project_deletion_scopes.pop(project_id, None)
                raise RuntimeFault("PROJECT_REFERENCED", "Other platform records still reference this project; its deletion was rolled back") from None
        else:
            value = previous
        exists = await self.host.store.call(lambda db: one(db, "SELECT 1 FROM projects WHERE id=?", (project_id,)))
        if exists is None:
            await self.host.on_project_deleted(project_id)
            if self.host.peers.connections or self.host.peers.mobile:
                await self.host.peers.publish()
        else:
            self.host.project_deletion_scopes.pop(project_id, None)
        self.host.notify()
        await self.host.workspace_lifecycle.purge("project", encode([project_id, key_hash]))
        if previous is None and self.host.peers.network:
            for peer_id in tuple(self.host.peers.connections):
                self.host.peers.network.task(self.host.peers.projections.cleanup(peer_id))
        return value

    async def list(self, *, cursor: int = 0, limit: int = 25):
        require(type(limit) is int and 1 <= limit <= 100 and type(cursor) is int and 0 <= cursor < 2**63, "INVALID_REQUEST", "Use a bounded page")
        values = await self.host.store.call(lambda db: rows(db, "SELECT rowid AS position,* FROM projects WHERE rowid>? ORDER BY rowid LIMIT ?", (cursor, limit + 1)))
        return {"items": [self.view(row) for row in values[:limit]], "cursor": values[limit - 1]["position"] if len(values) > limit else None}


class Agents:
    def __init__(self, host):
        self.host = host

    async def save(self, definition: AgentDefinition, *, expected_revision: int | None = None):
        definition = self.host.model_profiles.canonical(AgentDefinition.model_validate(definition))
        self.host.model_profiles.validate(definition)
        self.host.plugins.validate_bindings(definition)
        workspace = definition.workspace
        absolute = lambda path: path.expanduser().resolve() if path is not None else None
        workspace = workspace.model_copy(update={"project": absolute(workspace.project),
                                                 "references": tuple(absolute(path) for path in workspace.references),
                                                 "denied_directories": tuple(absolute(path) for path in workspace.denied_directories),
                                                 "writable_directories": tuple(absolute(path) for path in workspace.writable_directories)})
        definition = definition.model_copy(update={"workspace": workspace,
            "skills": tuple(skill.model_copy(update={"path": absolute(skill.path)}) for skill in definition.skills)})
        def write(db):
            return self._save(db, definition, expected_revision)
        revision = await self.host.store.call(write, transaction=True)
        self.host.definitions[definition.id] = definition.model_copy(deep=True)
        await self.host.revalidate_commands(agent_id=definition.id)
        self.host.notify()
        return {"definition": definition.model_dump(mode="json"), "revision": revision, "model_summary": self.host.model_profiles.summaries(definition)}

    def _save(self, db, definition, expected_revision):
        require(not definition.remote_workspace, "PERMISSION_DENIED", "Remote Agent bindings are archived")
        require(not definition.removed and definition.archived_enabled is None, "INVALID_REQUEST", "Use Agent lifecycle operations")
        if definition.project_id:
            need(db, "projects", definition.project_id)
        previous = one(db, "SELECT * FROM agent_definitions WHERE id=?", (definition.id,))
        self.host.architectures.check_save(db, definition, previous)
        if previous:
            require(json.loads(previous["config_json"]).get("remote_workspace", False) == definition.remote_workspace,
                    "PERMISSION_DENIED", "A workspace binding cannot be replaced by editing the Agent")
            require(previous["project_id"] == definition.project_id, "PROJECT_MISMATCH", "Agent cannot change its project")
            require(expected_revision is None or expected_revision == previous["revision"], "REVISION_CONFLICT", "Agent configuration changed")
            require(not json.loads(previous["config_json"]).get("removed"), "AGENT_REMOVED", "Deleted Agent identities cannot be reused")
            revision = previous["revision"] + 1
            db.execute("UPDATE agent_definitions SET config_json=?,revision=?,updated_at=? WHERE id=?",
                       (definition.model_dump_json(), revision, now_ms(), definition.id))
        else:
            require(expected_revision in {None, 0}, "REVISION_CONFLICT", "Agent does not have that revision")
            revision = 1
            db.execute("INSERT INTO agent_definitions VALUES(?,?,?,?,?)",
                       (definition.id, definition.project_id, definition.model_dump_json(), revision, now_ms()))
        event(db, "agent.saved", project_id=definition.project_id, data={"agent_id": definition.id, "revision": revision})
        return revision

    async def create(self, definition: AgentDefinition, idempotency_key: str):
        """Create a project Agent once; internal callers use a run-bound creation grant."""
        from oea.interfaces.registry import operation_context
        definition = self.host.model_profiles.canonical(definition)
        self.host.model_profiles.validate(definition)
        self.host.plugins.validate_bindings(definition)
        require(definition.project_id is not None and 0 < len(idempotency_key) <= 256, "INVALID_REQUEST", "Creation needs a project and a stable key")
        consumer = (operation_context.get() or {}).get("consumer_id") or "local"
        key = "agent-create:" + idempotency_key
        fingerprint = hashlib.sha256(definition.model_dump_json().encode()).hexdigest()
        def write(db):
            prior = one(db, "SELECT * FROM plugin_intents WHERE project_id=? AND consumer_id=? AND idempotency_key=?", (definition.project_id, consumer, key))
            if prior:
                require(prior["input_hash"] == fingerprint, "IDEMPOTENCY_CONFLICT", "Creation key has different content")
                return json.loads(prior["result_json"])
            revision = self._save(db, definition, 0)
            result = {"definition": definition.model_dump(mode="json"), "revision": revision, "agent_id": definition.id}
            db.execute("INSERT INTO plugin_intents VALUES(?,?,?,?,?,?)", (definition.project_id, consumer, key, fingerprint, encode(result), now_ms()))
            return result
        result = await self.host.store.call(write, transaction=True)
        self.host.definitions[definition.id] = AgentDefinition.model_validate(result["definition"])
        self.host.notify()
        return result

    async def get(self, agent_id: str):
        row = await self.host.store.call(lambda db: need(db, "agent_definitions", agent_id))
        definition = AgentDefinition.model_validate_json(row["config_json"])
        return {"definition": definition.model_dump(mode="json"), "revision": row["revision"], "model_summary": self.host.model_profiles.summaries(definition)}

    async def list(self, project_id: str, *, cursor: int = 0, limit: int = 25, include_removed: bool = False, archived: bool = False):
        require(type(limit) is int and 1 <= limit <= 100 and type(cursor) is int and 0 <= cursor < 2**63, "INVALID_REQUEST", "Use a bounded page")
        def read(db):
            need(db, "projects", project_id)
            query = "SELECT rowid AS position,* FROM agent_definitions WHERE (project_id=? OR project_id IS NULL) AND rowid>?"
            if archived:
                query += " AND json_extract(config_json,'$.archived_enabled') IS NOT NULL"
            elif not include_removed:
                query += " AND COALESCE(json_extract(config_json,'$.removed'),0)=0"
            return rows(db, query + " ORDER BY rowid LIMIT ?", (project_id, cursor, limit + 1))
        values = await self.host.store.call(read)
        return {"items": [{"position": row["position"], "revision": row["revision"], "definition": json.loads(row["config_json"]), "model_summary": self.host.model_profiles.summaries(AgentDefinition.model_validate_json(row["config_json"]))} for row in values[:limit]],
                "cursor": values[limit - 1]["position"] if len(values) > limit else None}

    async def schema(self):
        return AgentDefinition.model_json_schema()

    def _lifecycle(self, db, project_id, agent_id, expected_revision, action):
        need(db, "projects", project_id)
        saved = need(db, "agent_definitions", agent_id)
        definition = AgentDefinition.model_validate_json(saved["config_json"])
        require(definition.project_id in {None, project_id}, "PERMISSION_DENIED", "Agent belongs to another project")
        require(action != "restore" or not definition.remote_workspace, "PERMISSION_DENIED", "Remote Agent bindings are archived")
        revision = saved["revision"]
        archived = definition.archived_enabled is not None
        deleted = definition.removed and not archived
        if (action == "remove" and deleted) or (action == "archive" and archived):
            require(expected_revision in {revision, revision - 1}, "REVISION_CONFLICT", "Agent configuration changed")
            return definition, revision, True
        require(expected_revision == revision, "REVISION_CONFLICT", "Agent configuration changed")
        require(not deleted, "AGENT_REMOVED", "Deleted Agent identities cannot be reused")
        if action == "restore" and not archived:
            return definition, revision, True
        if definition.project_id is None:
            require(not one(db, "SELECT 1 FROM instances WHERE agent_id=? AND project_id<>? LIMIT 1", (agent_id, project_id)),
                    "AGENT_SHARED", "This Agent has instances in another project")
        pending = pending_work(db, "agent", agent_id)
        detail = ({"source": "application", "pending": True} if pending["source"] == "application" else
                  {"id": pending["id"], "state": pending["state"]}) if pending else {}
        require(not pending, "AGENT_IN_USE", "Finish or cancel pending work and inspect unresolved actions first", details=detail)
        require(action != "remove" or archived, "AGENT_NOT_ARCHIVED", "Archive the Agent before permanent deletion")
        definition = definition.model_copy(update={
            "removed": action != "restore", "enabled": definition.archived_enabled if action == "restore" else False,
            "archived_enabled": definition.enabled if action == "archive" else None})
        revision += 1

        def write():
            if action == "remove":
                self.host.workspace_lifecycle.retire(db, "agent", agent_id)
                db.execute("UPDATE instances SET removed_at=? WHERE agent_id=? AND removed_at IS NULL "
                           "AND session_id IN (SELECT id FROM sessions WHERE source='platform')", (now_ms(), agent_id))
            db.execute("UPDATE agent_definitions SET config_json=?,revision=?,updated_at=? WHERE id=?",
                       (definition.model_dump_json(), revision, now_ms(), agent_id))
            kind = {"archive": "agent.archived", "restore": "agent.restored", "remove": "agent.removed"}[action]
            event(db, kind, project_id=definition.project_id, data={"agent_id": agent_id, "revision": revision})
            return definition, revision, False

        if action == "remove":
            with db:
                return write()
        return self.host.workspace_lifecycle.move(db, "agent", agent_id, action == "archive", write)

    async def _change(self, agent_id, project_id, expected_revision, action):
        self.host.assert_open()
        definition, revision, reused = await self.host.store.call(
            lambda db: self._lifecycle(db, project_id, agent_id, expected_revision, action))
        if definition.removed:
            self.host.definitions.pop(agent_id, None)
        else:
            self.host.definitions[agent_id] = definition
        if not reused:
            self.host.notify()
        if action == "remove":
            await self.host.workspace_lifecycle.purge("agent", agent_id)
        return {"agent_id": agent_id, "revision": revision, "removed": definition.removed,
                "archived": definition.archived_enabled is not None, "enabled": definition.enabled, "reused": reused}

    async def set_archived(self, agent_id: str, project_id: str, expected_revision: int, archived: bool):
        """Archive an idle Agent or restore its prior enabled state and managed workspaces."""
        return await self._change(agent_id, project_id, expected_revision, "archive" if archived else "restore")

    async def remove(self, agent_id: str, project_id: str, expected_revision: int):
        """Permanently retire an archived Agent and delete its managed platform workspaces."""
        return await self._change(agent_id, project_id, expected_revision, "remove")

    async def set_model(self, agent_id: str, project_id: str, model_ref: str | None, expected_revision: int, *, role: Literal["main", "manager"] = "main"):
        """Update a role default without overwriting unrelated Agent settings."""
        saved = await self.get(agent_id)
        definition = AgentDefinition.model_validate(saved["definition"])
        require(definition.project_id in {None, project_id}, "PERMISSION_DENIED", "Agent belongs to another project")
        require(saved["revision"] == expected_revision, "REVISION_CONFLICT", "Agent changed")
        reference = self.host.model_profiles.lookup(model_ref)["id"] if model_ref else None
        if role == "manager":
            require(definition.manager is not None, "MANAGER_UNAVAILABLE", "Configure the manager first")
            definition = definition.model_copy(update={"manager": definition.manager.model_copy(update={"model_ref": reference})})
        else:
            definition = definition.model_copy(update={"model_ref": reference})
        return await self.save(definition, expected_revision=expected_revision)

    async def probe(self, agent_id: str, session_id: str, idempotency_key: str, *, role: Literal["main", "manager"] = "main", model_ref: str | None = None):
        """Accept one isolated model connection probe with persistent usage and receipts."""
        require(0 < len(idempotency_key) <= 256, "INVALID_REQUEST", "A model probe needs a stable key")
        def accept(db):
            name = "model-probe-" + hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:32]
            instance = self.host.instances._create(db, session_id, agent_id, name=name, role=role, purpose="model_probe")
            spec = RunSpec(instance_id=instance["id"], input="READY", idempotency_key=idempotency_key,
                           policy=UsePolicy(tools=CapabilityUse(allowed=()), skills=CapabilityUse(allowed=())))
            return self.host.runs._submit(db, spec, model_probe=True, probe_model_ref=model_ref)
        self.host.assert_open()
        row, reused = await self.host.store.call(accept, transaction=True)
        self.host.launch(row["id"])
        self.host.notify()
        return RunHandle(id=row["id"], instance_id=row["instance_id"], root_run_id=row["root_run_id"],
                         root_workflow_run_id=row["root_workflow_run_id"], budget_id=row["budget_id"], state=row["state"], reused=reused)

    async def check(self, agent_id: str, *, project_id: str | None = None):
        """Inspect saved capabilities without issuing a model or tool request."""
        from oea.workspace.service import WorkspacePaths
        value = await self.get(agent_id)
        definition = AgentDefinition.model_validate(value["definition"])
        require(project_id is None or definition.project_id in {None, project_id}, "PERMISSION_DENIED", "Agent belongs to another project")
        project_id = project_id or definition.project_id
        project = await self.host.projects.get(project_id) if project_id else None
        workspace = definition.workspace.resolved(ProjectWorkspace.model_validate(project["workspace"]) if project else None, project["folder"] if project else None)
        def model_status(reference):
            if not reference:
                return {"state": "needs_configuration", "missing": ["model_ref"], "has_credential": False, "connection_verified": False}
            row = self.host.model_profiles.lookup(reference, available=False)
            from oea.contracts.configuration import Model
            model = Model.model_validate_json(row["config_json"])
            missing = [field for field in ("base_url", "model") if not getattr(model, field)]
            if not row["enabled"] or row["removed"]:
                missing.append("disabled")
            credential = self.host.secret(model.credential_ref) if model.credential_ref else None
            if model.credential_ref and not credential:
                missing.append("credential")
            return {"state": "needs_configuration" if missing else "configured", "missing": missing,
                    "has_credential": bool(credential), "connection_verified": False}
        unavailable = [name for name in definition.tools.functions if name not in self.host.tools.providers]
        for binding in definition.skills:
            source = self.host.skills.definitions.get(binding.id)
            if binding.path is not None:
                if not (binding.path / "SKILL.md").is_file():
                    unavailable.append("skill:" + binding.id)
            elif not source or not source[0].enabled or project_id is None or source[0].project_id not in {None, project_id}:
                unavailable.append("skill:" + binding.id)
        for name in ("exec_command", "write_stdin"):
            if name in definition.tools.local and not self.host.tools.providers[name].commands_enabled:
                unavailable.append(name + ":host_grant")
        for binding in definition.tools.mcp:
            saved = self.host.mcp.configurations.get(binding.server_id)
            if not saved or not saved[0].enabled or (
                binding.tools is not None and saved[0].allowed_tools is not None and not set(binding.tools) <= set(saved[0].allowed_tools)):
                unavailable.append("mcp:" + binding.server_id)
        if not self.host.agent_graphs.available(definition.execution):
            unavailable.append("execution:not_registered")
        if definition.execution.architecture:
            owner, version = await self.host.store.call(lambda db: self.host.architectures._version(db, definition.execution.architecture, project_id))
            if owner["representation"] == "python":
                reference = json.loads(version["definition_json"])
                if (reference["graph"], reference["graph_version"]) not in self.host.agent_graphs.factories:
                    unavailable.append("execution:not_registered")
        if definition.execution.program and not self.host.tools.providers["_oea_program"].enabled:
            unavailable.append("execution:host_grant")
        workspace_check = {"state": "resolved", "preview": True, "issues": []}
        try:
            paths = WorkspacePaths.for_instance(workspace, "new-instance", "new-run", self.host.root)
            workspace_check["paths"] = paths.as_dict()
            from oea.workspace.environment import ExecutionEnvironment
            environment = ExecutionEnvironment(paths, workspace)
            workspace_check["environment"] = environment.describe()
            issues = workspace_check["issues"]
            for path in paths.reference_dirs:
                if not path.is_dir():
                    issues.append({"code": "REFERENCE_UNAVAILABLE", "path": str(path),
                                   "safe_message": "Restore the reference directory or update the Agent's read settings."})
            for path in (*paths.writable_project_dirs, *paths.writable_directories):
                if not path.is_dir():
                    issues.append({"code": "WRITE_DIRECTORY_UNAVAILABLE", "path": str(path),
                                   "safe_message": "Create the configured write directory or update the Agent's write settings."})
            if (definition.tools.local or definition.execution.program) and workspace.sandbox == "native":
                from oea.workspace.native import inspect_component
                native = workspace_check["native_component"] = await inspect_component()
                backend = native.get("backend", {})
                if native["state"] != "installed":
                    issues.append(native["error"])
                elif backend.get("supported", backend.get("installed")) is not True:
                    issues.append({"code": "SANDBOX_UNAVAILABLE",
                                   "safe_message": "Check the host's Windows PSEC support or Linux Bubblewrap installation."})
            if issues:
                workspace_check["state"] = "needs_configuration"
        except RuntimeFault as error:
            workspace_check.update(state="needs_configuration", issues=[error.as_dict()])
            paths = None
        executables = []
        for kind, command in (("shell", workspace.shell if "exec_command" in definition.tools.local else ()), ("program", definition.execution.program)):
            if command:
                program = Path(command[0])
                if program.is_absolute():
                    resolved = str(program)
                elif program.parent != Path("."):
                    resolved = str(paths.work_dir / program) if paths else None
                else:
                    resolved = shutil.which(command[0], path=definition.workspace.environment.get("PATH"))
                available = bool(resolved and Path(resolved).is_file())
                executables.append({"kind": kind, "program": command[0], "resolved": resolved if available else None, "available": available})
                if not available:
                    unavailable.append(kind + ":program_unavailable")
        return {"agent_id": agent_id, "enabled": definition.enabled, "revision": value["revision"],
                "model": model_status(definition.model_ref),
                "manager": {"model": model_status(definition.manager.model_ref or definition.model_ref), "tools": manager_snapshot(definition).tools.model_dump(mode="json")} if definition.manager else None,
                "tools": {"local": list(definition.tools.local), "functions": list(definition.tools.functions), "unavailable": unavailable,
                          "details": [{"name": name, "side_effects": self.host.tools.providers[name].describe().side_effects,
                                       "cancellation": self.host.tools.providers[name].describe().cancellation}
                                      for name in (*definition.tools.local, *definition.tools.functions) if name in self.host.tools.providers]},
                "workspace": definition.workspace.model_dump(mode="json"), "workspace_check": workspace_check,
                "execution": definition.execution.graph, "executables": executables,
                "verification": "configuration_only"}


class Sessions:
    def __init__(self, host):
        self.host = host

    def _create(self, db, project_id, name="Session", *, session_id=None, source="platform"):
        name = name.strip()
        require(0 < len(name) <= 80, "INVALID_REQUEST", "Session name must contain 1 to 80 characters")
        identity = session_id or new_id("session")
        need(db, "projects", project_id)
        previous = one(db, "SELECT * FROM sessions WHERE id=?", (identity,))
        if previous:
            require(previous["archived"] != 2, "SESSION_DELETED", "Deleted session identities cannot be reused")
            require(previous["project_id"] == project_id and previous["name"] == name and previous["source"] == source,
                    "IDEMPOTENCY_CONFLICT", "Session identity has different configuration")
            return previous
        db.execute("INSERT INTO sessions(id,project_id,name,created_at,source) VALUES(?,?,?,?,?)", (identity, project_id, name, now_ms(), source))
        if source == "platform":
            self.host.boards._create(db, project_id, "General", "session", identity)
        event(db, "session.created", project_id=project_id, session_id=identity)
        return need(db, "sessions", identity)

    async def create(self, project_id: str, name: str = "Session", *, session_id: str | None = None):
        result = await self.host.store.call(lambda db: self._create(db, project_id, name, session_id=session_id), transaction=True)
        self.host.notify()
        return result

    async def get(self, session_id: str):
        return await self.host.store.call(lambda db: need(db, "sessions", session_id))

    async def update(self, session_id: str, project_id: str, name: str):
        """Rename an owned session while retaining its work and conversation."""
        require(0 < len(name.strip()) <= 80, "INVALID_REQUEST", "Session name must contain 1 to 80 characters")
        def write(db):
            session = need(db, "sessions", session_id)
            require(session["project_id"] == project_id, "PERMISSION_DENIED", "Session belongs to another project")
            require(session["archived"] != 2, "SESSION_DELETED", "Deleted sessions cannot be renamed")
            db.execute("UPDATE sessions SET name=? WHERE id=?", (name.strip(), session_id))
            event(db, "session.updated", project_id=project_id, session_id=session_id)
            return need(db, "sessions", session_id)
        value = await self.host.store.call(write, transaction=True)
        self.host.notify()
        return value

    async def set_archived(self, session_id: str, project_id: str, archived: bool):
        """Move idle managed workspaces now and archive running ones when work settles."""
        def change(db):
            session = need(db, "sessions", session_id)
            require(session["project_id"] == project_id and session["source"] == "platform",
                    "PERMISSION_DENIED", "Session is outside this platform project")
            require(session["archived"] != 2, "SESSION_DELETED", "Deleted sessions cannot be restored")

            def write():
                if session["archived"] != int(archived):
                    db.execute("UPDATE sessions SET archived=? WHERE id=?", (int(archived), session_id))
                    event(db, "session.archived" if archived else "session.restored", project_id=project_id, session_id=session_id)
                return need(db, "sessions", session_id)

            return self.host.workspace_lifecycle.move(db, "session", session_id, archived, write)
        value = await self.host.store.call(change)
        self.host.notify()
        return value

    async def delete(self, session_id: str, project_id: str):
        """Permanently retire an archived session and delete its managed workspaces."""
        def write(db):
            session = need(db, "sessions", session_id)
            require(session["project_id"] == project_id and session["source"] == "platform",
                    "PERMISSION_DENIED", "Session is outside this platform project")
            if session["archived"] == 2:
                return True
            require(session["archived"] == 1, "SESSION_NOT_ARCHIVED", "Archive the session before deletion")
            require(not pending_work(db, "session", session_id), "SESSION_IN_USE", "Resolve pending session work first")
            self.host.workspace_lifecycle.retire(db, "session", session_id)
            db.execute("UPDATE sessions SET archived=2 WHERE id=?", (session_id,))
            db.execute("UPDATE instances SET removed_at=? WHERE session_id=? AND removed_at IS NULL", (now_ms(), session_id))
            event(db, "session.deleted", project_id=project_id, session_id=session_id)
            return False
        reused = await self.host.store.call(write, transaction=True)
        self.host.notify()
        await self.host.workspace_lifecycle.purge("session", session_id)
        return {"session_id": session_id, "deleted": True, "reused": reused}

    async def summary(self, session_id: str, project_id: str, *, consumer_id: str | None = None):
        """Read the workbench counts and reader-owned unread totals."""
        consumer = reading.reader(consumer_id, required=False)
        def read(db):
            session = need(db, "sessions", session_id)
            require(session["project_id"] == project_id, "PERMISSION_DENIED", "Session belongs to another project")
            counts = rows(db, "SELECT r.state,COUNT(*) AS count FROM runs r JOIN instances i ON i.id=r.instance_id WHERE i.session_id=? GROUP BY r.state", (session_id,))
            from oea.runtime.attention import NEEDS_ATTENTION
            attention = one(db, "SELECT COUNT(*) AS count FROM runs r JOIN instances i ON i.id=r.instance_id WHERE i.session_id=? AND " + NEEDS_ATTENTION, (session_id,))["count"]
            artifacts = one(db, "SELECT COUNT(*) AS count FROM artifacts WHERE session_id=?", (session_id,))["count"]
            return {"session_id": session_id, "project_id": project_id, "runs": {value["state"]: value["count"] for value in counts}, "artifacts": artifacts, "attention_count": attention,
                    "unread": reading.summary(db, session_id, project_id, consumer) if consumer else None}
        return await self.host.store.call(read)

    async def unread(self, session_id: str, project_id: str, *, consumer_id: str | None = None):
        consumer = reading.reader(consumer_id)
        def read(db):
            require(need(db, "sessions", session_id)["project_id"] == project_id, "PERMISSION_DENIED", "Session belongs to another project")
            return reading.summary(db, session_id, project_id, consumer)
        return await self.host.store.call(read)

    async def list(self, project_id: str, *, archived: bool | None = None, cursor: int = 0, limit: int = 25):
        require(archived is None or type(archived) is bool, "INVALID_REQUEST", "Choose an active or archived session page")
        require(type(cursor) is int and 0 <= cursor < 2**63 and type(limit) is int and 1 <= limit <= 100, "INVALID_REQUEST", "Read a bounded session page")
        def read(db):
            need(db, "projects", project_id)
            query = "SELECT rowid AS position,* FROM sessions WHERE project_id=? AND source='platform' AND archived<>2 AND rowid>?"
            params = [project_id, cursor]
            if archived is not None:
                query += " AND archived=?"
                params.append(int(archived))
            return rows(db, query + " ORDER BY rowid LIMIT ?", (*params, limit + 1))
        values = await self.host.store.call(read)
        return {"items": values[:limit], "cursor": values[limit - 1]["position"] if len(values) > limit else None}

    async def set_mode(self, session_id: str, mode: str, expected_epoch: int):
        require(mode in {"direct", "collaborative"}, "INVALID_REQUEST", "Choose direct or collaborative")
        def write(db):
            session = need(db, "sessions", session_id)
            require(session["archived"] != 2, "SESSION_DELETED", "Deleted sessions cannot be updated")
            require(session["epoch"] == expected_epoch, "REVISION_CONFLICT", "Session mode changed")
            if session["mode"] != mode:
                if mode == "direct":
                    require(not one(db, "SELECT 1 FROM runs r JOIN instances i ON i.id=r.instance_id "
                        "WHERE i.session_id=? AND i.role='manager' AND i.purpose='work' "
                        "AND (r.state IN ('accepted','running','waiting') OR r.stopped_at IS NULL) LIMIT 1", (session_id,)),
                        "MANAGER_BUSY", "Finish the manager's current work before switching to direct mode")
                db.execute("UPDATE sessions SET mode=?,epoch=epoch+1 WHERE id=?", (mode, session_id))
                event(db, "session.mode_changed", project_id=session["project_id"], session_id=session_id, data={"mode": mode, "epoch": expected_epoch + 1})
            return need(db, "sessions", session_id)
        value = await self.host.store.call(write, transaction=True)
        self.host.notify()
        return value


class Instances:
    def __init__(self, host):
        self.host = host

    def _create(self, db, session_id, agent_id, *, name=None, role="main", model_ref=None, purpose="work",
                workflow_run_id=None, node_id=None, item_key=None, parent_instance_id=None, chat_peer_id=None):
        require(role in {"main", "manager"}, "INVALID_REQUEST", "Choose main or manager")
        require(role != "manager" or model_ref is None, "INVALID_REQUEST", "Manager model selection is only available in settings")
        model_ref = self.host.model_profiles.lookup(model_ref)["id"] if model_ref else None
        scope = self.host.applications.scope(db, session_id)
        if scope.source == "workflow":
            workflow = need(db, "workflow_runs", workflow_run_id)
            require(workflow["session_id"] == session_id and node_id and role == "main" and model_ref is None,
                    "PERMISSION_DENIED", "Only the workflow engine creates node instances")
            purpose = "workflow"
        from oea.applications.service import application_id
        identity = application_id("inst") if scope.source == "application" else new_id("instance")
        name = identity if name is None else name.strip()
        require(0 < len(name) <= 256, "INVALID_REQUEST", "Instance name must contain 1 to 256 characters")
        session = need(db, "sessions", session_id)
        require(not session["archived"], "SESSION_ARCHIVED", "Restore the session before creating an instance")
        project = need(db, "projects", session["project_id"])
        current = need(db, "agent_definitions", agent_id)
        definition = AgentDefinition.model_validate_json(current["config_json"])
        require(not definition.remote_workspace, "PERMISSION_DENIED", "Remote Agent bindings are archived")
        require(definition.project_id in {None, session["project_id"]}, "PROJECT_MISMATCH", "Agent belongs to another project")
        require(definition.enabled, "AGENT_DISABLED", "Agent is disabled")
        if role == "manager":
            require((purpose == "model_probe" or session["mode"] == "collaborative") and definition.manager is not None,
                    "MANAGER_UNAVAILABLE", "Enable collaborative mode and configure this manager")
        previous = one(db, "SELECT * FROM instances WHERE session_id=? AND agent_id=? AND name=? AND role=? AND purpose=? AND removed_at IS NULL", (session_id, agent_id, name, role, purpose))
        if previous:
            require(previous["chat_peer_id"] == chat_peer_id, "PERMISSION_DENIED", "Conversation unavailable")
            require(previous.get("workflow_run_id") == workflow_run_id and previous.get("workflow_node_id") == node_id,
                    "PERMISSION_DENIED", "Instance identity belongs to another workflow node")
            return previous
        if role == "manager" and purpose == "work":
            require(not one(db, "SELECT 1 FROM instances WHERE session_id=? AND agent_id=? AND role='manager' AND purpose='work' AND removed_at IS NULL LIMIT 1", (session_id, agent_id)),
                    "MANAGER_EXISTS", "This Agent already has a manager in this session")
            workers = rows(db, "SELECT id FROM instances WHERE session_id=? AND agent_id=? AND role='main' AND purpose='work' AND removed_at IS NULL LIMIT 2", (session_id, agent_id))
            require(len(workers) == 2, "MANAGER_REQUIRES_INSTANCES", "Create at least two ordinary instances of this Agent before creating a manager")
        if scope.source == "application":
            from oea.applications.execution import assemble
            binding = need(db, "application_bindings", scope.binding_id)
            require(role == "main" and binding["agent_id"] == agent_id, "PERMISSION_DENIED", "Application instances use their single authorized Agent")
            conversation = need(db, "application_conversations", scope.conversation_id)
            require(conversation["instance_id"] is None and conversation["closed_at"] is None,
                    "PERMISSION_DENIED", "Application conversation cannot create another instance")
            definition = assemble(definition, self.host.applications.grant(db, scope), ProjectWorkspace.model_validate_json(project["workspace_json"]), project["folder"])
        require(scope.source == "platform" or model_ref is None, "PERMISSION_DENIED", "Application model selection is binding-owned")
        config = definition.model_dump(mode="json")
        if scope.source != "application" and not config["workspace"]["project"]:
            config["workspace"]["project"] = project["folder"]
        db.execute("INSERT INTO instances(id,project_id,session_id,agent_id,name,role,purpose,config_json,workspace_json,created_at,chat_peer_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (identity, session["project_id"], session_id, agent_id, name, role, purpose, encode(config), "{}", now_ms(), chat_peer_id))
        if scope.source == "workflow":
            parent = need(db, "instances", parent_instance_id) if parent_instance_id else None
            require(parent is None or (parent["workflow_run_id"], parent["workflow_node_id"]) == (workflow_run_id, node_id),
                    "PERMISSION_DENIED", "Auxiliary owner belongs to another node")
            db.execute("UPDATE instances SET workflow_run_id=?,workflow_node_id=?,workflow_item_key=?,parent_instance_id=? WHERE id=?",
                       (workflow_run_id, node_id, item_key, parent_instance_id, identity))
            db.execute("UPDATE instances SET node_owner_id=? WHERE id=?", (parent["node_owner_id"] if parent else identity, identity))
        if model_ref:
            db.execute("UPDATE instances SET model_ref=? WHERE id=?", (model_ref, identity))
        if scope.source == "platform" and purpose == "work" or scope.source == "workflow":
            self.host.boards._create(db, session["project_id"], "Inbox", "inbox", session_id, identity)
        event(db, "instance.created", project_id=session["project_id"], session_id=session_id, instance_id=identity,
              data={"agent_id": agent_id, "role": role, "purpose": purpose})
        return need(db, "instances", identity)

    async def create(self, session_id: str, agent_id: str, *, name: str | None = None, role: str = "main", model_ref: str | None = None):
        result = await self.host.store.call(lambda db: self._create(db, session_id, agent_id, name=name, role=role, model_ref=model_ref), transaction=True)
        self.host.notify()
        return self.view(result)

    def view(self, row):
        value = {key: row[key] for key in ("id", "project_id", "session_id", "agent_id", "name", "role", "purpose", "active_run_id", "created_at")}
        definition = self.host.definitions.get(row["agent_id"])
        reference = row.get("model_ref")
        if definition:
            reference = (definition.manager.model_ref or definition.model_ref if definition.manager else None) if row["role"] == "manager" else reference or definition.model_ref
        return value | {"model_ref": row.get("model_ref"), "model_revision": row.get("model_revision", 0), "model_summary": self.host.model_profiles.summary(reference),
            "instance_kind": "workflow" if row["purpose"] == "workflow" else "manager" if row["role"] == "manager" else "ordinary",
            "workflow_run_id": row.get("workflow_run_id"), "workflow_id": row.get("workflow_id"),
            "node_id": row.get("workflow_node_id"), "node_title": row.get("node_title") or row.get("workflow_node_id"),
            "workflow_name": row.get("workflow_name"), "item_key": row.get("workflow_item_key"), "parent_instance_id": row.get("parent_instance_id")}

    async def directory(self, project_id: str, *, session_id: str | None = None, agent_id: str | None = None, cursor: int = 0, limit: int = 25):
        """Page platform instances in a project or one session; exclude applications."""
        require(0 <= cursor < 2**63 and 1 <= limit <= 100, "INVALID_REQUEST", "Read a bounded instance directory")
        def read(db):
            need(db, "projects", project_id)
            if session_id is not None:
                session = need(db, "sessions", session_id)
                require(session["project_id"] == project_id and session["source"] in {"platform", "workflow"},
                        "PERMISSION_DENIED", "Session is outside this platform project")
            query = ("SELECT i.rowid AS position,i.*,w.workflow_id,d.name AS workflow_name,"
                     "(SELECT json_extract(n.value,'$.title') FROM json_each(w.graph_json,'$.nodes') n WHERE json_extract(n.value,'$.id')=i.workflow_node_id LIMIT 1) AS node_title "
                     "FROM instances i JOIN sessions s ON s.id=i.session_id JOIN agent_definitions a ON a.id=i.agent_id "
                     "LEFT JOIN workflow_runs w ON w.id=i.workflow_run_id "
                     "LEFT JOIN workflows d ON d.id=w.workflow_id WHERE i.project_id=? AND i.rowid>? "
                     "AND json_extract(a.config_json,'$.archived_enabled') IS NULL "
                     "AND i.removed_at IS NULL AND s.archived=0 AND s.source IN ('platform','workflow') AND i.purpose IN ('work','workflow')")
            params = [project_id, cursor]
            if session_id is not None:
                query += " AND i.session_id=?"
                params.append(session_id)
            if agent_id is not None:
                query += " AND i.agent_id=?"
                params.append(agent_id)
            return rows(db, query + " ORDER BY i.rowid LIMIT ?", (*params, limit + 1))
        values = await self.host.store.call(read)
        return {"items": [self.view(row) for row in values[:limit]], "cursor": values[limit - 1]["position"] if len(values) > limit else None}

    async def set_model(self, instance_id: str, project_id: str, model_ref: str | None, expected_revision: int):
        reference = self.host.model_profiles.lookup(model_ref)["id"] if model_ref else None
        def write(db):
            instance = need(db, "instances", instance_id)
            require(instance["project_id"] == project_id and need(db, "sessions", instance["session_id"])["source"] == "platform", "PERMISSION_DENIED", "Instance is outside this platform project")
            require(instance["role"] == "main" and instance["removed_at"] is None, "PERMISSION_DENIED", "Only active main instances support model overrides")
            require(instance["model_revision"] == expected_revision, "REVISION_CONFLICT", "Instance model selection changed")
            db.execute("UPDATE instances SET model_ref=?,model_revision=model_revision+1 WHERE id=?", (reference, instance_id))
            event(db, "instance.model_changed", project_id=project_id, session_id=instance["session_id"], instance_id=instance_id)
            return need(db, "instances", instance_id)
        result = await self.host.store.call(write, transaction=True)
        self.host.notify()
        return self.view(result)

    async def remove(self, instance_id: str, project_id: str):
        """Delete an idle platform instance and its private workspace while retaining receipts."""
        self.host.assert_open()

        def write(db):
            instance = need(db, "instances", instance_id)
            session = need(db, "sessions", instance["session_id"])
            require(instance["project_id"] == project_id and session["source"] == "platform",
                    "PERMISSION_DENIED", "Instance is outside this platform project")
            if instance["removed_at"] is not None:
                return instance["removed_at"], True
            pending = one(db, "SELECT id,state FROM runs WHERE instance_id=? AND state IN ('accepted','running','waiting','needs_review') LIMIT 1", (instance_id,))
            if not pending:
                pending = one(db, "SELECT w.id,w.state FROM runs r JOIN workflow_runs w ON w.id=r.root_workflow_run_id WHERE r.instance_id=? AND w.state IN ('accepted','running','waiting','needs_review') LIMIT 1", (instance_id,))
            require(not pending and not instance["active_run_id"], "INSTANCE_IN_USE",
                    "Finish or cancel the instance's pending work and inspect unresolved actions before deletion", details=pending or {})
            removed_at = now_ms()
            self.host.workspace_lifecycle.retire(db, "instance", instance_id)
            db.execute("UPDATE instances SET removed_at=? WHERE id=?", (removed_at, instance_id))
            event(db, "instance.removed", project_id=project_id, session_id=session["id"], instance_id=instance_id,
                  data={"agent_id": instance["agent_id"], "removed_at": removed_at})
            return removed_at, False

        removed_at, reused = await self.host.store.call(write, transaction=True)
        if not reused:
            self.host.notify()
        await self.host.workspace_lifecycle.purge("instance", instance_id)
        return {"instance_id": instance_id, "removed_at": removed_at, "reused": reused}

    async def get(self, instance_id: str):
        row = await self.host.store.call(lambda db: need(db, "instances", instance_id))
        return {**self.view(row), "removed_at": row["removed_at"], "workspace": json.loads(row["workspace_json"])}

    async def history(self, instance_id: str, project_id: str, *, before: int | None = None, after: int | None = None,
                      limit: int = 25, message_page: bool = False, include_usage: bool = False):
        """Read conversation previews, optionally counting visible messages instead of activity."""
        from oea.context.store import ARCHITECTURE_INSTRUCTION, CONVERSATION
        require((before is None or type(before) is int and 0 < before < 2**63)
                and (after is None or type(after) is int and 0 <= after < 2**63)
                and type(limit) is int and 1 <= limit <= 100, "INVALID_REQUEST", "Read a bounded conversation page")
        def read(db):
            instance = need(db, "instances", instance_id)
            require(instance["project_id"] == project_id, "PERMISSION_DENIED", "Instance belongs to another project")
            where = "WHERE c.instance_id=? AND c.role IN ('user','assistant')"
            params = [instance_id]
            for bound, comparison in ((before, "<"), (after, ">")):
                if bound is not None:
                    where += " AND c.position" + comparison + "?"
                    params.append(bound)
            cursor = None
            if message_page:
                # Cap activity-only stretches as well as visible messages.
                activity_page = 1000
                candidates = db.execute("SELECT c.position,((c.role='user' OR " + reading.VISIBLE_REPLY + ") AND NOT " + ARCHITECTURE_INSTRUCTION + ") AS is_message "
                                        "FROM conversation c LEFT JOIN actions a ON a.id=c.action_id " +
                                        where + " ORDER BY c.position DESC LIMIT ?", (*params, activity_page + 1))
                visible, last_message, last_position = 0, None, None
                for index, candidate in enumerate(candidates):
                    if index == activity_page:
                        cursor = last_position
                        break
                    if candidate["is_message"]:
                        if visible == limit:
                            cursor = last_message
                            break
                        visible += 1
                        last_message = candidate["position"]
                    last_position = candidate["position"]
                if cursor is not None:
                    where += " AND c.position>=?"
                    params.append(cursor)
            display = "CASE WHEN t.resumption_id IS NOT NULL THEN COALESCE(t.reply_text,'') WHEN t.board_text IS NOT NULL THEN t.board_text ELSE CAST(json_extract(t.body_json,'$.content') AS TEXT) END"
            query = "WITH transcript AS (" + CONVERSATION + where + f""")
                SELECT t.id,t.position,t.run_id,t.resumption_id,c.action_id,c.created_at,c.role,t.reply_source_json,
                    json_extract(e.data_json,'$.operation') AS reply_operation_json,{ARCHITECTURE_INSTRUCTION} AS architecture_instruction,
                    substr({display},1,8192) AS text,
                    length({display}) AS characters,
                    json_extract(a.result_json,'$.finish_reason') AS finish_reason,
                    json_extract(a.result_json,'$.content_view.integrity') AS integrity
                FROM transcript t JOIN conversation c ON c.id=t.id LEFT JOIN actions a ON a.id=c.action_id
                LEFT JOIN events e ON e.position=t.resumption_event_position AND e.run_id=t.run_id AND e.kind='run.resume_requested'
                ORDER BY t.position DESC"""
            if not message_page:
                query += " LIMIT ?"
                params.append(limit + 1)
            values = rows(db, query, params)
            if not message_page and len(values) > limit:
                values = values[:limit]
                cursor = values[-1]["position"]
            for value in values:
                origin = value.pop("reply_source_json")
                source = json.loads(origin) if origin else None
                operation = value.pop("reply_operation_json")
                resumption = value.pop("resumption_id")
                if not source and resumption:
                    caller = json.loads(operation) if operation else {}
                    source = self.host.inputs.reply_origin(caller) if caller.get("user_initiated") or caller.get("consumer_id") or caller.get("agent_name") else {"kind": "continuation"}
                if value.pop("architecture_instruction"):
                    source = {"kind": "architecture"}
                value["source"] = source if source and source.get("kind") else None
                value["next_offset"] = 8192 if (value["characters"] or 0) > 8192 else None
            latest = one(db, "SELECT a.input_json,CASE WHEN m.normalized_json IS NOT NULL THEN CASE WHEN json_extract(m.normalized_json,'$.source') IN ('provider','historical_provider') THEN json_extract(m.normalized_json,'$.input_total') END WHEN u.estimated=0 THEN u.input_tokens END AS reported_input FROM runs r JOIN actions a ON a.run_id=r.id LEFT JOIN usage u ON u.id=(SELECT id FROM usage WHERE action_id=a.id ORDER BY created_at DESC,rowid DESC LIMIT 1) LEFT JOIN usage_measurements m ON m.usage_id=u.id WHERE r.instance_id=? AND a.name='model.complete' AND json_extract(a.input_json,'$.purpose')='model' ORDER BY a.created_at DESC,a.rowid DESC LIMIT 1", (instance_id,))
            usage = {"input_tokens": None, "input_limit_tokens": None, "context_window_tokens": None, "estimated": True}
            if latest:
                request = json.loads(latest["input_json"])
                projection = request.get("projection", {})
                reported = latest["reported_input"]
                usage.update(input_tokens=reported if reported is not None else projection.get("input_tokens"),
                    input_limit_tokens=projection.get("budget_tokens"), context_window_tokens=request.get("model", {}).get("context_window_tokens"), estimated=reported is None)
            result = {"items": values, "cursor": cursor, "context_usage": usage}
            if include_usage and not before:
                result["usage_summary"] = self.host.usage.instance(db, project_id, instance_id)
            return result
        return await self.host.store.call(read, transaction="read")

    async def message(self, instance_id: str, project_id: str, entry_id: str, *, offset: int = 0, limit: int = 65536):
        """Read retained text from one conversation entry using Unicode character offsets."""
        from oea.context.store import CONVERSATION
        require(0 <= offset < 2**63 and 1 <= limit <= 65536, "INVALID_REQUEST", "Read a bounded message range")
        def read(db):
            instance = need(db, "instances", instance_id)
            require(instance["project_id"] == project_id, "PERMISSION_DENIED", "Instance belongs to another project")
            return one(db, "WITH entry AS (" + CONVERSATION +
                       "WHERE c.id=? AND c.instance_id=? AND c.role IN ('user','assistant')) "
                       "SELECT substr(CASE WHEN resumption_id IS NOT NULL THEN COALESCE(reply_text,'') WHEN board_text IS NOT NULL THEN board_text ELSE CAST(json_extract(body_json,'$.content') AS TEXT) END,?,?) AS text,"
                       " length(CASE WHEN resumption_id IS NOT NULL THEN COALESCE(reply_text,'') WHEN board_text IS NOT NULL THEN board_text ELSE CAST(json_extract(body_json,'$.content') AS TEXT) END) AS characters FROM entry",
                       (entry_id, instance_id, offset + 1, limit))
        value = await self.host.store.call(read)
        require(value is not None, "NOT_FOUND", "Message is not available in this conversation")
        characters = value["characters"] or 0
        require(offset <= characters, "INVALID_REQUEST", "Message offset is beyond the retained text")
        return {"text": value["text"] or "", "characters": characters,
                "next_offset": offset + limit if offset + limit < characters else None}

    async def mark_read(self, instance_id: str, project_id: str, position: int, *, consumer_id: str | None = None):
        """Advance only this reader's cursor over an actually saved message."""
        consumer = reading.reader(consumer_id)
        require(type(position) is int and 0 <= position < 2**63, "INVALID_REQUEST", "Use a saved conversation position")
        def write(db):
            instance = need(db, "instances", instance_id)
            require(instance["project_id"] == project_id, "PERMISSION_DENIED", "Instance belongs to another project")
            require(position == 0 or one(db, "SELECT 1 FROM conversation WHERE instance_id=? AND position=?", (instance_id, position)),
                    "INVALID_REQUEST", "Read position belongs to another conversation")
            previous = one(db, "SELECT position FROM instance_read_positions WHERE consumer_id=? AND instance_id=?", (consumer, instance_id))
            current = max(position, previous["position"] if previous else 0)
            changed = current > (previous["position"] if previous else 0)
            if changed:
                db.execute("INSERT INTO instance_read_positions VALUES(?,?,?,?) ON CONFLICT(consumer_id,instance_id) DO UPDATE SET position=excluded.position,updated_at=excluded.updated_at", (consumer, instance_id, current, now_ms()))
                event(db, "instance.read", project_id=project_id, session_id=instance["session_id"], instance_id=instance_id,
                      data={"consumer_id": consumer, "position": current})
            return {"instance_id": instance_id, "position": current, "summary": reading.summary(db, instance["session_id"], project_id, consumer)}, changed
        value, changed = await self.host.store.call(write, transaction=True)
        if changed:
            self.host.notify()
        return value

    async def list(self, session_id: str, *, agent_id: str | None = None, cursor: int = 0, limit: int = 25, consumer_id: str | None = None):
        require(type(limit) is int and 1 <= limit <= 100 and type(cursor) is int and 0 <= cursor < 2**63, "INVALID_REQUEST", "Use a bounded page")
        def read(db):
            need(db, "sessions", session_id)
            consumer = reading.reader(consumer_id, required=False)
            query = "SELECT i.rowid AS position,i.*," + (reading.instance_count_sql() if consumer else "NULL") + " AS unread_count FROM instances i JOIN agent_definitions a ON a.id=i.agent_id WHERE i.session_id=? AND i.rowid>? AND i.removed_at IS NULL AND i.purpose='work' AND json_extract(a.config_json,'$.archived_enabled') IS NULL"
            params = [consumer, session_id, cursor] if consumer else [session_id, cursor]
            if agent_id is not None:
                query += " AND i.agent_id=?"
                params.append(agent_id)
            return rows(db, query + " ORDER BY i.rowid LIMIT ?", (*params, limit + 1))
        values = await self.host.store.call(read)
        return {"items": [{**self.view(row), "position": row["position"], "unread_count": row["unread_count"]} for row in values[:limit]],
                "cursor": values[limit - 1]["position"] if len(values) > limit else None}
