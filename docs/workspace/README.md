# workspace module interface

Directory authorization, native execution, command sessions, patches and media reads share one tool gateway. Source: [src/oea/workspace/](../../src/oea/workspace/).

| File | Responsibility |
| --- | --- |
| paths.py | Local state/installation layout and safe child paths |
| environment.py | WorkspacePaths, effective environments, toolchain discovery and unified launch |
| native.py | Component location/version, separate control channel and observed termination receipts |
| commands.py | Durable command sessions, incremental output, input, timeouts, termination and original logs |
| patches.py | Same-file compare-and-write, unique-context patches and revision conflicts |
| worker.py | File operations inside the same native boundary, returning captured results to the Host |
| media.py | Type, dimensions and hash checks for captured images |
| service.py | Thin adapters for the five local tools |

ProjectWorkspace supplies project directory, shell, environment and network defaults. Workspace.resolved builds a Run snapshot, intersected with current grants at execution. Revocation stops affected live commands; old stdin cannot expand authority. Waiting Runs retain command ownership and the instance's single-writer boundary.

Each command creates a native process tree on demand, without a resident container or second Host. Intent is persisted first; yielding does not terminate the process. runs.command reads original logs after completion. Ownership loss on restart preserves unknown outcomes without restarting commands.

If a command exits before its action receipt commits, the Host can complete the original receipt. Database-open failure permits one such completion attempt. After restart, reconcile the command session/output against original action, Run ownership and saved exit facts. Exit code, logs and truncation retain original session values; an already committed receipt remains authoritative.

Command sessions own current process lifecycle metadata. The Host can inject compact read-only facts into Context after verifying original Run/command ownership, retaining session identity, Run, generation, state, exit code, stop facts and termination reason. Reads neither consume output, wait for commands nor probe processes to infer results. Historical tool receipts retain their original observation rather than being rewritten with terminal facts.

command.settled records termination on the original session. Ownership loss remains unknown; cancellation requests and external-action confirmation cannot replace native stop observation. Exit, nonzero exit and capture truncation retain distinct meanings. Compacting context records does not launch, input to, cancel or replay a command.

Same-file locking covers only that file. Commands and external editors must coordinate shared files. Explicit shares/pre-existing hard links are not independent file objects. Patches reject linked-file writes; the native backend enforces actual file/network boundaries.

The default user root is ~/.oea with state under data/. OEA_HOME can select an absolute local root; oea paths only reports locations. PlatformClient connects to an existing Host. State, builds and mutable caches remain outside source and synchronized directories.

Exact parameters come from the shared registry. Dependencies are contracts, security, stdio, tools and the [native component](../native/README.md).
