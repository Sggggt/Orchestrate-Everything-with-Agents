# catalog module interface

The single management entry point for projects, Agent definitions, sessions and instances. `configuration_files.py` provides the shared, side-effect-free TOML Workspace renderer/parser registered as `configuration.render` and `configuration.parse`; typed values still save through the original project or Agent operations.

In 5.0.0 `projects.create` accepts optional `visibility` (`shared` or `private`). The default is `private`. Read the current project revision before changing [sharing rules](../peer/README.md). The ordinary update operation cannot change visibility, selected devices or approval settings.

Source: [src/oea/catalog/](../../src/oea/catalog/)

## Python interface

- `catalog/service.py`: `need(db, table, identity)`
- `catalog/service.py`: `Projects`
  - `async create(self, name: str, *, folder: Path | None=None, project_id: str | None=None, workspace: ProjectWorkspace | None=None, visibility: ProjectVisibility="private")`
  - `async get(self, project_id: str)`
  - `async update(self, project_id: str, name: str, *, workspace: ProjectWorkspace | None=None, folder: Path | None=None, expected_revision: int | None=None)`
  - `async delete(self, project_id: str, confirm_name: str, idempotency_key: str)`
  - `async list(self, *, cursor: int=0, limit: int=25)`
- `catalog/service.py`: `Agents`
  - `async save(self, definition: AgentDefinition, *, expected_revision: int | None=None)`
  - `async get(self, agent_id: str)`
  - `async list(self, project_id: str, *, cursor: int=0, limit: int=25, include_removed: bool=False, archived: bool=False)`
  - `async schema(self)`
  - `async set_model(self, agent_id: str, project_id: str, model_ref: str | None, expected_revision: int, *, role="main")`
  - `async create(self, definition: AgentDefinition, idempotency_key: str)`
  - `async check(self, agent_id: str, *, project_id: str | None=None)`
  - `async probe(self, agent_id: str, session_id: str, idempotency_key: str, *, role: Literal['main', 'manager']='main', model_ref: str | None=None)` accepts an independent model-connection probe and returns its original RunHandle. Read results and usage through runs.
  - `async set_archived(self, agent_id: str, project_id: str, expected_revision: int, archived: bool)` archives an idle Agent or restores its prior enabled state.
  - `async remove(self, agent_id: str, project_id: str, expected_revision: int)` permanently removes an archived registration and its managed platform workspaces.
- `catalog/service.py`: `Sessions`
  - `async create(self, project_id: str, name: str='Session', *, session_id: str | None=None)`
  - `async get(self, session_id: str)`
  - `async update(self, session_id: str, project_id: str, name: str)`
  - `async set_archived(self, session_id: str, project_id: str, archived: bool)`
  - `async delete(self, session_id: str, project_id: str)` permanently retires an archived session and removes its managed workspaces.
  - `async summary(self, session_id: str, project_id: str, *, consumer_id: str | None=None)`
  - `async list(self, project_id: str, *, archived: bool | None=None, cursor: int=0, limit: int=25)`
  - `async set_mode(self, session_id: str, mode: str, expected_epoch: int)`
- `catalog/service.py`: `Instances`
  - `async create(self, session_id: str, agent_id: str, *, name: str | None=None, role: str='main', model_ref: str | None=None)`
  - `view(self, row)`
  - `async remove(self, instance_id: str, project_id: str)` deletes a platform instance and its managed workspace without an archive step.
  - `async get(self, instance_id: str)`
  - `async history(self, instance_id: str, project_id: str, *, before: int | None=None, after: int | None=None, limit: int=25, message_page: bool=False)`
  - `async message(self, instance_id: str, project_id: str, entry_id: str, *, offset: int=0, limit: int=65536)`
  - `async list(self, session_id: str, *, agent_id: str | None=None, cursor: int=0, limit: int=25, consumer_id: str | None=None)`

## Dependencies and boundaries

Agent `removed` and `archived_enabled` are read-only. Archiving withdraws registration and records the previous enabled state. Use `agents.list(archived=True)` for Trash or `include_removed=True` to include permanent removals. Ordinary save cannot reactivate either state. Use the current revision to restore or delete. Existing graph references remain intact. A shared Agent with instances in other projects cannot be retired through one project.

Dependencies: context, contracts, storage, workspace.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

## Project and session management

`projects.update(project_id, name)` renames only the project without moving directories. Projects support permanent deletion, not archive/restore. `projects.delete(project_id, confirm_name, idempotency_key)` requires the exact current name and a stable key for rereading the original receipt. After recreating the same project ID, an old key still returns only its old receipt and never deletes the new project. Reusing a key with a different confirmation name returns `IDEMPOTENCY_CONFLICT`. Responses omit the retired archived field; its physical column remains for stored state but no longer limits operations.

Permanent deletion deregisters all project platform records: Agent definitions, sessions, instances, Runs, workflows, messages, context, actions, usage, artifact registrations, graph checkpoints and imported project history. Other projects, global definitions and shared content still referenced elsewhere remain. Managed project workspaces and their archives are deleted after commit. Original project directories, custom external work directories, artifact files and offline backups remain. Mixed-project migration snapshot manifests remain as backup metadata.

After name confirmation, deletion takes priority over historical execution and accounting state. The kernel withdraws new work and capability calls, cancels project-local execution, uploads, discovery and control calls, then commits deletion. needs_review, unsettled usage and suspended records are deregistered without inventing success or settlement. External effects already issued may not roll back. Late tool results return `OWNER_DELETED` without recreating receipts. Aggregate deletion uses one SQLite transaction with foreign keys enabled; blocked cross-aggregate references roll the transaction back. Receipts count deregistered unresolved actions/usage without claiming their actual settlement amounts.

Associated Agent and `workflow:` LangGraph checkpoints and writes are cleaned as well. Cross-database cleanup metadata stays temporarily on the original deletion receipt event and is removed when complete. After interruption, continue with the original project name and key rather than repeating business actions under another key. Source files and other projects' checkpoints remain intact.

`sessions.update(session_id, project_id, name)` renames a session in its project. `sessions.set_archived(session_id, project_id, archived)` archives or restores it. Archiving preserves instances, conversations, Runs and artifacts; restore before creating instances, and accepted work is not cancelled. `sessions.list` filters active/trash pages in the database with archived=False/True and bounded cursors. Omission returns active and archived sessions. Deleted sessions keep historical receipts and cannot be restored.


## Configuration, identity and checks

`agents.save` saves complete six-element configuration. With expected_revision it compares revisions and returns `REVISION_CONFLICT` when stale. An Agent's project cannot change across revisions. Names, enabled state and capabilities use this same save entry point.

Creating an instance with the same session, Agent, name and role returns a stable identity, regardless of Agent renaming or configuration revision. Independent names identify independent instances. Work directories are fixed on execution, not created by management-list operations.

Business manager creation additionally requires collaborative mode, a configured manager, at least two existing ordinary business instances of the same Agent/session and no existing manager. Workflow instances and isolated model probes do not count and are absent from business instance lists and communication. An existing manager remains available when ordinary-instance count falls and may replenish instances. Unfinished manager work blocks switching the session to direct mode.

`agents.check` inspects saved configuration and locally observable readiness without calling models, connecting upstream MCP, executing tools or creating sessions, instances, Runs or directories. Workspace preview uses the same project-directory inheritance as execution without persisting inherited values into the definition. configuration_only and connection_verified:false do not prove model connectivity, real work or business results.

Lists use integer cursors and pages of 1..100 items, within SQLite signed 64-bit cursor bounds. Session, Agent and instance lists preserve project/session ownership; historical reads remain available after archive.

## Read state

`sessions.unread(session_id, project_id, consumer_id=None)` returns group-chat unread totals, per-Agent instance unread totals, instance counts and revision for the current reader. Aggregation covers the complete session regardless of instance pagination. With a reader identity, `sessions.summary` includes the same unread projection; `instances.list` supplies per-instance unread_count.

`instances.mark_read(instance_id, project_id, position, consumer_id=None)` advances only that reader's durable cursor. The position must belong to the instance. Repeated/earlier positions never move backwards or clear other instance/group unread counts. Counts include assistant messages with text, not empty tool activity. A missing first cursor counts from zero rather than assuming history is read.

`instances.history` pages previews by conversation position. With message_page, page size counts visible messages and includes folded activity within that range. Use after for incremental reads and the returned cursor as the next before position. Pass long-text next_offset to `instances.message` to read the same message using Unicode-code-point offsets within its original instance/project.

HTTP and MCP derive consumer_id from the connection; an explicit parameter cannot impersonate another reader. Response revision follows that session's event position, and the frontend discards older asynchronous count responses.

Models are user-owned API Box references. Declarations contain no inline endpoint or credential configuration. Main instance overrides are saved through `instances.set_model`; managers follow the Agent default unless an independent role reference is selected in settings. See [API Box](../models/README.md) and [plugins](../plugins/README.md).

instances.directory is a paginated supervisor view for ordinary, manager and workflow instances. Its optional session_id restricts every page to one session after validating project ownership. The overview always supplies the selected session; omitting the field retains explicit project-wide supervision. It excludes applications and probes and is separate from ordinary session membership. workflows.instances provides the engine-owned node/helper view. Workflow instances have no ordinary model override, direct submission or deletion entry; use workflow control and original input/confirmation waits.
