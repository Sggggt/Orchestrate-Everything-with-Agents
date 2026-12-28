# storage module interface

SQLite state, fact/event transactions, result references and database schema.

Source: [src/oea/storage/](../../src/oea/storage/)

## Python interface

- `storage/events.py`: `Events`
  - `async list(self, project_id: str | None=None, *, session_id: str | None=None, run_id: str | None=None, after: int=0, limit: int=100)`
  - `async stream(self, project_id, *, session_id=None, after=0)`
- `storage/persistence.py`: `new_id(prefix)`
- `storage/persistence.py`: `now_ms()`
- `storage/persistence.py`: `encode(value)`
- `storage/persistence.py`: `one(db, sql, params=())`
- `storage/persistence.py`: `rows(db, sql, params=())`
- `storage/persistence.py`: `event(db, kind, *, project_id=None, session_id=None, instance_id=None, run_id=None, intent_id=None, data=None)`
- `storage/persistence.py`: `Store`
  - `async open(self)`
  - `async call(self, function, *, transaction=False)`
  - `async close(self)`
- `storage/result_refs.py`: `plain(value)`
- `storage/result_refs.py`: `pointer(value, path)`
- `storage/result_refs.py`: `ResultReferences`
  - `source(operation, params, result)`
  - `project(db, params, result)`
  - `async issue(self, operation, params, result, consumer_id, *, characters)`
  - `async read(self, result_ref: str, *, project_id: str | None=None, consumer_id: str | None=None, json_pointer: str='', offset: int=0, limit: int=16384)`

## Dependencies and boundaries

OEA 5.0.3 uses state schema revision 19 and control protocol 9.0. Plugin and MCP registrations have no project ownership. Standalone Skills can remain project-private; plugin-owned or referenced Skills are global. Normal startup accepts only the current schema. Older state requires an [offline upgrade](../migration/README.md#peer-collaboration-in-500), never an implicit migration while opening the database.

Dependencies: catalog, contracts, interfaces.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

## Stable result pagination

Issuing a reference for a dynamically composed response saves a snapshot of the returned content; pagination never reruns its source query. Configuration references remain revision-pinned. References bind project, consumer and complete content version, with current ownership and authorization checked on read. Source removal or revocation rejects access.

`results.read` defaults to a `limit` of 16,384 within 1..65,536, an `offset` within 0..2^63-1 and a JSON Pointer of at most 512 characters. Pages return `content_version`, selected JSON `content_sha256`, `characters` and `page_limit`, with Unicode-code-point offsets. An offset equal to length returns an empty final page; a larger offset returns `INVALID_REQUEST`. Continue using the original `next_offset`; current state requires a new read-only query. Older unversioned dynamic references return `SOURCE_VERSION_UNAVAILABLE`; never rerun a write to recover them.

Snapshots and references are removed with their project. Root JSON pages are sliced directly and pointer-selected fields use a bounded cache. Restart preserves content, and caching never replaces authorization.

Protocol-2 state is converted offline with `oea upgrade-state --data-dir SOURCE --target NEW_TARGET --apply`, preserving a separate source snapshot. Old tool-loading receipts and graph checkpoints remain for reconciliation, without invented contract hashes or replayed execution. New work loads contracts under current grants. Project deletion also cleans snapshots, tool selections and contracts no other project references.

## Latest memory lookup

Phase memory versions follow append order. `memories_instance(instance_id)` uses SQLite's implicit rowid to read the latest memory in reverse instance order without sorting the full memory history. Wall-clock rollback does not change version selection.

The [active schema](../../src/oea/storage/schema-v9.sql) stores private provider conversations with a nullable group registration. Usage records, import offsets, limits and sharing grants are separate from the run ledger. External accounts, connection-scoped logins, historical membership aliases and directed receipts persist separately. instances.purpose distinguishes work, workflow and model_probe; the partial manager index enforces one active business manager per Agent/session. Original role configurations are retained through imported_history, independently of the new configuration schema.

Workflow instances persist execution, node, item and helper-family ownership. workflow_handoffs stores result-read grants by actual node owner and source Run, separately from business JSON. The supervisor directory includes workflows; ordinary rosters and manager counts exclude them. Project deletion removes these references with the owned aggregate. The Host records exact owned directory names in the deletion transaction and removes those directories after commit. Interrupted cleanup resumes from the saved names. Session archive states are 0 for active, 1 for archived and 2 for permanently retired. Only the first two states appear in session lists.
