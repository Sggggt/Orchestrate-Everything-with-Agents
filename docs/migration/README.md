# Offline migration to protocol 4

Offline conversion of older protocol formats reads an idle source and creates a separate new target. Protocol-four revision-6 state can instead use the explicit, backed-up [in-place upgrade to revision 7](#controller-settings). Normal startup accepts only the current schema; it never migrates a database or selects an old execution path.

```console
oea migrate --source /path/to/old-state
oea migrate --source /path/to/old-state --target /path/to/new-state --apply
```

`migrate` recognizes legacy schema 29 and supported earlier protocol-2 and protocol-3 state revisions. For an `oea.sqlite` source, use `upgrade-state` to inspect the source and write a separate target.

```console
oea upgrade-state --data-dir /path/to/old-state
oea upgrade-state --data-dir /path/to/old-state --target /path/to/new-state --apply
```

Inspection is read-only. Applying requires an absent target outside source, Git and synchronized folders. Stop the original host and allow SQLite to checkpoint first. Active host locks and unresolved WAL/journal state are rejected; a lock file's existence alone is not proof of an active host. The converter never opens a second host on the source.

Protocol-2 schema revisions 1, 2 and 3 are recognized. The converter preserves IDs, configuration, secrets, usage, original messages/read facts, artifacts and state-owned material. File hashes, foreign keys, source stability, copied vault availability and historical usage totals are verified before the target is marked usable. A partial target remains available for diagnosis and cannot masquerade as a completed conversion.

The recognized earlier protocol-3 schema receives empty architecture tables. Its records, credentials, historical accounting and source files are retained; unresolved actions and costs remain for review. Earlier graph files are archived under `imported/protocol-3-initial`, and their runs carry an unsupported historical execution version instead of being resumed with new code. Existing memory and later evidence remain available by reference. This transition does not validate old code factories or process checkpoints as resumable.

The new tool, message and budget schemas are converted explicitly. Old total-input ceilings keep their original meaning. Historical cache, price or provider facts that were not recorded remain unknown. Legacy command permission becomes an explicit trusted configuration; old programs remain disabled until they implement the current SDK. Converted optional roles do not silently gain business capabilities.

Messages retain their exact audience through private imported boards. Old graph checkpoints are archived rather than loaded by the new runtime. Nonterminal work and unknown effects remain for review with their original execution version; they are not automatically replayed or resumed. Existing memory and subsequent durable evidence are retained by reference before new work can be accepted.

The source database and source files remain unchanged during conversion. External material and work-directory bindings are preserved, not silently moved. Keep the private conversion report with backups and runtime state, never in a public repository. After target verification, switch clients and launchers explicitly. Once new work has occurred, a rollback must account for those new facts rather than overwrite them with an old snapshot.

The SDK entries are `oea.migration.offline.migrate_legacy` and `oea.migration.upgrade.upgrade_state`. Historical legacy records are available through project-scoped `history.summary`, `history.list`, `history.get`, `history.conversation` and `history.usage`. Reading history does not execute it or grant source-tool permission.

## Agent canvas state upgrade

The Agent canvas release adds candidate ownership and deletion markers plus cached topology projections. Existing state must be stopped and converted with `oea upgrade-state` into a new external directory. The source is unchanged. This additive transition preserves architecture definitions, immutable version hashes, bindings, graph checkpoints and existing directory bindings. Old shared candidates have no Agent owner and remain available for copying. State schema revision 4 adds a nullable `handled_at` field while preserving the original Run state. Old tasks begin unhandled. Existing canvas-schema directories receive this additive change through the same offline copy workflow, with checkpoint and credential preservation checks.

## OEA 3.4.7 state upgrade

OEA 3.4.7 uses state schema revision 5 to record instance removal while retaining history. Use `oea upgrade-state` with the 3.4.7 CLI to convert a stopped revision 4 state directory into a new target. The conversion preserves existing Run records, graph checkpoints, workspace bindings and model secrets. It verifies managed artifact copies and rotates the target's local control credential. After switching to the target, run `oea open` to sign in again and reconnect existing MCP clients.

## OEA 4.0 API Box upgrade

OEA 4.0 introduced control protocol 4.0 and schema revision 6; the current converter produces revision 7. The offline converter imports all main, summary and manager model connections into the user API Box, preserving distinct settings and credentials. Definitions and instance configurations retain only model references. Immutable Run snapshots retain their accepted model settings and original receipts. Compatible protocol-3 graph positions remain recoverable; archived older execution versions stay unsupported and are never replayed.

Conversion verifies record counts, references, artifact hashes, credentials and source stability before marking the new target usable. Only credentials without retained references are removed from the new vault; MCP credentials, pending actions and source backups remain. Budgets and usage are unchanged. After verifying the target, update the matching runtime, switch the data entry explicitly and reconnect control MCP clients. A source checkout is not a published installation package.

An offline product upgrade holds accepted, running and waiting work for explicit continuation. Original states and errors are retained in the private migration receipt; actions, checkpoints, waits and budgets remain. Startup does not replay imported business work. Previously unresolved work remains unresolved.

<a id="controller-settings"></a>
## Global capabilities and controller settings in 4.1.0

State schema revision 7 removes `project_id` from `plugins` and `mcp_servers` so plugins and upstream MCP registrations are strictly global, promotes any plugin-bound Skills to global scope (`project_id=NULL`), and renames the MCP access key to `expose_to_controller`. Standalone Skills keep their optional `project_id` scope. Preserve the existing state directory, service IDs, revisions, credentials, workspaces and receipts.

Stop the host, then inspect and apply the offline in-place upgrade:

```sh
oea upgrade-state --data-dir STATE_DIRECTORY --in-place
oea upgrade-state --data-dir STATE_DIRECTORY --in-place --backup-dir NEW_BACKUP_DIRECTORY --apply
```

Use absolute local paths outside source and synchronized directories. The backup directory must not exist and must be separate from the state. The converter acquires the exclusive host lock, validates affected settings, backs up SQLite, rebuilds the affected tables in one transaction and verifies foreign-key and integrity checks before committing. Conflicting old/new values are rejected. False grants stay false; configuration revisions and historical bodies are unchanged. Repeating a completed migration is a no-op. Earlier protocol-three conversions produce revision 7 directly while creating their new target.

The refreshed 4.1.0 converter also inspects the actual `runs` and `workflow_runs` columns and defaults, including when metadata already reports revision 7. Earlier upgrade paths could retain a protocol-three `execution_version` default or omit `workflow_runs.handled_at`. Run the same offline inspection after installing the refreshed wheel; `execution_tables_repaired` identifies planned repairs. Apply with a new backup directory when `changed` is true. Known legacy tables are rebuilt from the declared schema with rowids, IDs, existing values, indexes and triggers preserved. Unknown columns or incompatible definitions are rejected instead of discarded. Stored historical execution versions and pending outcomes are not rewritten by this repair. New workflows explicitly record the current execution protocol.
