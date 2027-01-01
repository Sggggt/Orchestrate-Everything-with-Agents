# Offline migration to protocol 9

## Peer collaboration in 5.0.0

Moving between 5.2.x releases keeps state schema 21. When converting an earlier schema to 5.2.3, review the per-assistant conversation and mention grants. Pending requests to change Agent definitions expire. Previous cross-device Agent bindings retain history only. The inspection result lists earlier program directories in `retained_provider_directories`. Their files remain in place and are never imported automatically.

OEA 5.2.3 uses control protocol 9.0 and state schema 21. Versions 5.1.1 and 5.1.2 use revision 20. Versions 5.0.3 and 5.1.0 use revision 19. Upgrade offline to add per-assistant permissions and provider workspace records. The upgrade preserves existing sharing rules and does not infer privileged modes from old conversations. OEA 5.0.0 through 5.0.2 use schema 18. Their offline upgrade preserves project visibility, device grants, group membership and existing conversation IDs. It makes group registration optional and adds usage records. A 4.12.1 Host uses protocol 8.0 and schema 17. Stop the Host and its clients, keep the old installation available and use the matching 5.2.3 tools to inspect the stopped directory.

```sh
oea upgrade-state --data-dir STATE_DIRECTORY --in-place
```

Review the result and choose **one** upgrade method. To preserve the source and create an independent database, use a new target outside the source tree.

```sh
oea upgrade-state --data-dir STATE_DIRECTORY --target NEW_STATE_DIRECTORY --apply
```

To keep the original location, supply a new backup directory on local storage, separate from the Host data.

```sh
oea upgrade-state --data-dir STATE_DIRECTORY --in-place --backup-dir NEW_BACKUP_DIRECTORY --apply
```

Check the upgraded directory with the inspection command. It should report schema 21 and `changed: false`. Start only the selected Host and reconnect matching clients. Check project visibility and remembered phones before inviting collaborators. Projects converted from 4.x become private, including archived projects. Revisions 18 and 19 retain their sharing choices. New projects are private by default. Approval for asset changes starts enabled. Review sharing for each project individually.

The upgrade preserves historical messages and deliveries, budgets, workspaces and execution receipts. It does not replay work. Keep encrypted device records together with their backup. The Host stores endpoint keys and outgoing credentials in `peer-keys.enc`, separately from the model vault. SQLite records only public device identity, routing information, grants and inbound credential digests. To roll back before accepting new work, stop the upgraded Host and use the original installation with the untouched source or verified backup. Never overwrite newer work with an old snapshot.

## Private workspaces

Starting with 4.8.1, OEA assigns private workspaces under the active Host data directory. Remove `workspace.work` from new declarations and TOML files. Keep business directories in the existing project, reference and write-grant settings.

For existing state, stop the Host and finish any required schema upgrade to revision 21. Inspect private bindings before starting the new Host. Choose an absent backup directory outside the data directory and outside any migrated workspace.

```sh
oea migrate-workspaces --data-dir STATE_DIRECTORY
oea migrate-workspaces --data-dir STATE_DIRECTORY --backup-dir BACKUP_DIRECTORY --apply
```

The first command inspects only. The second verifies the backup, copies and hashes the original private files, then updates the bindings. Old originals stay protected. A conflicting copy or a link in a migrated tree stops conversion. Missing directories are recreated empty under managed storage. Unused instances stay unallocated. Archived workspaces remain in the archive. Application bindings, historical run receipts, checkpoints and published artifacts keep their original scope. A repeated inspection should report `changed: false`.

## Schema upgrades

Offline conversion reads a stopped source. OEA 5.2.3 uses control protocol 9.0 and state schema 21. Protocol-four and newer state can use a separate target or the backed-up [in-place upgrade to schema 21](#peer-collaboration-in-500). Earlier formats use a separate target. Normal startup accepts only the current protocol and schema; it never migrates a database or selects an old execution path.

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

<a id="manager-roles"></a>
## Fixed manager roles in 4.2.0

Protocol 5.0 and schema 9 distinguish business instances from isolated model probes. First manager creation requires two ordinary business instances of the same Agent/session and no existing manager. Existing managers retain their identities and may replenish missing ordinary instances. The manager role now has an OEA-owned graph and fixed management tools rather than inherited business capabilities.

For protocol-four state, stop the host and inspect without modifying the source:

```console
oea upgrade-state --data-dir /path/to/state --in-place
oea upgrade-state --data-dir /path/to/state --in-place --backup-dir /path/to/new-backup --apply
```

The backup must be absent and separate from the source. Applying holds exclusive host ownership, checkpoints SQLite, verifies the database and copied backup material, and converts the database in one transaction. A failed conversion rolls back the live database; its original backup remains available. The separate-target upgrade commands above remain supported, and older protocols use that path.

Original Agent, instance and Run configurations are archived as versioned project-scoped history. Current definitions remove retired manager tools/skills/workspace/execution overrides and retain model choices, duties, partners and budget. Original manager business snapshots, checkpoints, actions, messages and costs remain facts. Incompatible unfinished manager Runs stay needs_review with an unsupported historical execution version; they cannot be resumed as a new management graph or replayed to reconstruct output. Compatible ordinary work retains its graph position and requires explicit continuation. Unknown external effects and unsettled accounting remain unresolved.

The migration releases an obsolete manager context writer only after offline host ownership and persisted command-stop facts allow it; unconfirmed command execution remains reported for review. A stopped, archived manager Run does not permanently block new management work or a mode switch. Original artifacts, work-directory bindings and graph files are retained, with hashes checked during copying. Actual instance identities and historical sender names are not rewritten.

Install the matching 4.2.0 runtime/native component and reconnect protocol-five clients. Update Codex and Antigravity through the existing install-integration command. The official Agent Factory and Plugin Creator use 1.1.0; refresh their registered Skills through skills.refresh to adopt new instructions, preserving accepted versions and user enablement. Manager mode remains optional and can exist without a manager; Agent addresses now reach only managers in that mode.

## Agent canvas state upgrade

The Agent canvas release adds candidate ownership and deletion markers plus cached topology projections. Existing state must be stopped and converted with `oea upgrade-state` into a new external directory. The source is unchanged. This additive transition preserves architecture definitions, immutable version hashes, bindings, graph checkpoints and existing directory bindings. Old shared candidates have no Agent owner and remain available for copying. State schema revision 4 adds a nullable `handled_at` field while preserving the original Run state. Old tasks begin unhandled. Existing canvas-schema directories receive this additive change through the same offline copy workflow, with checkpoint and credential preservation checks.

## OEA 3.4.7 state upgrade

OEA 3.4.7 uses state schema revision 5 to record instance removal while retaining history. Use `oea upgrade-state` with the 3.4.7 CLI to convert a stopped revision 4 state directory into a new target. The conversion preserves existing Run records, graph checkpoints, workspace bindings and model secrets. It verifies managed artifact copies and rotates the target's local control credential. After switching to the target, run `oea open` to sign in again and reconnect existing MCP clients.

## OEA 4.0 API Box upgrade

OEA 4.0 introduced control protocol 4.0 and schema revision 6. The current conversion chain first imports the API Box, then produces protocol 9.0 and schema 21, including the later environment-permission and managed-file transitions. Main, summary and manager model settings and credentials remain distinct. Definitions retain model references; original Run configurations and receipts are archived. Compatible ordinary graph positions require explicit continuation. Retired manager and older unsupported execution versions remain readable, without replay.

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

Use absolute local paths outside source and synchronized directories. The backup directory must not exist and must be separate from the state. The converter acquires the exclusive host lock, validates affected settings, backs up SQLite, rebuilds the affected tables in one transaction and verifies foreign-key and integrity checks before committing. Conflicting old/new values are rejected. False grants stay false; configuration revisions and historical bodies are unchanged. Repeating a completed migration is a no-op. OEA 4.1.2 converts earlier protocol-three state directly to the current revision 8 in a separate target, including the directed-message field described below.

The refreshed 4.1.0 converter also inspects the actual `runs` and `workflow_runs` columns and defaults, including when metadata already reports revision 7. Earlier upgrade paths could retain a protocol-three `execution_version` default or omit `workflow_runs.handled_at`. Run the same offline inspection after installing the refreshed wheel; `execution_tables_repaired` identifies planned repairs. Apply with a new backup directory when `changed` is true. Known legacy tables are rebuilt from the declared schema with rowids, IDs, existing values, indexes and triggers preserved. Unknown columns or incompatible definitions are rejected instead of discarded. Stored historical execution versions and pending outcomes are not rewritten by this repair. New workflows explicitly record the current execution protocol.

<a id="directed-messages"></a>
## Directed messages in 4.1.1

The directed-message changes introduced in 4.1.1 are included in OEA 4.1.2 and use state schema revision 8. Control protocol 4.0, OAP 1.0, graph format 1 and native SDK 1.0.1 remain unchanged.

Stop the Host and use the same backed-up in-place procedure above for revision 7 or 6. Revision 8 adds `messages.notify_only` with a historical default of true. Existing bodies, senders, audiences, hashes, read positions and execution facts remain unchanged, and no historical message starts work. New directed sends default to false at the API boundary. Repeating the migration is a no-op; normal startup never performs it automatically. Separate-target conversion remains available.

That historical directed-message upgrade retained manager enablement, custom prompts and independent model selections. In 4.1.1, new definitions enabled the manager with an editable generic prompt and a null model reference. The current 4.2.0 defaults and fixed-role conversion are described above. The retired `can_request` field remains in historical snapshots; current assignment checks enforce partner, board, project and root-ownership boundaries. OAP platform communication remains disabled.

## Workflow domains in 4.3.0

The target uses control protocol 6.0, state schema 11 and business workflow format 2. Agent architecture format 1 and OAP 1.0 remain unchanged. Protocol-four and protocol-five sources support a new target or an explicit verified backup for an in-place transaction. Inspection is read-only. Existing ordinary configuration, identities, directory bindings, checkpoints, action receipts, secrets and budgets remain. Official plugin metadata and Skill sources update while retaining user enablement and accepted revisions.

Ordinary and workflow work may share an older session; it is never relabeled wholesale. Unambiguous workflow-only instances receive workflow ownership; mixed instances remain retained for review. Definitions with manager nodes are archived rather than silently changed into business Agents. Incompatible unfinished workflows keep their original graph, execution version, evidence and needs_review status. They cannot resume by changing only a version or replaying accepted work. Historical results remain readable through current read-only operations. Custom programs and code graphs require their original implementation and checkpoint-format compatibility before continuation.

Install matching product/native 4.3.0 and reconnect protocol-six clients after conversion. A copied target preserves the source; an in-place conversion keeps the verified original backup. Never use an older backup to erase new work after the upgraded host has accepted it.

### Reply requests in schema revision 11

Product 4.3.0 and control protocol 6.0 remain unchanged. Revision 11 adds durable reply requests and direct-human participation facts. Protocol-six revision-10 state also requires the existing stopped, backed-up offline upgrade. Original Run IDs, receipts, checkpoints, contexts, budgets and secrets are retained. Only saved real-client provenance establishes prior human participation. Install the matching 4.3.0 package after offline conversion.

## External chat members in 4.4.0

Control protocol 8.0 and schema 13 add registered external accounts, explicit external members and durable external deliveries. Protocol-seven/schema-12 state also requires this upgrade. Stop the original Host, confirm shutdown, then use `oea upgrade-state --in-place` to inspect. Apply with `--backup-dir /path/to/new-backup --apply`, or choose a new `--target`. Protocol-four/five/six/seven state uses the same offline chain; normal startup never upgrades state.

Original message bodies, names, consumer identities, read positions, accepted work, graph checkpoints, receipts, directory bindings and budgets remain. Historical leader sources become external sources, never human sources; structured historical external group sources are imported into registered membership, with explicit exits retained. Compatible protocol-six and protocol-seven execution records advance to the current wire contract without replaying work or changing graph identity. Earlier unsupported execution boundaries retain their review state. Existing private storage stays in its original location for an in-place upgrade.

Install the matching product and genuinely compiled native component, restart the original Host and verify HTTP/MCP and installation versions. Update third-party client MCP/Skill packages and official plugin revisions, then verify actual loading separately from file installation. No public release or automatic external model wakeup is part of this change.

## Registered external accounts in 4.4.0

Registration numbers are persisted in the existing OEA environment. Login occupancy belongs to the SDK/MCP connection and remains separate from group membership and management authorization. The converter retains original membership/read facts as aliases; known product identities share one historical registered account, and explicit exits remain visible without receiving new deliveries. See [registered external identities](../collaboration.md#registered-external-identities).

## Context and input notifications in 4.5.0

OEA 4.5.0 uses control protocol 8.0 and state schema revision 14. The offline upgrade adds per-reader input-notification read records. It preserves configuration, messages, original action receipts, usage, application ownership and graph checkpoints. Existing pending questions are initially unread for each reader; reading them does not answer or resume them.

Stop the Host, inspect `oea upgrade-state --data-dir STATE_DIRECTORY --in-place`, then apply with a new `--backup-dir` and `--apply`, or select a separate `--target`. Keep the backup until verification completes. Normal startup never applies this transition. Explicit context limits already stored in Agent definitions and accepted Runs are retained.

## Environment permissions in 4.6.0

OEA 5.2.3 uses control protocol 9.0 and state schema 21. Its schema-15 environment transition remains part of the offline chain. The offline upgrade fills missing legacy workspace fields with `read_scope="configured"` and `environment_mode="isolated"`, preserving explicit network settings and Agent network inheritance. Old configurations and accepted Run snapshots do not gain host filesystem or development-environment access. Project defaults, Agent/instance/Run configuration, configuration archives and application grants are normalized; directory bindings, business inputs, immutable graphs, plugin packages, identities, budgets and original action receipts remain intact.

Stop the Host, inspect `oea upgrade-state --data-dir STATE_DIRECTORY --in-place`, then supply a new `--backup-dir` and `--apply`. Alternatively choose a new `--target`. Normal startup never performs this migration. New ordinary platform configurations use host defaults; legacy configurations require an explicit edit to opt in. Application grants remain isolated.

## Managed file evidence in 4.6.0

State schema 16 adds scoped managed-file events, active read baselines and private draft references. The offline chain recognizes the original schema-14/15 SQL fingerprint, materializes legacy environment permissions first when required, then adds these tables. Existing tool lists, identities, unknown actions, budgets and graph checkpoints are preserved; no business execution is replayed.

An explicitly created in-place backup is registered as protected external storage. A new-target copy registers the original state and preserves only pre-existing instance directory bindings as narrow exceptions. These internal roots do not enter normal model facts. The Host loads this protection once and applies it to both file tools and native commands. Dry-run and new-target modes do not modify the original source. Backups and user business files are not deleted by this upgrade.

## Third-party conversations in 4.10.2

Schema 17 adds a directory of third-party conversations, account retirement and saved display messages for Claude Code. Existing registrations and group membership survive conversion. Earlier versions kept native thread bindings in temporary tables. Reconnect the original client and sign in to the group again to record its exact thread ID. Conversion cannot reconstruct lost IDs from account names.
