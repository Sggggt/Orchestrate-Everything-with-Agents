# workspace module interface

Directory authorization, native execution, command sessions, patches and media reads share one tool gateway. Source: [src/oea/workspace/](../../src/oea/workspace/).

| File | Responsibility |
| --- | --- |
| paths.py | Local state/installation layout and safe child paths |
| environment.py | WorkspacePaths, effective environments, toolchain discovery and unified launch |
| lifecycle.py | Managed directory moves, rollback journal and post-commit removal |
| scopes.py | Owned-process permission revalidation and short transitions before private directory creation or recovery |
| native.py | Component location/version, separate control channel and observed termination receipts |
| commands.py | Durable command sessions, incremental output, input, timeouts, termination and original logs |
| patches.py | Same-file compare-and-write, unique-context patches and revision conflicts |
| worker.py | File operations inside the same native boundary, returning captured results to the Host |
| media.py | Type, dimensions and hash checks for captured images |
| service.py | Thin local tool adapters, including managed reads and drafts |
| changes.py | Scoped file observations, owned mutation receipts, private drafts and reference cleanup |
| file_io.py | Stable content snapshots and a handle-validated, attribute-only metadata broker |

ProjectWorkspace supplies project directory, shell, environment and network defaults. Workspace.resolved builds a Run snapshot, intersected with current grants at execution. Revocation stops affected live commands; old stdin cannot expand authority. Waiting Runs retain command ownership and the instance's single-writer boundary.

Each command creates a native process tree on demand, without a resident container or second Host. Intent is persisted first; yielding does not terminate the process. runs.command reads original logs after completion. Ownership loss on restart preserves unknown outcomes without restarting commands.

Missing external private directories retain their logical exclusion without being passed as nonexistent native deny paths. Before OEA creates or restores a private directory, it stops affected owned commands and stdio programs and waits for short file workers to finish, using their actual filesystem policies, including runtime read grants. Only confirmed stops allow private material to be created; unrelated instances continue running. Existing private directories remain native exclusions. External software that restores these managed directories outside OEA must stop the Host first: there is no background filesystem watcher providing instantaneous isolation for such external changes.

If a command exits before its action receipt commits, the Host can complete the original receipt. Database-open failure permits one such completion attempt. After restart, reconcile the command session/output against original action, Run ownership and saved exit facts. Exit code, logs and truncation retain original session values; an already committed receipt remains authoritative.

Command sessions own current process lifecycle metadata. The Host can inject compact read-only facts into Context after verifying original Run/command ownership, retaining session identity, Run, generation, state, exit code, stop facts and termination reason. Reads neither consume output, wait for commands nor probe processes to infer results. Historical tool receipts retain their original observation rather than being rewritten with terminal facts.

command.settled records termination on the original session. Ownership loss remains unknown; cancellation requests and external-action confirmation cannot replace native stop observation. Exit, nonzero exit and capture truncation retain distinct meanings. Compacting context records does not launch, input to, cancel or replay a command.

Same-file locking covers only that file. Commands and external editors must coordinate shared files. Explicit shares/pre-existing hard links are not independent file objects. Patches reject linked-file writes; the native backend enforces actual file/network boundaries.

The default user root is ~/.oea with state under data/. OEA_HOME can select an absolute local root; oea paths only reports locations. PlatformClient connects to an existing Host. State, builds and mutable caches remain outside source and synchronized directories.

Exact parameters come from the shared registry. Dependencies are contracts, security, stdio, tools and the [native component](../native/README.md).

## Archival and permanent removal

The active instance binding stays stable. Archiving moves a managed platform directory to the same relative path under `<data_dir>/archive/`. The directory returns only when both its session and Agent are active. Accepted work can finish before its directory moves. Restoring a session created by an older version also works when its files are still at their original location.

Direct instance deletion and permanent removal from Trash delete active and archived managed directories. Project deletion additionally clears its owned workflow and application conversation directories. External bindings, source directories and backups are excluded. If a file is locked, release it and retry the original operation. The Host also retries committed cleanup on startup.

## Workspace settings and config.toml

Agent settings expose three controls: read-only access (`host` or `configured`), network access (allowed by default), and write access (`project` or `configured`). Project settings contain the project name, source-directory binding and data-location display; they do not expose default permission controls or the workspace configuration editor. Saving project details preserves existing workspace defaults. New ordinary configurations use the host development environment and host reads. Writes default to custom directories with no business-directory grant until explicitly configured; private work, output and temporary directories stay writable. Selecting project write access grants the bound project directory. Project and custom write modes are mutually exclusive; switching modes preserves the inactive directory lists without granting them.

The **Configuration file** entry in Agent settings opens an editable `config.toml` with a `[workspace]` table. It supports comments, import and download. Shell, environment overrides, private directory roots, exclusions, monitoring and command limits are edited there. `configuration.render` and `configuration.parse` reuse the typed Workspace or ProjectWorkspace contract; parsing in the browser only updates the Agent settings draft. Saving the Agent applies it with the current revision and authorization checks. The SDK still supports explicit project workspace updates. A file does not become active merely because it was downloaded or edited externally. No filesystem watcher or second configuration store is introduced.

An Agent's omitted fields retain project inheritance. An explicit `write_scope="configured"` uses that Agent's own write lists, including an empty list that grants no business writes. Existing records without the field retain their previous directory-inheritance behavior. Ordinary permission edits preserve hidden configuration. Binding or changing a project folder uses `projects.update(folder=..., expected_revision=...)`, does not move files, and revalidates affected command permissions. Application calls continue to require explicit configured write grants.

Permission narrowing also stops affected owned stdio program trees through the same native-scope registration and actual stopped receipts. Project-folder changes and project/custom write-mode revocation cannot leave an old program writing with its previous grant. Unrelated Agents, projects and application bindings remain scoped independently. Newly added explicit denied directories conservatively rebuild the owning program boundary because the SDK can provide implicit system read roots beyond the host's positive path list; no SDK baseline is duplicated or polled.

```toml
[workspace]
read_scope = "host"
environment_mode = "host"
network = "allow"
write_scope = "configured"
writable_directories = []

[workspace.environment]
# Optional development environment overrides.
```

The file entry follows the editable, sectioned configuration approach in the [Codex configuration guide](https://learn.chatgpt.com/docs/config-file/config-basic). The compact interface and explicit scopes also draw on [Claude Code settings](https://code.claude.com/docs/en/settings), which use JSON rather than TOML. OEA retains its own project/Agent inheritance and permission contracts.

## Managed shared-file awareness

`edit_file(operation="read", path=...)` reads an authorized UTF-8 file and automatically retains its revision when it belongs to an enabled shared business directory. `open` prepares a private draft; `write` appends content or replaces unique context hunks, `read`/`diff` page the draft, and `commit` checks its original baseline before writing. Writes require current target write permission. Private files and disabled shared monitoring remain editable through the same tool. `shared_changes` defaults to lazy enabled operation; no active objects means no filesystem probes or background polling.

Small `apply_patch` edits keep their single-call path and automatically check active baselines. An explicit `expected_sha256` remains the original current-content condition and takes priority over an implicit observation baseline; it grants no path or tool permission and a wrong hash still conflicts. Managed writes and their original action receipts commit inside the existing short per-file boundary. A changed baseline preserves a conflict draft. If the original hunks no longer form a candidate, the draft is explicitly `not_materialized`: `read(view="proposal")` recovers the original action arguments, and commit is refused until an explicit edit reconstructs the candidate. The Agent can inspect current content, coordinate and merge without defaulting to human approval. If an external writer changes the target after the managed write, the actual write and the later unknown observation remain separate facts; no automatic rollback replaces the other writer's work. `undo` is a new conditional reverse edit, not an unconditional restore.

File identity and content fingerprints are separate. A managed owner is established by its original Agent/instance/Run/action, never by a matching hash or a command timing window. A detected Shell or external change has an unknown writer. A known owner outside current collaboration permissions is not visible, and event details cannot bypass that boundary. OAP and workflow families retain their existing isolation and communication rules.

Live observations cover `edit_file` reads/open, `apply_patch` baselines and direct `view_image(path)` capture. Image metadata and hash come from that same capture; reading an immutable `artifact_id`, publishing an artifact or verifying output candidates does not automatically track the original path. Shell search and arbitrary script read sets are not observed. Shared substantive text reads should therefore use the managed reader before relying on a revision for later edits. Searches can continue to use Shell.

External checks inspect only active references, unresolved facts and live drafts. The Host opens attribute-only handles, verifies their actual final path against current grants and private/backup exclusions, and reads identity/change stamps from the same handle. Unchanged files start no native worker and are not rehashed. Changed content is read through the configured native environment. Windows uses FileBasicInfo.ChangeTime; Linux uses ctime. Metadata is a change hint, not proof of a complete external event stream. Unavailable observations remain unknown rather than pretending a modification or a business failure.

Current facts are bounded runtime observations near the request tail; unchanged facts keep the same representation. They supersede old revisions without rewriting original history. Summary checkpoints preserve unresolved machine references, sleep resolved archived reads that no longer remain referenced, and release unused draft copies. Re-reading automatically reactivates an observation. Sleeping history receives no filesystem checks; completed idle instances do not start models for file changes.

Managed text files and drafts are limited to 8 MiB. Reads can request up to 1 MiB per page; a bounded verified-revision cache avoids hashing the whole file again for unchanged pages. A changed revision resets a paged reader with a visible change note. Supplementary hashing of an affected growing file is limited to 50 MiB; a limit or observation failure is reported as unavailable. Internal copies are evidence, not automatically published artifacts or a full version history.

Control SDK/HTTP/MCP use `workspace.edit` for a currently granted `edit_file` call on an active Run and `workspace.changes` for bounded facts. Discover exact parameters through the shared registry. Existing saved tool lists are unchanged; newly constructed `ToolKit.local(files=True)` includes the managed editor.
