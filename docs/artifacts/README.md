# artifacts module interface

Run publications, user uploads, imported sources and explicit file-read grants.

Source: [src/oea/artifacts/](../../src/oea/artifacts/)

## Python interface

- `artifacts/service.py`: `async file_io(function, *args)`
- `artifacts/service.py`: `Artifacts`
  - `async publish(self, run_id, source, name, *, media_type=None, expected_sha256=None, validate_image=False)`
  - `consumer(consumer_id)`
  - `async begin_upload(self, project_id: str, name: str, bytes: int, sha256: str, idempotency_key: str, *, session_id: str | None=None, consumer_id: str | None=None)`
  - `async get_upload(self, upload_id: str, project_id: str, *, consumer_id: str | None=None)`
  - `async write_upload(self, upload_id, project_id, chunks, *, consumer_id)`
  - `async commit_upload(self, upload_id: str, project_id: str, *, consumer_id: str | None=None)`
  - `async aclose(self)`
  - `async for_run(self, run_id: str)`
  - `async list(self, session_id: str | None, project_id: str, *, cursor: int=0, limit: int=25, query: str='')`
  - `view(row)`
  - `async get(self, artifact_id: str)`
  - `async read(self, artifact_id: str, project_id: str, *, offset: int=0, limit: int=8192)`
  - `authorize(self, db, run_id, instance, artifact_id)`
  - `assign(self, db, run_id, instance, artifact_ids, parent=None)`
  - `async authorize_for_run(self, context, artifact_id)`
  - `async image_for_run(self, run_id, artifact_id)`
  - `async read_for_run(self, context, artifact_id, *, offset=0, limit=8192)`
  - `async candidates(self, run_id: str, project_id: str, *, source='patches', directory='', cursor=0, limit=25, version=None)`
  - `async candidate(self, reference: str, project_id: str, *, check_source=False)`

## Unpublished file candidates

Successful patch receipts retain path, content hash and size. `artifacts.candidates` pages these versions by default. `source='outputs'` observes the Run's `output_dir` on demand, with `directory` restricted to a relative directory inside it. Command-created files in this scope are discoverable as candidates. Other work files remain readable by instance programs; absence from the artifact registry does not mean a file is missing.

Output browsing reads one directory level rather than traversing the project. Pages contain at most 100 entries, and one observation examines at most 1000 entries in the current directory, explicitly returning `truncated` beyond that bound. Later pages carry `version`; changed directory entries require restarting at the first page. This version does not pin file content. Linked directories are not expanded. Directory observations save size and modification time; content hashing starts when a file is selected. When a hash exists, the view separately reports whether this Run published the same content.

Candidate metadata uses durable source references without overwriting the original observation. `artifacts.candidate(..., check_source=True)` checks content within the intersection of original and current directory grants. Changed files return `changed` with a new observation reference; missing files return `missing`. First verification and unchanged content are distinct results. Content verification is limited to 50 MiB per file. Native enumeration and verification use the same OS-isolated worker as local tools.

These operations neither publish files implicitly nor create Runs or judge business acceptance. Explicit instance work uses `publish_artifact` to publish a selected version. Change notices request review of conclusions using that version, without introducing a per-statement approval state machine.

## Dependencies and boundaries

Dependencies: contracts, interfaces, storage, workspace.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.
