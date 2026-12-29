"""Single-owner lifecycle and direct graph execution; no resource scheduler."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path

from oea.tools.gateway import ToolGateway
from oea.artifacts.service import Artifacts
from oea.applications.service import Applications
from oea.applications.business import ApplicationBusiness
from oea.applications.access import PlatformAccess
from oea.budgets.service import Budgets
from oea.catalog.service import Agents, Instances, Projects, Sessions, need
from oea.catalog.configuration_files import ConfigurationFiles
from oea.contracts.configuration import AgentDefinition, RunConfiguration, PROTOCOL_VERSION
from oea.context.store import ContextStore
from oea.contracts.errors import RuntimeFault, require
from oea.security.lock import WorkspaceLock
from oea.models.api import ModelAPI
from oea.models.execution import ModelExecutor
from oea.models.transport import ModelTransport
from oea.storage.persistence import Store, encode, event, now_ms, one, rows
from oea.interfaces.registry import OperationRegistry
from oea.runtime.context import BUILTIN_SCHEMAS, BuiltinTool, RunContext
from oea.runtime.runs import Runs
from oea.security.secrets import SecretVault
from oea.workspace.service import SCHEMAS, FileWrites, LocalTool, WorkspacePaths
from oea.workspace.commands import CommandSessions
from oea.workspace.changes import FileChanges
from oea.orchestration.service import Workflows
from oea.orchestration.registry import AgentGraphs
from oea.collaboration.messages import Messages
from oea.collaboration.boards import Boards
from oea.collaboration.coordination import Coordination, CoordinationTool, COORDINATION_TOOLS, INSTANCE_TOOLS
from oea.collaboration.dependencies import RunDependencies
from oea.storage.events import Events
from oea.storage.result_refs import ResultReferences
from oea.mcp.clients import TOML
from oea.mcp.upstream import UpstreamMCP, UpstreamTool
from oea.stdio.agent import ProcessAgentTool, PROGRAM_TOOL
from oea.skills.service import Skills
from oea.migration.history import ImportedHistory


class Host:
    def __init__(self, state_dir=None, *, model_api=None, allow_commands=False):
        from oea.workspace.paths import resolve_data_dir
        self.root = resolve_data_dir(state_dir)
        self.lock, self.store = WorkspaceLock(self.root), Store(self.root)
        self.definitions, self.active, self.jobs = {}, {}, {}
        self.maintenance, self.reviewing = set(), set()
        self.changed = asyncio.Event()
        self.run_changes = {}
        self.subscribers = {}
        self.opened, self.closing = False, False
        self.vault = None
        self.transport = ModelTransport()
        self.model_api = model_api
        self.models = ModelExecutor(self)
        from oea.models.profiles import ModelProfiles
        self.model_profiles = ModelProfiles(self)
        self.budgets = Budgets(self.store)
        self.command_sessions = CommandSessions(self.root / "commands", on_settle=self._command_settled)
        from oea.workspace.scopes import NativeScopes
        self.native_scopes = NativeScopes(self)
        self.file_changes = FileChanges(self)
        from oea.workspace.lifecycle import WorkspaceLifecycle
        self.workspace_lifecycle = WorkspaceLifecycle(self)
        self.contexts = ContextStore(self.store, redact=self.redact, command_facts=self.command_sessions.facts, file_facts=self.file_changes)
        self.tools = ToolGateway(self.store, authorize=self.authorize, record_usage=self.budgets.tool,
                                 record_progress=self.budgets.progress, redact=self.redact, on_settle=self.on_action_settle,
                                 authorize_intent=self.authorize_intent, on_intent_settle=self.on_intent_settle,
                                 on_dispatch=lambda run_id: self.notify() if run_id in self.subscribers else None)
        self.projects, self.agents, self.sessions, self.instances = Projects(self), Agents(self), Sessions(self), Instances(self)
        self.runs, self.artifacts = Runs(self), Artifacts(self)
        self.applications = Applications(self)
        self.oap = ApplicationBusiness(self)
        self.messages, self.boards = Messages(self), Boards(self)
        from oea.collaboration.members import Members
        self.members = Members(self)
        from oea.collaboration.external_agents import ExternalAgents
        self.external_agents = ExternalAgents(self)
        from oea.collaboration.providers import Providers
        self.providers = Providers(self)
        from oea.collaboration.inputs import Inputs
        self.inputs = Inputs(self)
        self.coordination, self.dependencies = Coordination(self), RunDependencies(self)
        self.events_service = Events(self)
        self.results = ResultReferences(self)
        self.mcp = UpstreamMCP(self)
        self.skills = Skills(self)
        self.history = ImportedHistory(self)
        from oea.plugins.service import Plugins
        self.plugins = Plugins(self)
        from oea.plugins.factory import AgentFactory, FactoryTool
        self.factory = AgentFactory(self)
        self.pending_launches = set()
        self.project_deletion_scopes = {}
        self.workflows = Workflows(self)
        self.agent_graphs = AgentGraphs(self)
        from oea.orchestration.architectures import Architectures
        self.architectures = Architectures(self)
        from oea.orchestration.graphs import compile_agent_graph
        self.agent_graphs.register("default", compile_agent_graph, version="1")
        from oea.orchestration.graphs.manager import compile_manager_graph
        self.agent_graphs.register("manager", compile_manager_graph, version="1")
        self.access = PlatformAccess(self)
        self.registry = OperationRegistry(authorize=self.access.guard, native_caller=self.external_agents.native_caller)
        from oea.peer.service import Peers
        self.peers = Peers(self)
        from oea.budgets.dashboard import UsageCenter
        self.usage = UsageCenter(self)
        self.file_writes = FileWrites()
        self.saver_scope = self.saver = self.graph = None
        for name in ("plugin_options", "create_agent", "build_plugin"):
            self.tools.register(FactoryTool(self, name))
        for name in SCHEMAS:
            self.tools.register(LocalTool(name, resolve_run=self.resolve_workspace, remote=self.remote_workspace, publish=self.artifacts.publish, commands_enabled=allow_commands, file_writes=self.file_writes, image_artifact=self.artifacts.image_for_run, sessions=self.command_sessions, changes=self.file_changes))
        self.tools.register(ProcessAgentTool(self, enabled=allow_commands))
        for name in BUILTIN_SCHEMAS:
            self.tools.register(BuiltinTool(self, name))
        for name in sorted(COORDINATION_TOOLS):
            self.tools.register(CoordinationTool(self, name))
        for area, service, names in (("external_agents", self.external_agents, ("register", "login", "logout", "disconnect", "list")),
                                     ("members", self.members, ("join", "leave", "list", "inbox", "mark_read")),
                                     ("inputs", self.inputs, ("list", "get", "mark_read", "reply")),
                                     ("projects", self.projects, ("create", "get", "list", "update", "delete")),
                                     ("agents", self.agents, ("save", "get", "list", "schema", "check", "probe", "set_archived", "remove", "set_model", "create")),
                                     ("sessions", self.sessions, ("create", "get", "list", "update", "set_archived", "delete", "set_mode", "summary", "unread")),
                                     ("instances", self.instances, ("create", "get", "list", "directory", "history", "message", "mark_read", "remove", "set_model")),
                                     ("runs", self.runs, ("submit", "get", "list", "inspect", "action", "command", "attempts", "response", "result", "resume", "cancel", "confirm_action", "mark_handled")),
                                     ("artifacts", self.artifacts, ("get", "for_run", "read", "list", "candidates", "candidate", "begin_upload", "get_upload", "commit_upload")),
                                     ("workflows", self.workflows, ("create", "get", "list", "update", "schema", "node_types", "validate", "activity", "set_archived", "remove", "restore", "run", "get_run", "list_runs", "inspect", "node_result", "members", "instances", "result", "resume", "cancel")),
                                     ("boards", self.boards, ("create", "get", "list", "set_reader")),
                                     ("budgets", self.budgets, ("create", "get"))):
            for name in names:
                self.registry.register(area + "." + name, getattr(service, name), read_only=name in {"get", "list", "directory", "instances", "schema", "check", "inspect", "action", "command", "attempts", "response", "result", "for_run", "read", "node_types", "get_run", "list_runs", "node_result", "members", "summary", "history", "message", "validate", "activity", "get_upload", "unread", "candidates", "candidate", "inbox"})
        for name in ("send", "get", "list", "mark_read", "unread"):
            self.registry.register("messages." + name, getattr(self.messages, name), read_only=name in {"get", "list", "unread"})
        for name in ("create", "get", "list", "rotate_credential", "set_enabled", "remove", "bind", "bindings"):
            self.registry.register("applications." + name, getattr(self.applications, name), read_only=name in {"get", "list", "bindings"})
        for area, service, names in (("models", self.model_profiles, ("get", "list", "save", "set_credential", "set_enabled", "remove", "probe")),
                                     ("plugins", self.plugins, ("list", "get", "catalog", "install", "update", "set_enabled", "remove", "bind", "configure_component", "build", "export", "sources", "add_source", "refresh_source", "remove_source"))):
            for name in names:
                self.registry.register(area + "." + name, getattr(service, name), read_only=name in {"get", "list", "catalog", "sources"})
        self.registry.register("workspace.edit", self.file_changes.execute)
        self.registry.register("workspace.changes", self.file_changes.inspect, read_only=True)
        self.registry.register("configuration.render", ConfigurationFiles.render, read_only=True)
        self.registry.register("configuration.parse", ConfigurationFiles.parse, read_only=True)
        self.registry.register("host.status", self.status, read_only=True)
        self.registry.register("host.describe", self.describe, read_only=True)
        self.registry.register("host.guide", self.guide, read_only=True)
        self.registry.register("executions.graphs", self.agent_graphs.list, read_only=True)
        for name in ("create", "get", "list", "save", "validate", "publish", "versions", "compare", "bind", "preview", "export", "templates", "node_types", "schema", "adjust", "run", "inspect", "node_result", "status", "remove", "functions"):
            self.registry.register("architectures." + name, getattr(self.architectures, name),
                read_only=name not in {"create", "save", "publish", "bind", "adjust", "run", "remove"})
        self.registry.register("contexts.revoke", self.contexts.revoke)
        self.registry.register("events.list", self.events_service.list, read_only=True)
        self.registry.register("results.read", self.results.read, read_only=True)
        for name in ("save", "register_directory", "get", "inspect", "list", "schema", "discover", "tools", "calls", "call", "call_result", "cancel_call", "confirm_call", "disconnect", "set_credential", "remove", TOML["preview"], TOML["import"]):
            self.registry.register("mcp." + name, getattr(self.mcp, name), read_only=name in {"get", "inspect", "list", "schema", "tools", "calls", "call_result", TOML["preview"]})
        for name in ("summary", "list", "get", "conversation", "usage"):
            self.registry.register("history." + name, getattr(self.history, name), read_only=True)
        for name in ("register", "register_directory", "get", "describe", "list", "schema", "refresh", "set_enabled", "set_scope", "remove", "read", "files"):
            self.registry.register("skills." + name, getattr(self.skills, name), read_only=name in {"get", "describe", "list", "schema", "read", "files"})

    async def __aenter__(self):
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        from oea.contracts.configuration import Execution

        require(not self.opened and not self.closing, "HOST_ALREADY_OPEN", "Host lifecycle has already started")
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock.acquire()
        try:
            await self.store.open()
            needs_migration = await self.store.call(lambda db: one(db,
                "SELECT 1 FROM projects WHERE json_extract(workspace_json,'$.work') IS NOT NULL "
                "UNION ALL SELECT 1 FROM agent_definitions WHERE json_extract(config_json,'$.workspace.work') IS NOT NULL LIMIT 1"))
            require(not needs_migration, "WORKSPACE_MIGRATION_REQUIRED",
                    "Use oea migrate-workspaces on the stopped Host to move private files into managed storage.")
            await self.workspace_lifecycle.recover()
            bindings, protected = await self.store.call(lambda db: (rows(db, "SELECT id,workspace_json,EXISTS(SELECT 1 FROM workspace_file_reads f WHERE f.instance_id=i.id AND f.active=1) AS tracked FROM instances i"),rows(db,"SELECT key,value FROM metadata WHERE key IN ('protected_storage_roots','protected_storage_exceptions')")))
            protected = {row["key"]:json.loads(row["value"]) for row in protected}
            self.protected_storage_roots = tuple(Path(value).resolve() for value in protected.get("protected_storage_roots",()))
            self.protected_storage_exceptions = {identity:tuple(Path(value).resolve() for value in values) for identity,values in protected.get("protected_storage_exceptions",{}).items()}
            require(not any(self.root.is_relative_to(root) for root in self.protected_storage_roots),"STATE_PROTECTION_INVALID","A protected external storage root cannot contain current host state")
            self.file_changes.tracked = {bound["id"] for bound in bindings if bound["tracked"]}
            self.private_workspace_roots = {}
            for bound in bindings:
                self.remember_workspace(bound["id"], json.loads(bound["workspace_json"]))
            self.native_scopes.initialize()
            await self.external_agents.open()
            self.vault = SecretVault(self.root)
            if self.model_api is None:
                self.model_api = ModelAPI(self.transport, secret=self.secret, redact=self.redact)
            await self.model_profiles.open()
            await self.plugins.open()
            definitions = await self.store.call(lambda db: rows(db, "SELECT config_json FROM agent_definitions"))
            self.definitions = {definition.id: definition for definition in (AgentDefinition.model_validate_json(row["config_json"]) for row in definitions) if not definition.removed}
            await self.applications.open()
            await self.mcp.open()
            await self.skills.open()
            self.saver_scope = AsyncSqliteSaver.from_conn_string(str(self.root / "graphs.sqlite"))
            self.saver = await self.saver_scope.__aenter__()
            await self.saver.setup()
            self.graph = self.agent_graphs.resolve(Execution())
            self.opened = True
            await self.plugins.start()
            await self.peers.open()
            await self._recover()
            await self.workflows.open()
            await self.dependencies.open()
            answered = await self.store.call(lambda db: rows(db, "SELECT id FROM input_requests WHERE state='answered' AND applied_at IS NULL"))
            for request in answered:
                await self.inputs.wake(request["id"])
            return self
        except BaseException:
            if self.peers.network:
                await self.peers.close()
            if self.saver_scope is not None and self.saver is not None:
                await self.saver_scope.__aexit__(None, None, None)
            await self.transport.aclose()
            await self.store.close()
            self.lock.release()
            raise

    async def __aexit__(self, *_):
        await self.aclose()

    def assert_open(self):
        require(self.opened and not self.closing, "HOST_CLOSED", "Host cannot accept new work")

    async def status(self):
        from oea import __version__
        from oea.workspace.native import inspect_component
        def read(db):
            return (rows(db, "SELECT state,COUNT(*) AS count FROM runs WHERE state IN ('accepted','running','waiting','needs_review') GROUP BY state"),
                    rows(db, "SELECT state,COUNT(*) AS count FROM workflow_runs WHERE state IN ('accepted','running','waiting','needs_review') GROUP BY state"))
        counts, workflow_counts = await self.store.call(read)
        workflows = {row["state"]: row["count"] for row in workflow_counts}
        active_workflows = workflows.get("running", 0) + len(set(self.workflows.computation_owners.values()) & self.workflows.reviewing)
        workers = set(self.providers.clients.values()) | set(self.peers.projections.workers.values())
        return {"version": __version__, "protocol_version": PROTOCOL_VERSION, "opened": self.opened, "closing": self.closing, "native_component": await inspect_component(),
                "data_dir": str(self.root), "allow_commands": self.tools.providers["exec_command"].commands_enabled,
                "active_executions": len(self.active) + active_workflows,
                "active_agent_executions": len(self.active), "active_workflow_executions": active_workflows,
                "active_provider_executions": sum(len(worker.active_turns) for worker in workers if not worker.closed),
                "active_provider_requests": len(self.providers.wakes) + sum(worker.pending_writes for worker in workers),
                "active_artifact_uploads": len(self.artifacts.receiving),
                "runs": {row["state"]: row["count"] for row in counts}, "workflows": workflows, "engine": "langgraph"}

    def assert_project_inactive(self, project_id):
        from oea.runtime.projects import assert_project_inactive
        assert_project_inactive(self, project_id)

    async def prepare_project_deletion(self, project_id):
        from oea.runtime.projects import prepare_project_deletion
        await prepare_project_deletion(self, project_id)

    def assert_project_available(self, project_id):
        require(project_id not in self.project_deletion_scopes, "PROJECT_DELETING", "Project deletion has revoked new work")

    async def on_project_deleted(self, project_id):
        from oea.runtime.projects import on_project_deleted
        await on_project_deleted(self, project_id)

    async def describe(self, operation: str):
        return self.registry.describe(operation)

    async def guide(self, area: str = "", action: str | None = None):
        """Discover one capability area or the exact current action contract."""
        return self.registry.guide(area, action)

    def redact(self, value):
        return self.vault.redact(value) if self.vault is not None else value

    def secret(self, reference):
        if not reference:
            return ""
        if reference.startswith("env:"):
            value = os.environ.get(reference[4:], "")
            if value:
                self.vault.known_secrets.add(value)
            return value
        require(reference.startswith("vault:"), "SECRET_REFERENCE_INVALID", "Choose an environment or vault secret reference")
        return self.vault.get(reference[6:])

    def register_tool(self, provider):
        self.tools.register(provider)

    def register_graph(self, name, factory, *, version, required_tools=(), required_skills=(), source=None):
        """Bind trusted Python code; saved runs retain the exact version."""
        self.agent_graphs.register(name, factory, version=version, required_tools=required_tools, required_skills=required_skills, source=source)

    def notify(self):
        changed, self.changed = self.changed, asyncio.Event()
        changed.set()

    def run_signal(self, run_id):
        signal = self.run_changes.get(run_id)
        if signal is None:
            signal = self.run_changes[run_id] = asyncio.Event()
        return signal

    def notify_run(self, run_id):
        signal = self.run_changes.pop(run_id, None)
        if signal is not None:
            signal.set()

    def on_action_settle(self, run_id):
        self.file_changes.schedule_gc()
        self.notify()
        self.mcp.after_settle()
        if self.closing or run_id not in self.reviewing or self.tools.has_inflight(run_id) or self.command_sessions.has_live(run_id):
            return
        job = self.jobs.get(run_id)
        if job is not None and not job.done():
            return
        task = asyncio.create_task(self._after_settle(run_id))
        self.maintenance.add(task)
        def finished(completed):
            self.maintenance.discard(completed)
            if not completed.cancelled():
                completed.exception()
        task.add_done_callback(finished)

    async def authorize_intent(self, intent_id, name):
        await self.mcp.authorize_intent(intent_id, name)

    def on_intent_settle(self, intent_id):
        self.notify()
        self.mcp.after_settle()

    async def _after_settle(self, run_id):
        if self.closing or self.tools.has_inflight(run_id) or self.command_sessions.has_live(run_id):
            return
        context = self.active.get(run_id)
        row = await self.store.call(lambda db: one(db, "SELECT * FROM runs WHERE id=?", (run_id,)))
        if row is None:
            self.reviewing.discard(run_id)
            return
        if row["execution_version"] != PROTOCOL_VERSION:
            return
        if row["state"] != "needs_review":
            self.reviewing.discard(run_id)
            return
        if await self._unresolved(run_id):
            return
        await self.store.call(lambda db: db.execute("UPDATE runs SET stopped_at=COALESCE(stopped_at,?) WHERE id=? AND state='needs_review'", (now_ms(), run_id)), transaction=True)
        if row["cancel_requested_at"] is not None:
            changed = await self.finish(run_id, "cancelled", expected_state="needs_review")
            if changed:
                await self._launch_next(row["instance_id"])
        else:
            previous_wait = json.loads(row["wait_json"]) if row["wait_json"] else {}
            changed = await self.finish(run_id, "waiting", wait={**previous_wait, "kind": "confirmation", "prompt": "The original action result is available. Explicitly resume this run to continue."}, expected_state="needs_review")
        if changed and self.active.get(run_id) is context:
            self.active.pop(run_id, None)

    async def _command_settled(self, record):
        run_id = record["run_id"]
        job = self.jobs.get(run_id)
        idle = (job is None or job.done()) and not self.tools.has_inflight(run_id) and not self.command_sessions.has_live(run_id)
        unknown = not record["process_stopped"]
        def write(db):
            run = one(db, "SELECT r.state,r.instance_id,i.project_id,i.session_id FROM runs r JOIN instances i ON i.id=r.instance_id WHERE r.id=?", (run_id,))
            if run is None:
                return False  # Project deletion remains final.
            facts = {key: record.get(key) for key in ("command_session_id", "state", "process_stopped", "exit_code", "termination", "termination_requested", "stopped_at")}
            event(db, "command.settled", project_id=run["project_id"], session_id=run["session_id"], instance_id=run["instance_id"], run_id=run_id, data=facts)
            if unknown and run["state"] not in {"completed", "cancelled"}:
                error = {"code": "OUTCOME_UNCERTAIN", "safe_message": "Command control was lost; inspect the original session before continuing",
                         "evidence_ref": {"action_id": record["action_id"], "command_session_id": record["command_session_id"]}}
                db.execute("UPDATE actions SET state='needs_review',error_json=?,updated_at=? WHERE id=? AND run_id=?", (encode(error), now_ms(), record["action_id"], run_id))
                db.execute("UPDATE runs SET state='needs_review',stopped_at=NULL,error_json=?,updated_at=?,handled_at=NULL WHERE id=?", (encode(error), now_ms(), run_id))
            elif idle and not unknown:
                db.execute("UPDATE runs SET stopped_at=COALESCE(stopped_at,?) WHERE id=? AND state='waiting'", (now_ms(), run_id))
            return True
        if await self.store.call(write, transaction=True):
            if unknown:
                self.reviewing.add(run_id)
            elif idle:
                self.active.pop(run_id, None)
            self.notify_run(run_id)
            self.on_action_settle(run_id)

    async def emit_progress(self, run_id, frame):
        for queue in tuple(self.subscribers.get(run_id, ())):
            if queue.full():
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait({"kind": "resync", "run_id": run_id})
            else:
                queue.put_nowait({**self.redact(frame), "run_id": run_id})

    async def events(self, run_id):
        queue = asyncio.Queue(maxsize=256)
        subscribers = self.subscribers.setdefault(run_id, set())
        subscribers.add(queue)
        try:
            snapshot = await self.runs.get(run_id)
            yield {"kind": "run.snapshot", "run": snapshot, "run_id": run_id}
            while True:
                if snapshot["state"] == "completed":
                    result = await self.runs.result(run_id)
                    yield {"kind": "run.completed", "run_id": run_id, "result": result.model_dump(mode="json")}
                    return
                if snapshot["state"] in {"failed", "cancelled", "needs_review", "waiting"}:
                    yield {"kind": "run." + snapshot["state"], "run_id": run_id, "run": snapshot}
                    return
                frame = await queue.get()
                if frame["kind"] == "host.closed":
                    yield frame
                    return
                if frame["kind"].startswith("run.") or frame["kind"] == "resync":
                    snapshot = await self.runs.get(run_id)
                    if frame["kind"] == "resync":
                        yield frame
                else:
                    yield frame
        finally:
            subscribers.discard(queue)
            if not subscribers:
                self.subscribers.pop(run_id, None)

    async def authorize_model(self, context, *, purpose="model"):
        self.assert_open()
        self.assert_project_available(context.instance["project_id"])
        current = self.definitions.get(context.instance["agent_id"])
        require(current is not None and current.enabled, "AGENT_DISABLED", "Agent is disabled")
        if context.scope.source == "application":
            require(self.applications.current_grant(context.scope).model, "PERMISSION_DENIED", "Application model authorization was revoked")
            current = context.current_definition()
        if context.instance["role"] == "manager" and context.run.get("purpose") != "model_probe":
            session = await self.sessions.get(context.instance["session_id"])
            require(session["mode"] == "collaborative" and current.manager is not None, "MODE_CHANGED", "Manager is no longer enabled")
        self.model_profiles.authorize(context.definition, purpose=purpose)
        saved = (context.definition.summary_model or context.definition.model) if purpose == "summary" else context.definition.model
        require(saved.base_url and saved.model, "MODEL_NOT_CONFIGURED", "Save an endpoint and model before running")
        credential = self.secret(saved.credential_ref)
        require(not saved.credential_ref or credential, "MODEL_NOT_CONFIGURED", "The configured model credential is unavailable")

    async def authorize(self, run_id, name, *, source_path=None):
        self.assert_open()
        context = self.active.get(run_id)
        require(context is not None, "STALE_RUN", "Run no longer owns tool access", run_id=run_id)
        self.assert_project_available(context.instance["project_id"])
        current = self.definitions.get(context.instance["agent_id"])
        require(current is not None and current.enabled, "AGENT_DISABLED", "Agent is disabled")
        if context.scope.source == "application":
            current = context.current_definition()
        if context.instance["role"] == "manager":
            from oea.contracts.configuration import MANAGER_TOOL_NAMES
            require(name in MANAGER_TOOL_NAMES, "PERMISSION_DENIED", "The OEA manager has only fixed management capabilities")
            session = await self.sessions.get(context.instance["session_id"])
            require(session["mode"] == "collaborative" and current.manager is not None, "MODE_CHANGED", "Manager is no longer enabled")
            current = context.current_definition()
        if name == PROGRAM_TOOL:
            require(context.definition.execution.program and context.definition.execution.program == current.execution.program,
                    "PERMISSION_DENIED", "Process program needs its current Agent binding")
            require(self.tools.providers[name].enabled, "PERMISSION_DENIED",
                    "Host process permission is disabled. Ask the controller to confirm user authorization before restarting the idle host with --allow-commands.",
                    details={"required_host_option": "--allow-commands", "restart_required": True},
                    continuation="request_user_authorization")
            return
        context.check_tool_policy(name)
        if name in {"plugin_options", "create_agent", "build_plugin"}:
            self.factory.authorize(context, name)
            return
        if name in COORDINATION_TOOLS:
            require(name in context.coordination_tools(), "PERMISSION_DENIED", "Communication capability is not currently bound")
            return
        if name in BUILTIN_SCHEMAS:
            if name == "read_skill":
                require(context.available_skills(), "PERMISSION_DENIED", "No Skill is currently granted")
            return
        if name.startswith("skill:"):
            binding = context.skill_binding(name[6:])
            require(source_path is None or source_path == str(binding.path), "PERMISSION_DENIED", "Skill evidence belongs to a different source directory")
            return
        if isinstance(self.tools.providers.get(name), UpstreamTool):
            await self.mcp.authorize(context, name)
            return
        before = (*context.definition.tools.local, *context.definition.tools.functions)
        after = (*current.tools.local, *current.tools.functions)
        require(name in before and name in after, "PERMISSION_DENIED", "Tool is not currently granted", run_id=run_id)

    def remember_workspace(self, instance_id, binding):
        roots = tuple(Path(binding[key]).resolve() for key in ("work_dir", "temp_dir") if binding.get(key))
        roots = tuple(root for root in roots if not root.is_relative_to(self.root))
        previous = self.private_workspace_roots.get(instance_id, ())
        if roots:
            self.private_workspace_roots[instance_id] = roots
        else:
            self.private_workspace_roots.pop(instance_id, None)
        return roots != previous

    def protect_workspace(self, paths, instance_id):
        private = tuple(root for owner,roots in self.private_workspace_roots.items() if owner != instance_id for root in roots)
        storage = self.protected_storage_roots
        own = (paths.work_dir,*paths.input_dirs,*((paths.temp_dir,) if paths.temp_dir else ()))
        exceptions = tuple(root for root in self.protected_storage_exceptions.get(instance_id,()) if root in own)
        from oea.workspace.scopes import NativeScope
        return replace(paths, private_directories=private, protected_storage_roots=storage, storage_work_roots=exceptions,
                       native_scope=NativeScope(self.native_scopes, instance_id))

    def remote_workspace(self, run_id):
        context = self.active.get(run_id)
        return context.remote if context else None

    async def resolve_workspace(self, run_id):
        context = self.active.get(run_id)
        require(context is not None, "STALE_RUN", "Run no longer owns this workspace")
        current = context.current_definition()
        paths = self.protect_workspace(context.paths, context.instance["id"])
        project = await self.projects.get(context.instance["project_id"])
        from oea.contracts.configuration import ProjectWorkspace
        if context.scope.source == "application":
            if context.application_project[2] != project["revision"]:
                context.application_project = (ProjectWorkspace.model_validate(project["workspace"]), project["folder"], project["revision"])
            current_workspace = context.current_definition().workspace
        else:
            current_workspace = current.workspace.resolved(ProjectWorkspace.model_validate(project["workspace"]), project["folder"])
        from oea.workspace.environment import intersect_workspace
        paths, settings = intersect_workspace(paths, context.definition.workspace, current_workspace)
        if context.deadline is not None:
            settings = settings.model_copy(update={"command_timeout_seconds": min(settings.command_timeout_seconds, max(.001, (context.deadline - now_ms()) / 1000))})
        context.file_change_enabled = settings.shared_changes
        return paths, settings

    async def revalidate_commands(self, *, agent_id=None, project_id=None, app_id=None, binding_id=None):
        self.native_scopes.configuration_revision += 1
        for context in self.active.values():
            if not (agent_id and context.instance["agent_id"] != agent_id or project_id and context.instance["project_id"] != project_id or app_id and context.scope.app_id != app_id or binding_id and context.scope.binding_id != binding_id):
                context.file_change_enabled = None
        await self.native_scopes.wait_command_launches(agent_id=agent_id,project_id=project_id,app_id=app_id,binding_id=binding_id)
        """Configuration changes revoke affected live command environments."""
        for owner in tuple(self.command_sessions.live.values()):
            run_id = owner["record"]["run_id"]
            context = self.active.get(run_id)
            if context is None or (agent_id and context.instance["agent_id"] != agent_id) or (project_id and context.instance["project_id"] != project_id) or (app_id and context.scope.app_id != app_id) or (binding_id and context.scope.binding_id != binding_id):
                continue
            saved = self.definitions[context.instance["agent_id"]]
            if not saved.enabled or (context.instance["role"] == "manager" and saved.manager is None):
                await self.command_sessions.stop(owner, "permission_changed")
                continue
            try:
                current = context.current_definition()
                paths, settings = await self.resolve_workspace(run_id)
            except RuntimeFault as error:
                if error.code not in {"PERMISSION_DENIED", "REQUIRED_SKILL_UNAVAILABLE"}:
                    raise
                await self.command_sessions.stop(owner, "permission_changed")
                continue
            from oea.workspace.environment import ExecutionEnvironment
            changed = owner["record"]["environment"]["revision"] != ExecutionEnvironment(paths, settings).describe()["revision"]
            if changed or not current.enabled or "exec_command" not in current.tools.local:
                await self.command_sessions.stop(owner, "permission_changed")
        await self.native_scopes.revalidate_programs(agent_id=agent_id,project_id=project_id,app_id=app_id,binding_id=binding_id)

    def launch(self, run_id):
        if self.closing:
            return
        if run_id in self.jobs and not self.jobs[run_id].done():
            self.pending_launches.add(run_id)
            return
        task = asyncio.create_task(self._drive(run_id), name=run_id)
        self.jobs[run_id] = task
        def finished(completed):
            if self.jobs.get(run_id) is completed:
                self.jobs.pop(run_id, None)
            if not completed.cancelled():
                completed.exception()
            self.on_action_settle(run_id)
            if run_id in self.pending_launches:
                self.pending_launches.discard(run_id)
                self.launch(run_id)
        task.add_done_callback(finished)

    async def _drive(self, run_id):
        from langgraph.types import Command
        from langgraph.errors import GraphRecursionError
        from oea.contracts.execution import agent_steps, step_limit_fault
        from oea.orchestration.graphs import AgentGraphContext

        def claim(db):
            run = one(db, "SELECT r.*,(SELECT json_extract(e.data_json,'$.purpose') FROM events e WHERE e.run_id=r.id AND e.kind='run.accepted' ORDER BY e.position LIMIT 1) AS purpose FROM runs r WHERE r.id=?", (run_id,))
            require(run is not None, "NOT_FOUND", "Run does not exist")
            if run["state"] not in {"accepted", "running"}:
                return None
            instance = need(db, "instances", run["instance_id"])
            if instance["active_run_id"] and instance["active_run_id"] != run_id:
                return None
            if run["cancel_requested_at"]:
                return None
            db.execute("UPDATE instances SET active_run_id=? WHERE id=?", (run_id, instance["id"]))
            db.execute("UPDATE runs SET state='running',wait_json=NULL,updated_at=? WHERE id=?", (now_ms(), run_id))
            resumption = one(db, "SELECT * FROM run_resumptions WHERE run_id=? ORDER BY rowid DESC LIMIT 1", (run_id,))
            budget = need(db, "budgets", run["budget_id"])
            started = budget["started_at"] or now_ms()
            if budget["started_at"] is None:
                db.execute("UPDATE budgets SET started_at=? WHERE id=?", (started, budget["id"]))
            policy = json.loads(budget["policy_json"])
            deadline = started + policy["max_elapsed_seconds"] * 1000
            event(db, "run.started", project_id=instance["project_id"], session_id=instance["session_id"], instance_id=instance["id"], run_id=run_id)
            scope = self.applications.scope(db, instance["session_id"])
            project = need(db, "projects", instance["project_id"]) if scope.source == "application" else None
            return run, instance, resumption, deadline, policy, scope, project

        claimed = await self.store.call(claim, transaction=True)
        if claimed is None:
            return
        run, instance, resumption, deadline, budget_policy, scope, project = claimed
        graph = config = None
        try:
            definition = RunConfiguration.model_validate_json(run["config_json"])
            if scope.source == "application":
                self.applications.current_grant(scope)
            graph = await self.agent_graphs.resolve_execution(definition.execution, instance["project_id"],
                allow_trusted=scope.source != "application" or self.applications.current_grant(scope).trusted_extensions)
            paths = self.protect_workspace(WorkspacePaths.for_instance(definition.workspace, instance["id"], run_id, self.root,
                binding=json.loads(instance["workspace_json"]), scope=scope), instance["id"])
            paths.materialize()
            await self.store.call(lambda db: db.execute("UPDATE instances SET workspace_json=? WHERE id=?", (encode(paths.as_dict()), instance["id"])), transaction=True)
            self.private_workspace_roots.pop(instance["id"], None)
            context = RunContext(self, run, instance, definition, paths, resumption=resumption, deadline=deadline, scope=scope, project=project)
            if definition.remote_workspace:
                await self.peers.workspace.attach(context)
            self.active[run_id] = context
            await self.mcp.bind(context)
            self.notify()
            effective = json.loads(resumption["execution_limits_json"]).get("effective", {}) if resumption else {}
            steps = effective.get("max_steps", agent_steps(definition.execution, budget_policy))
            config = {"configurable": {"thread_id": run_id}, "recursion_limit": steps}
            snapshot = await graph.aget_state(config)
            repair_codes = {"EMPTY_OUTPUT", "OUTPUT_TRUNCATED", "MODEL_REFUSED", "DELIVERY_MISSING", "DELIVERY_INVALID", "REQUIRED_TOOL_UNUSED", "REQUIRED_SKILL_UNUSED"}
            failure = json.loads(resumption["failure_json"]) if resumption and resumption["failure_json"] else {}
            if definition.execution.graph == "default" and definition.execution.architecture is None and failure.get("code") in repair_codes and "deliver" in snapshot.next:
                config = await graph.aupdate_state(config, {"decision": "program" if definition.execution.program else "model"},
                    as_node="wait" if definition.execution.program else "observe")
                snapshot = await graph.aget_state(config)
            interrupts = [value for task in snapshot.tasks for value in task.interrupts]
            if interrupts:
                require(resumption is not None and resumption["interrupt_id"] == interrupts[0].id,
                        "INPUT_REQUIRED", "The original graph is waiting for its matching reply")
                value = Command(resume={"request_id": resumption["id"]})
            else:
                value = None if snapshot.next else {"run_id": run_id, "instance_id": instance["id"]}
                if snapshot.values.get("result_ref"):
                    await self.finish(run_id, "completed")
                    return
                if resumption and not resumption["interrupt_id"] and (json.loads(resumption["input_json"]) is not None or resumption["failure_json"] is not None or resumption["source_message_id"] is not None):
                    await context.apply_reply(snapshot.values, {"request_id": resumption["id"]})
            remaining = (deadline - now_ms()) / 1000
            require(remaining > 0, "BUDGET_EXHAUSTED", "Work elapsed-time budget is exhausted")
            async with asyncio.timeout(remaining):
                result = await graph.ainvoke(value, config, context=AgentGraphContext(context))
            if result.get("__interrupt__"):
                interruption = result["__interrupt__"][0]
                wait = await self.inputs.arm(run_id, {**interruption.value, "interrupt_id": interruption.id})
                await self.finish(run_id, "waiting", wait=wait)
                if wait.get("kind") == "runs":
                    self.dependencies.watch(run_id, wait)
                if wait.get("approval_id") and context.remote and self.peers.network:
                    self.peers.network.task(self.peers.workspace.resume(context.remote.peer_id, run_id, wait["approval_id"]))
            else:
                await self.finish(run_id, "completed")
        except asyncio.CancelledError:
            await self.tools.cancel(run_id)
            row = await self.store.call(lambda db: need(db, "runs", run_id))
            pending = await self._unresolved(run_id)
            error = None if row["cancel_requested_at"] else RuntimeFault("HOST_CLOSED", "Execution stopped with the owned host; its checkpoint and evidence remain")
            await self.finish(run_id, "needs_review" if pending else "cancelled" if row["cancel_requested_at"] else "failed", error=error)
        except Exception as error:
            await self.tools.cancel(run_id)
            fault = error if isinstance(error, RuntimeFault) else RuntimeFault("BUDGET_EXHAUSTED", "Work elapsed-time budget is exhausted") if isinstance(error, TimeoutError) else RuntimeFault("EXECUTION_FAILED", "Graph execution failed", details={"cause": type(error).__name__})
            if isinstance(error, GraphRecursionError):
                saved = await graph.aget_state(config)
                fault = step_limit_fault(steps, definition.execution.graph, definition.execution.graph_version, saved.config, run_id=run_id)
            elif graph is not None and config is not None:
                saved = await graph.aget_state(config)
                fault.identity["evidence_ref"] = {**(fault.identity.get("evidence_ref") or {}), "checkpoint": saved.config}
            fault.identity.update(run_id=run_id, instance_id=instance["id"])
            if fault.code in {"BUDGET_EXHAUSTED", "EXECUTION_STEP_LIMIT"}:
                await self.store.call(lambda db: self.budgets.annotate_stop(db, run_id, fault))
            await self.finish(run_id, "needs_review" if await self._unresolved(run_id) else "failed", error=fault)
        finally:
            if not self.tools.has_inflight(run_id) and not self.command_sessions.has_live(run_id):
                self.active.pop(run_id, None)
            if not self.closing:
                await self._launch_next(instance["id"])

    async def _unresolved(self, run_id):
        return await self.store.call(lambda db: one(db, "SELECT 1 FROM actions WHERE run_id=? AND (state='needs_review' OR state='dispatched' AND side_effects!='none') LIMIT 1", (run_id,)))

    async def finish(self, run_id, state, *, error=None, wait=None, expected_state=None):
        if state not in {"waiting", "needs_review"}:
            await self.command_sessions.stop_run(run_id)
            remote = self.remote_workspace(run_id)
            if remote and remote.started_command:
                try:
                    await remote.request("workspace.stop", {})
                except RuntimeFault as fault:
                    state, error = "needs_review", fault
        locally_stopped = not self.tools.has_inflight(run_id) and not self.command_sessions.has_live(run_id)
        def write(db):
            run = need(db, "runs", run_id)
            if run["state"] in {"completed", "cancelled"} or expected_state is not None and run["state"] != expected_state:
                return False
            unresolved = one(db, "SELECT 1 FROM actions WHERE run_id=? AND (state='needs_review' OR state='dispatched' AND side_effects!='none') LIMIT 1", (run_id,))
            if state == "completed":
                require(run["result_json"] is not None, "DELIVERY_MISSING", "Graph ended without a persisted delivery")
                require(not unresolved, "OUTCOME_UNCERTAIN", "Inspect unresolved effects before completing this run")
            if state == "waiting" and run["state"] == "needs_review" and unresolved:
                return False
            instance = need(db, "instances", run["instance_id"])
            handling_update = ",handled_at=NULL" if state in {"waiting", "failed", "needs_review"} else ""
            db.execute("UPDATE runs SET state=?,error_json=?,wait_json=?,stopped_at=?,updated_at=?" + handling_update + " WHERE id=?",
                       (state, encode(self.redact(error.as_dict())) if error else None, encode(wait) if wait else None,
                        now_ms() if locally_stopped and not unresolved else None, now_ms(), run_id))
            if state in {"completed", "cancelled"}:
                self.inputs.close(db, run_id=run_id)
            if state not in {"waiting", "needs_review"}:
                db.execute("UPDATE instances SET active_run_id=NULL WHERE id=? AND active_run_id=?", (instance["id"], run_id))
            event(db, "run." + state, project_id=instance["project_id"], session_id=instance["session_id"], instance_id=instance["id"], run_id=run_id,
                  data={"state": state, "error": self.redact(error.as_dict()) if error else None, "wait": wait})
            following = self.messages.accept_pending(db, instance) if state in {"completed", "failed", "cancelled"} and locally_stopped and not unresolved else None
            binding = None
            if self.peers.connections and run["origin_peer_id"] and (agent := self.definitions.get(instance["agent_id"])) and agent.remote_workspace:
                binding = one(db, "SELECT remote_peer_id FROM remote_agent_bindings WHERE agent_id=?", (agent.id,))
            return run["workflow_run_id"] or True, instance["id"], following, locally_stopped and not unresolved, binding
        transition = await self.store.call(write, transaction=True)
        if not transition:
            return False
        changed, instance_id, following, stopped, binding = transition
        if binding and self.peers.network:
            self.peers.network.task(self.peers.chat.publish_result(binding["remote_peer_id"], run_id))
        if self.peers.connections and (context := self.active.get(run_id)) and context.scope.source == "platform":
            self.peers.chat.changed(context.instance["session_id"])
            origin = context.run.get("origin_peer_id")
            if origin in self.peers.connections:
                self.peers.network.task(self.peers.connections[origin].call("control.changed", {}))
        if instance_id in self.workspace_lifecycle.deferred and stopped:
            try:
                await self.store.call(lambda db: self.workspace_lifecycle.settle(db, instance_id))
            except RuntimeFault as error:
                await self.store.call(lambda db: event(db, "workspace.archive_pending", instance_id=instance_id,
                                                      run_id=run_id, data={"code": error.code}), transaction=True)
        if state == "needs_review":
            self.reviewing.add(run_id)
        else:
            self.reviewing.discard(run_id)
        self.notify_run(run_id)
        if state == "waiting":
            await self.inputs.ready(run_id=run_id)
        if isinstance(changed, str):
            self.workflows.notify(changed)
        self.notify()
        await self.emit_progress(run_id, {"kind": "run." + state, "state": state})
        job = self.jobs.get(run_id)
        if following and not self.closing and (job is None or job.done()):
            await self._launch_next(instance_id)
        return True

    async def _launch_next(self, instance_id):
        row = await self.store.call(lambda db: one(db, "SELECT r.id FROM runs r JOIN instances i ON i.id=r.instance_id WHERE r.instance_id=? AND r.state='accepted' AND i.active_run_id IS NULL ORDER BY r.rowid LIMIT 1", (instance_id,)))
        if row:
            self.launch(row["id"])

    async def _recover(self):
        commands = await self.store.call(lambda db: rows(db,
            "SELECT a.id,a.run_id,a.state FROM actions a JOIN runs r ON r.id=a.run_id "
            "WHERE a.name='exec_command' AND r.state IN ('running','waiting','needs_review') AND ("
            "(a.state='completed' AND json_extract(a.result_json,'$.state') IN ('starting','running')) OR "
            "(a.state IN ('dispatched','needs_review') AND a.result_json IS NULL AND r.execution_version=?))", (PROTOCOL_VERSION,)))
        unknown_commands, exited_commands = [], []
        for command in commands:
            if command["state"] != "completed":
                result = self.command_sessions.exited_result(command["id"], command["run_id"])
                if result is not None:
                    exited_commands.append((command, result))
                continue
            try:
                saved = self.command_sessions.load(command["id"], command["run_id"])
            except RuntimeFault as error:
                if error.code != "COMMAND_NOT_FOUND":
                    raise
                saved = {"state": "unknown"}
            if saved["state"] == "unknown":
                unknown_commands.append(command)
        def recover(db):
            for command, result in exited_commands:
                self.tools.commit_owned(db, command["id"], command["run_id"], result)
            for command in unknown_commands:
                error = {"code": "OUTCOME_UNCERTAIN", "safe_message": "Command ownership was lost; inspect its saved output before continuing",
                         "action_id": command["id"], "command_session_id": command["id"]}
                db.execute("UPDATE actions SET state='needs_review',error_json=?,updated_at=? WHERE id=?", (encode(error), now_ms(), command["id"]))
                db.execute("UPDATE runs SET state='needs_review',error_json=?,updated_at=?,handled_at=NULL WHERE id=?", (encode(error), now_ms(), command["run_id"]))
                event(db, "action.needs_review", run_id=command["run_id"], data={"action_id": command["id"], "error": error})
            interrupted = rows(db, "SELECT * FROM actions WHERE state='dispatched'")
            for action in interrupted:
                model = action["name"] == "model.complete"
                unknown = action["side_effects"] != "none"
                error = {"code": "OUTCOME_UNCERTAIN" if unknown else "MODEL_OUTCOME_UNKNOWN" if model else "TOOL_INTERRUPTED",
                         "safe_message": "Host restart requires checking the original invocation", "action_id": action["id"]}
                db.execute("UPDATE actions SET state=?,error_json=?,updated_at=? WHERE id=?",
                           ("needs_review" if unknown else "failed", encode(error), now_ms(), action["id"]))
                db.execute("UPDATE usage SET state='needs_review' WHERE action_id=? AND state='reserved'", (action["id"],))
                db.execute("UPDATE runs SET handled_at=NULL,updated_at=? WHERE id=? AND handled_at IS NOT NULL", (now_ms(), action["run_id"]))
                event(db, "model.failed" if model else "action.needs_review" if unknown else "action.failed", run_id=action["run_id"], intent_id=action["intent_id"], data={"action_id": action["id"], "error": error})
            return rows(db, "SELECT id,instance_id,state FROM runs WHERE state IN ('accepted','running','needs_review') ORDER BY rowid")
        pending = await self.store.call(recover, transaction=True)
        for run in pending:
            if run["state"] == "needs_review":
                self.reviewing.add(run["id"])
                await self._after_settle(run["id"])
                continue
            if await self._unresolved(run["id"]):
                await self.finish(run["id"], "needs_review", error=RuntimeFault("OUTCOME_UNCERTAIN", "Inspect the original unresolved actions"))
            else:
                self.launch(run["id"])

    async def aclose(self):
        if self.closing:
            return
        self.closing = True
        await self.peers.close()
        await self.usage.close()
        await self.providers.close()
        await self.artifacts.aclose()
        await self.dependencies.aclose()
        await self.workflows.aclose()
        pending = tuple(self.jobs.values())
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await self.mcp.aclose()
        await self.tools.aclose()
        await self.command_sessions.close()
        await self.file_changes.aclose()
        await asyncio.gather(*tuple(self.maintenance), return_exceptions=True)
        self.active.clear()
        for run_id in tuple(self.subscribers):
            await self.emit_progress(run_id, {"kind": "host.closed"})
        if self.saver_scope is not None:
            await self.saver_scope.__aexit__(None, None, None)
        self.agent_graphs.compiled.clear()
        await self.transport.aclose()
        await self.store.close()
        self.lock.release()
        self.opened = False
        for signal in self.run_changes.values():
            signal.set()
        self.run_changes.clear()
        self.notify()
