# Python SDK

Use `ApplicationClient` for an external application's authorized Agent calls.
It keeps application credentials separate from `PlatformClient` management
access and reuses the existing Host. See [Applications and OAP](applications/README.md)
for conversation, upload, stream, resume and download examples.

For editable ReAct, Plan-and-Execute and Reflexion graphs, versioned drafts and trials, use the typed [Agent architecture SDK](agent-architectures.md). `ArchitectureClient` accepts an open `Host` or `PlatformClient` and shares the same operations as HTTP and MCP.

OEA combines an Agent capability kernel with LangGraph. Configure the model, instructions, tools and Skills, context, workspace, execution and communication once, then reuse a persistent instance. The public package is `oea`; protocol 8 rejects old runtime contracts.

Saved files can remain unpublished. Use `client.call("artifacts.candidates", {"run_id": run_id, "project_id": project_id})` to inspect patch receipts, or explicitly select `source="outputs"` to observe a run's output directory. `artifacts.candidate` can compare a saved candidate with its current source using `check_source=True`. These operations retain provenance and report changes without invoking a model or declaring acceptance; see [file candidates](artifacts/README.md#unpublished-file-candidates).

Install OEA in the Python environment that runs your application using the [SDK installation steps](getting-started.md#sdk-installation). Installing the CLI in one environment does not make the package importable in another interpreter.

## A standalone Agent

Set `OEA_STATE_DIR` to a local directory outside source repositories and synchronized folders. Configure `OPENAI_BASE_URL`, `OPENAI_MODEL`, and `OPENAI_API_KEY` for an OpenAI-compatible provider. The SDK keeps a credential reference; it does not copy the key into exported Agent configuration.

```python
import os
from pathlib import Path
from oea import Agent, Model, ToolKit, Workspace

with Agent(
    name="reviewer",
    model=Model.from_env(),
    instructions="Read the input, verify it with tools, and publish the result.",
    tools=ToolKit.local(files=True, commands=True),
    workspace=Workspace(project=Path("./project")),
    state_dir=Path(os.environ["OEA_STATE_DIR"]) / "review",
) as agent:
    instance = agent.instance("review-001")
    result = instance.run("Check the source files and deliver a report.")
    print(result.text)
    print(result.artifacts)
```

The project is a read-only input by default. Work and per-run output directories live under the external state directory unless explicitly configured. File tools and commands receive the same real paths. Commands, patch workers and file capture use the same native OS policy. The default is `sandbox="native"`; `trusted` explicitly opts into host-user execution without isolation. Selecting command tools in an owned standalone Agent enables its local command host. An existing shared host must also have enabled commands explicitly.

Construction and entering the context do not start a host. First use initializes the owned host, model transport, graph saver, and connections. Closing the Agent closes resources it owns and preserves state and partial files. Reopening the same state directory recovers the saved instance; a second host cannot own that directory concurrently.

## Use a saved Agent

The constructor declares and saves its supplied definition. Use `Agent.from_saved` to execute an existing GUI or SDK definition without saving defaults over it:

```python
from oea import Agent, PlatformClient

async with PlatformClient.from_data_dir(data_dir) as client:
    async with Agent.from_saved("reviewer", client=client, session_id=session_id) as agent:
        result = await agent.arun("Continue the review.")
```

Lookup is lazy. Each new Run uses the service's accepted configuration snapshot; the wrapper does not rewrite the Agent or its secrets. Global definitions require an explicit project or session. An owned, closed SDK state directory can be reopened with `state_dir`; command execution there additionally requires `allow_commands=True`. Connecting to an existing host preserves its own command grant and lifecycle. Default SDK instance identities survive display-name changes.

Use agent.probe(idempotency_key="connection-1") or await agent.aprobe(...) for a connection-only check. Its isolated purpose has short instructions, no business tools/Skills, at most 128 output tokens and one model attempt. Probe instances are excluded from business counts and addressing, including manager eligibility. role="manager" selects the configured manager model without creating a business manager. Retain the original key and usage/action receipts; connectivity is not business correctness.

Function and MCP parameter schemas load on demand by default. The model uses `tool_guide` to search short descriptions and select an exact tool; the following request includes its complete native schema. Configure `Tools(loading="eager", ...)` for a small fixed toolset that needs all schemas immediately. Discovery does not change permissions, SDK tool invocation, or action identities. See [tool discovery](tools/README.md#on-demand-model-discovery).

`ArchitectureClient` uses the same [Agent architecture execution rules](agent-architectures.md#state-and-primitives) through a shared Host or PlatformClient. Model-node guidance is local to each request, including context recovery; it is not appended to instance conversation history. Keep persistent role instructions on the Agent and pass calculated node evidence through `instruction_field`.

## Typed function tools

Function tools run synchronous callables in a thread and declare `cancellation="none"` by default. A Python thread can continue after its caller leaves; the original action remains observable until the callable returns. Only coroutine functions can explicitly declare `cancellation="cooperative"`, and must finish their cleanup before propagating cancellation. `owned_process` is reserved for providers that manage and observe an actual process tree.

One declaration supplies parameter validation, model schema, invocation, and JSON result conversion:

```python
from dataclasses import dataclass
from oea import tool, ToolKit

@dataclass
class Total:
    value: int

@tool
def calculate_total(values: list[int]) -> Total:
    return Total(sum(values))

tools = ToolKit.local().with_tools(calculate_total)
```

Pass this toolkit to an Agent. Parameters require annotations and named arguments. Dataclasses, Pydantic models, enums, and collections are normalized before their receipt is saved. Scalar and collection results use a `value` envelope. Declare `side_effects="local"` or `"external"` for actions that change state. The execution boundary owns current authorization, stable keys, receipts, and unknown outcomes.

## Async code and shared hosts

```python
from oea import Agent, Model, ToolKit
from oea.runtime.host import Host

async def review(data_dir):
    async with Host(data_dir) as host:
        async with Agent(
            name="reviewer",
            model=Model.from_env(),
            tools=ToolKit.local(),
            host=host,
        ) as agent:
            return await agent.instance("review-001").arun("Review the input")
```

Several Agents can share one host. Independent instances run directly in parallel; an instance has one context writer. Later explicit work on that instance waits for its current work. Cost budgets are independent of execution admission. Closing an Agent attached to an existing host or client leaves that shared backend open.

Use `arun`, `astream`, and `aclose` inside an async application. Synchronous methods use one owned event loop and reject calls from a running async loop. Keep an Agent and its client on their original event loop.

## Streams, receipts, and continuation

`stream` and `astream` yield progress frames and a final durable result or visible waiting/error state. Progress frames may be lost; read the original run receipt to recover its result. The final `RunResult.text`, structured data, artifacts, and usage remain available independently of streamed tokens.

During a normal model call, a failed connection establishment or interrupted response stream can trigger up to five reconnect attempts on the same action and Run budget. Each attempt has its own usage and receipt. Subscribe to durable `model.reconnecting` events for the count and use the original attempt receipt for partial output.

Supply a stable `idempotency_key` for a logical work submission. A response loss does not authorize another work intent. `instance.last_run_id` identifies the original run, and `host.runs.inspect` reads its errors, actions, partial artifacts, and budget. If the evidence includes an `action_id`, `runs.action` reads the original tool receipt. For calls rejected before dispatch, inspect the recorded field diagnostics. `host.runs.result` reads or waits for the Run’s delivery.

An interrupted or failed graph resumes through `host.runs.resume(run_id, idempotency_key, input=...)`, or `instance.resume` / `instance.aresume`. Resume retains the run, root budget, directory, and action keys. Model refresh is explicit (`refresh_model=False` by default). Capability refresh retains accepted plugin component versions while applying current authorization; `refresh_capabilities=False` also preserves the accepted base capability snapshot. Changing the default workspace does not move an existing instance. A completed original model or tool response is read from its receipt. Unknown side effects require inspection before resumption. Ordinary tool parameter errors remain within the existing graph and can be repaired locally.

Cancellation requests and confirmed stops are separate. A function with no cancellation capability can finish after its consumer stops waiting. Its original result is saved; continuation then requires explicit resumption. This does not submit another external action.

Execution completion, deterministic delivery checks, and semantic acceptance are separate. Missing Markdown headings or presentation markers do not trigger retries. A provider timeout or incomplete response retains available evidence and usage estimates.

## Connect to an existing host

```python
from oea import PlatformClient

async def inspect(data_dir):
    async with PlatformClient.from_data_dir(data_dir) as client:
        return await client.call("runs.inspect", {"run_id": "<run-id>"})
```

The client reads loopback metadata and its local credential, verifies control protocol 8.0 and never starts a host. Old-protocol clients are rejected. Pass an open client to Agent(client=client, project_id=..., session_id=...) to use an existing space; host function implementations must exist before remote binding.

Model, tools, Skills, workspace, memory, execution, and communication use `AgentDefinition.model_json_schema()`, also available through `agents.schema`. SDK, MCP, and Web consume that shared schema. Secret values are managed separately from configuration.

## Cost budgets and capability use

`host.budgets.create(project_id, Budget(...), idempotency_key, session_id=...)` creates an explicit shared cost ledger. An omitted session allows work in that project to share the budget across sessions. A run can select it with `RunSpec.budget_id`, or `instance.arun(..., budget_id=...)`. Child work inherits its parent's ledger. A workflow and all of its subgraphs, managers, instances, summaries, and repairs keep that same ownership. This budget does not limit execution slots.

Usage separates provider reports, estimates, reservations and unresolved calls. `max_uncached_input_tokens` deducts confirmed cache reads at settlement and counts cache writes as input. Dispatch reserves the full estimate while the cache outcome is unknown. `max_total_input_tokens` counts full input, including cache reads, when explicitly set. Cache reads and writes have their own prices in `ModelPricing`. A configured `max_cost` constrains estimated dispatch commitments in one currency.

`RunResult.usage` contains `run_direct`, `root_work` and `shared_budget`. Direct usage does not grow with siblings sharing a ledger. Finalization and recovery reserves stay inside the original budget. A large request must receive finalization guidance before drawing on that reserve; local preparation does not create another provider attempt. Saved files and partial results survive a hard boundary.

## Context and summary recovery

The working input target is separate from the model's maximum window. Large sources remain accessible by references and selected ranges; repeated text is removed from the active projection before incremental summary.

`ContextPolicy.summary` is a `SummaryPolicy`: summary generation limit, maximum attempts, thinking and reasoning settings are separate from the memory body ceiling. `ContextPolicy.memory_tokens` defaults to 4096 and treats null as that default; an explicit positive integer overrides it. `AgentDefinition.summary_model_ref=None` follows the current conversation model, including an ordinary instance override; an explicit reference independently selects a saved summary configuration. Manager summary settings are separate. The browser exposes both choices without overwriting hidden summary-generation settings. Provider settings must be supported by that provider.

Summary recovery is bounded, reuses original intent receipts and does not resend an unknown external result. Empty length-limited output may use a larger generation allowance. If no valid smaller summary is obtained, the previous memory plus every later durable fact/reference remains available. An input that still cannot fit suspends the original graph instead of silently dropping facts or rerunning the task.

Use `UsePolicy(tools=CapabilityUse(allowed=(...), required=(...)), skills=...)` on a run or an Agent/map node. `allowed` narrows saved and current grants. `required` is checked against successful action receipts or persisted Skill loads before delivery. It cannot grant an unbound tool. Empty `allowed` excludes all capabilities in that group; `None` uses the existing bindings.

`agents.check(agent_id, project_id=...)` inspects saved configuration without making model or tool calls. It reports main and manager model credentials independently, current tool grants, executable lookup and a workspace path preview that creates no directories. A missing manager credential cannot fall back to the main credential. These observations establish configuration readiness only; model connectivity, tool execution and task delivery require their own actual receipts.

## Boards, inboxes and optional managers

Messages contain free-form text. Select a board and an original key; replies, mentions and evidence references are optional:

```python
from oea import MessageSpec

board = await host.boards.create(project_id, "Review notes", session_id=session_id)
receipt = await host.messages.send(MessageSpec(
    board_id=board["id"],
    content="The assigned source references are ready.",
    mentions=(instance_id,),
    idempotency_key="source-notice-001",
))
```

Use mentions for exact ordinary instances. agent_mentions=(agent_id,) addresses only that Agent’s manager in collaborative mode, with no ordinary-instance fallback. The host derives the real sender. Content @name alone does not notify. To deliver a linked reply, combine reply_to with mentions or agent_mentions in the same MessageSpec and inspect deliveries/issues. Invalid optional references preserve the valid body; private inboxes retain explicit read grants. See [routing and permissions](collaboration.md).

Directed messages request work by default. Idle recipients accept a Run through the existing service; busy recipients receive incremental context without another Run. Set `MessageSpec.notify_only=True` for a notice. Broadcasts without recipients do not start models. Inspect delivery `run_id` and issues, and retain the original key when recovering a receipt. Continue existing waits through their original resume operation. `list_members` and `list_boards` expose reachable identities.

New Agent definitions default to manager=None. Only an explicit user request selects manager mode, which itself may have no manager. Configure Manager with model_ref/summary_model_ref, context, budget, instructions and communication. Its graph, tools and business-capability exclusions are owned by OEA; tools/skills/workspace/execution overrides are rejected. First creation requires two ordinary business instances of the same Agent/session and no existing manager. Existing managers may replenish missing instances. They read complete results and published artifacts, delegate business execution and communicate within partner scope. An unfinished manager Run prevents switching to direct mode; cancellation still follows actual ownership.

Explicit `context_refs` share read access to versioned evidence. They do not grant execution of the source tool. `contexts.revoke` withdraws the selected shared read grant; replaying an old send receipt cannot restore it. `read_artifact` reads UTF-8 evidence owned by the instance or currently granted related work, using bounded byte offsets. The controller can read a project-scoped page with `artifacts.read`.

Artifacts retain their project, optional session and actual origin: `run` publications have an owning Run and instance; `upload` and `import` sources do not invent execution owners. Controller uploads first call `artifacts.begin_upload` with a stable key, name, byte count and SHA-256. The authenticated content endpoint streams bytes into managed storage and commits an artifact only when its size and hash match. `artifacts.get_upload` reads the original consumer-owned receipt after a lost response; repeating the same accepted content does not publish another artifact. Uploads are bounded to 50 MiB and do not create Agent instances, model calls or budgets.

`PlatformClient.upload_artifact(path, project_id=..., session_id=..., idempotency_key=...)` hashes and streams an explicitly selected local file without changing it or placing Base64 in JSON. After a crash between the complete file receipt and metadata commit, `artifacts.commit_upload` verifies those original managed bytes before completing the same upload. It does not ask the model to confirm the file or resend content.

For image input install the `workbench` or `web` extra on the Host. For direct model input, use `RunSpec(image_ids=(upload_id,), ...)` in an ordinary platform conversation. To post pictures on a session board, use `MessageSpec(image_ids=(upload_id,), ...)` with a nonempty caption. Use a completed upload from that session. Omit these IDs from `artifact_ids`. See [input limits and scope](contracts/README.md#conversation-images).

Pass `artifact_ids=(...)` in `RunSpec` or `Agent.arun` to assign uploaded or imported evidence to new work. Assignment verifies the project and session before accepting a Run. Instructions expose names and references, while `read_artifact` loads text only when needed. Mentioning an artifact ID in a message or goal grants no access. Managers can forward only evidence they can currently read through `assign_work`; child work retains the original root budget. An instance retains previously accepted conversation evidence, while a new read of the managed original still requires its owning or assigned grant.

A bound `view_image` tool accepts either a workspace `path` or an assigned `artifact_id`. Both routes validate the actual PNG/JPEG/WebP content and retain the existing image and encoded-request limits. Assigned images keep their upload/import origin; reading does not republish them under a fabricated Run owner. Original references and current grants are checked again before image bytes enter a model request.

## Retained model attempts

An automatic reconnect or explicit retry keeps the original model action identity and records another usage entry. Before replacing a failed response, the host moves its partial response and error into immutable attempt history in the same transaction. It retains one owner for each complete response.

`runs.attempts(action_id, project_id)` lists those attempts. `runs.action(action_id, attempt_id=..., offset=..., limit=...)` reads a bounded page of the selected original response. The attempt ID is its usage ID. Returned pages identify their version so subsequent reads remain stable through recovery. Reading an attempt never calls the model again.

For graph state and action ownership, see [architecture](architecture.md). Persistent graph state contains IDs, stable action keys, and references; full conversation and source text belong to OEA Context.

## Business graphs

`WorkflowBuilder` produces a validated definition, which the host compiles directly into LangGraph:

```python
from oea import WorkflowBuilder

graph = (WorkflowBuilder()
    .node("start", "start")
    .node("review", "map", agent_id="reviewer",
          items="{{inputs.documents}}", input={"document": "{{item}}"})
    .node("end", "end", outputs={"reviews": "{{nodes.review.outputs}}"})
    .connect("start", "review").connect("review", "end").build())

saved = await host.workflows.create(project_id, "Document review", graph)
receipt = await host.workflows.run(saved["id"], {"documents": documents},
    "review-batch-001", project_id=project_id)
result = await host.workflows.result(receipt["id"], project_id=project_id, timeout=60)
```

Map uses native `Send` and ordered per-item receipts. Agent nodes, subgraphs, ordinary typed functions, templates, conditions, loops, human waits, and joins share the same persistent graph runtime. Register a pure function with `host.workflows.register_function(function)` before using a function node. Side effects belong in authorized Agent tools.

The canvas may save a typed, incomplete draft while nodes are being connected. `workflows.validate` reports execution readiness separately. Runs require a complete `WorkflowGraph`, current project grants, available functions, and valid start-schema inputs before accepting work or allocating a budget. Draft storage does not dispatch work.

Templates read `inputs`, `nodes`, `item`, or `index`; they never evaluate Python. `{"$ref": "nodes.previous.value", "default": 0}` supplies an initial loop value. Use `join="any"` at an alternative-path merge or a loop entry. Parallel branches use the default `join="all"`.

Use `workflows.get_run` for native interrupt IDs and `workflows.resume(..., input=..., interrupt_id=..., idempotency_key=...)` for the original wait. Parallel human interrupts can be answered independently. Node results remain available through `workflows.node_result` even when another branch fails. Every workflow operation that reads or changes an execution requires its owning `project_id`. Root workflows own a cost budget inherited by every Agent and subgraph; cancellation follows this ownership.

After fixing a failed child run or a pure function, resume the original graph with `workflows.resume(workflow_run_id, key, project_id=..., node_id=...)`. The node selector limits repair to that failed branch. Omit it to continue the currently failed boundaries. A normal child dependency wait advances from its saved receipts and does not accept a replacement work submission.

Each step records its original native checkpoint. Recovery uses [LangGraph checkpoint replay](https://docs.langchain.com/oss/python/langgraph/use-time-travel), with synchronous durability for those anchors. OEA receipts reuse completed business work, and each repair request is consumed once. Restarting after a known failed repair does not retry it again. Pure projections retain argument and source versions; an accepted side effect cannot be silently rebound to changed inputs.

`node_result` returns the evidence version. Pass its `step_id` and `version` to read the original failed outcome after repair. Set `metadata_only=True` to read the child identity or map count without loading child outputs. `workflows.members` pages through a map's member identities and states; it accepts the same step and evidence version. Successful map collections remain immutable, including an explicitly collected failed member that is repaired later. Map fan-out has no fixed member capacity; result reads retain project, session, and workflow ownership checks.

## Python code graphs

Register trusted Python graph factories with `host.register_graph("review", factory, version="1")`, then use `Execution(graph="review", graph_version="1")`. A factory receives the host's SQLite checkpointer and must compile with that exact saver. It can reuse the nodes in `oea.orchestration.graphs.default` and `AgentState` / `AgentGraphContext` from `oea.orchestration.graphs` to call the same OEA model, context, tool, reply, and delivery capabilities. Runtime clients are injected through graph context.

Saved work retains the graph name and version. Register that version before opening a host that must recover it. `executions.graphs` returns actual topology for read-only display; Python code graphs are maintained in code. Declarative workflows remain editable through their validated definition and revision check.

The default Agent graph derives its loop boundary from the selected root budget. Definition defaults do not impose another per-Agent model-call quota on shared work. `Execution.max_steps` is an optional explicit flow bound; custom code graphs use a 512-step default when it is omitted.

`runs.resume` and `workflows.resume` accept `execution_limits={"max_steps": 1024}` to adjust the next invocation's LangGraph super-step limit. Values range from 1 to 100000; omission retains the last accepted effective value. The original budget, graph version and completed action receipts remain in force. `EXECUTION_STEP_LIMIT` identifies the effective limit and checkpoint. Reusing a resume key with a different adjustment is an idempotency conflict.

## Business MCP

Tool and delivery schemas must bundle their referenced definitions. Validation resolves local and built-in schema resources without fetching network URLs or files. Tool metadata that reflects known credentials is rejected before it can enter a public catalog or model request; legitimate parameter names such as `api_key` retain their schemas. MCP aliases always require the owning service binding and current project grant, including when an alias is mistakenly placed in a function-name list.

`mcp.call` explicitly tries one discovered business tool using a stable idempotency key and project scope. Existing-host clients supply their stable consumer identity automatically; direct host callers pass `consumer_id`. The returned call identity belongs to the controller's tool intent, without creating an Agent instance, model call or synthetic Run. `mcp.call_result` reads its original action, and `mcp.cancel_call` requests cancellation without claiming that an external effect stopped. Unknown outcomes require evidence through `mcp.confirm_call`; confirmation records facts and never resends the tool invocation. Agent and controller tool calls use the same gateway and action receipts.

Acceptance saves the original arguments even before an action is created. A host restart does not dispatch that intent automatically; an explicit same-key continuation can finish an unstarted action. Once dispatched, unknown external outcomes are inspected rather than replayed. Set `wait=False` to receive the durable call handle and observe its events without waiting for the result.

`mcp.register_directory(directory)` reads a bounded `mcp.json` containing global `MCPServer` fields. Relative stdio working directories and explicit relative executable paths resolve from that directory. Registration does not connect or invoke tools. `mcp.inspect` observes an existing connection and retained catalog metadata without probing it; `mcp.calls` reads a bounded page of original call receipts. `mcp.disconnect` closes idle owned connections and rejects a disconnect while tool calls are still in flight.

`skills.register_directory(directory, project_id=None)` reads a standard `SKILL.md` frontmatter name and description and registers that explicit directory globally by default (or optionally scoped to a single project). `skills.describe` reads retained metadata and Agent bindings; references remain available through the bounded `skills.files` and `skills.read` operations. Directory registration does not load every reference into model input.

Shared Skills are registered through `skills.register` with a source directory and optional project scope (defaulting to global; plugin-bound Skills must remain global). `SkillBinding(id=...)` binds a registered Skill; `SkillBinding(id=..., path=..., name=..., description=...)` remains a direct SDK directory binding. Registration validates one `SKILL.md`, stores its content version, and does not scan the whole directory on each model call. Model discovery includes each granted Skill's name and description; optional bodies load only when requested. Shared bindings pin that metadata with the accepted body revision, including when an older revision is selected. Direct bindings use the supplied metadata without reading source files for discovery.

`skills.get`, `read`, `files`, `refresh`, `set_enabled`, `set_scope`, and `remove` support inspection and management. Explicit registration can override frontmatter names and descriptions. Refresh reads the source again and adopts any frontmatter name and description while retaining the registration ID. Disabling or removing a registered Skill withdraws its current grant without deleting original files. Loaded references retain their own source evidence.

Save a global service with `host.mcp.save(MCPServer(...), expected_revision=...)`, then discover it with `mcp.discover(server_id)`. A service chooses a `stdio` command or a `streamable_http` URL. Sensitive environment entries and HTTP headers use `environment_refs` and `header_refs` with named `env:` or `vault:` references. Service definitions contain references, never exported secret values.

Bind upstream tool names with `ToolKit.local().with_mcp("documents", tools=("read_document",))` or `MCPBinding`. Discovery returns the exact model-safe aliases and schemas. The first Run discovers an uncached binding on demand. Saved revisions pin schemas; tool changes require a new service revision and explicit capability refresh. Current project, service, Agent, and per-Run grants still apply at invocation and receipt replay.

Business connections are separate from the platform's two control tools. Binding the OEA control server or another server exposing both control tools is rejected. Calls share connections without a capacity pool. MCP cancellation cannot prove an external business action stopped: unresolved calls retain their original receipt, and a late result settles that receipt without starting replacement work.

Loopback model and MCP endpoints connect directly rather than inheriting a system or environment proxy. Remote endpoints continue to use the host's configured proxy environment.

Changing a service revision retires old idle connections. An in-flight call retains its original connection until its actual outcome is saved; settlement events then close the retired connection. There is no polling or connection-capacity admission queue.

MCP services default to `session_scope="consumer"`: each Agent instance and controller conversation has its own upstream session. Explicit `session_scope="shared"` reuses a service session across callers and projects within the saved service grant. This controls upstream conversational state, without limiting concurrent calls. `allowed_tools=None` grants the discovered service catalog; a tuple narrows it, and an empty tuple grants none. Agent bindings and per-Run policy can only narrow that service grant. `expose_to_controller=False` prevents new controller tool calls while still allowing authorized Agent bindings. Reading an existing caller-owned receipt remains possible after withdrawal.

If a disconnected original invocation cannot return, the controller first verifies its actual external effect. `runs.confirm_action(action_id, project_id, idempotency_key, evidence, outcome, result=...)` records that verification on the original receipt. A completed confirmation must match its saved tool result contract; `not_applied` records the verified absence of the effect. Live owned calls cannot be manually confirmed. Confirmation is project-scoped and idempotent, and preserves the old error and concrete verification evidence. It never dispatches or resumes work. Explicit continuation remains a separate `runs.resume` operation.

## Compact platform MCP

Connect `oea mcp` to an already running host. It owns a `PlatformClient`, and never opens a second host on that directory. The only tools are `platform_guide` and `platform_call`, backed by the same operation registry as SDK and HTTP.

Keep one stable `consumer_id` per conversation. Discover one area/action, then call that operation. Long results return `result_ref`; use `results.read` with its original project, consumer, and an optional JSON Pointer. Pages read the domain owner's data and never repeat a mutation. Configuration references pin revisions and report an explicit version change instead of returning a replacement configuration.

## Process Agents

When instances intentionally share a writable file, the host serializes file-tool revision checks and replacements for that canonical path. A stale `expected_sha256` returns `REVISION_CONFLICT`; different files remain independent. This protection applies to cooperating file tools in one host. Shell programs and external editors use operating-system file access and can overwrite those files independently. Shared read/modify/write commands need an explicit application lock or a designated writer; SQLite transactions and atomic rename alone do not make arbitrary shell edits transactional.

`Execution(program=(...))` runs an explicitly configured program under the host's command grant. The protocol-8 SDK in `oea.stdio` exchanges UTF-8 JSONL on stdout and writes diagnostics to stderr. A process receives only its Run identity, input, workspace paths, capability descriptions, and explicit checkpoint. It calls the same authorized tools and model through its Run context; it receives no administrator client or model credentials.

Programs declare their implemented cancellation and suspension capabilities. They return a completed or suspended boundary, with a small JSON checkpoint when needed. The host persists a terminal receipt before acknowledging it. A resumed suspension starts a new process from that checkpoint and the original reply; it cannot depend on previous process memory. Managed process termination confirms local process cleanup, while any unresolved external tool action remains pending review. Native programs use the same OS policy as local commands. Only explicitly trusted mode retains unrestricted host-user execution.

Reader cursors are scoped to the client's stable `consumer_id`. `sessions.unread` aggregates group-message and instance-reply counts; `instances.mark_read` advances only the selected instance. Use `PlatformClient(..., agent_name="example-agent")` to attribute new external messages. This display name grants no capability or authority.

## Direct downloads

`PlatformClient.download_artifact(artifact_id, destination, project_id=...)` streams and verifies the saved content hash. `download_command(run_id, command_session_id, stream, destination, project_id=...)` reads a byte-bounded snapshot of the retained stdout or stderr. Neither operation overwrites a local file or reexecutes work. `runs.command` also provides authenticated download URLs for browser clients.

## API Box references

Model connections accept `protocol="openai"` (default) or `protocol="anthropic"`. For native Messages, use `Model(protocol="anthropic", base_url="https://api.anthropic.com/v1", model="MODEL_ID", credential_ref="env:ANTHROPIC_API_KEY")`. The host keeps credentials, converts the wire format and applies the existing usage and execution policies. See [wire protocols](models/README.md#wire-protocols).

Custom model adapters return retained provider blocks under `Completion.continuation["provider_content"]`; the other supported continuation keys are `reasoning_content` and `reasoning_details`. Older provider-specific blocks are normalized when reading the working context projection, without rewriting original receipts. Custom adapters and configuration writers must use the current field names.

Use `Agent(model_ref="MODEL_REFERENCE", ...)` or save an `AgentDefinition` with `model_ref` and optional `summary_model_ref`. A null manager reference follows the Agent default; a nonempty reference is independent. Obtain references through the user-scoped `models` operations. The SDK convenience `Agent(model=Model(...))` imports that connection into the same API Box during initialization; it never persists inline Agent API settings. It is unnecessary when loading a saved Agent.

Use `agents.set_model` to update a default without replacing other settings, and `instances.set_model` to select a main instance's next model. Accepted Runs retain their snapshot. Resume defaults to `refresh_model=False`; explicit refresh keeps the original Run, action identities and root budget. Manager instance overrides are rejected.

## Workflow scope

Workflow format 2 uses engine-owned instances and cannot reuse an ordinary session or manager role. Configure task/handoff and optional map item_key; business delivery remains free text or artifacts unless a structured field is explicitly required. RunContext.instructions/model_input shares the host-owned workflow rules across default and declarative Agent graphs. Process agent.execute also includes read-only workflow metadata; instructions.get uses the same rules. Platform users use instances.directory/workflows.instances for supervision. Node Factory actions, waits and private notifications stay within the actual node/member family and original budget.

Reply requests use explicit human/agent modes and the shared inputs.list/get/reply operations. Human participation and reply provenance are enforced by the host. See [reply requests and tool choice](collaboration.md#reply-requests-and-tool-choice).

The local Agent facade uses a stable nonhuman sdk:AGENT_ID control identity for reply routing, including from_saved recovery. It never establishes real-client participation. Use explicit PlatformClient consumer_id values when distinct external control conversations are required.

The host supplies accepted requester identity, task-parent identity and a reply inbox route without treating them as permission grants. A private question board may not be readable by its sender; return a directed answer to the requester's inbox when a quoted reply would not deliver. Agent replies retain source attribution and enter model context as evidence, rather than masquerading as a human instruction. Recovery may reuse an already accepted client reply without asking the same question again; a controller cannot supply a new human answer.

## External collaboration

External Agent products participate as peer chat members while keeping management authorization separate. Explicitly join with `members.join`, discover targets with `members.list`, read the current conversation's durable directed inbox with `members.inbox`, acknowledge with `members.mark_read`, and leave with `members.leave`. Send external member IDs in `external_mentions`. Write user-facing replies directly in chat without a user mention. Existing internal recipient fields retain their meaning. SDK, HTTP and the two control MCP tools share these operations and receipts. See [external chat members](collaboration.md#external-chat-members) for scope, reconnect, pagination and read semantics.

External identities use persistent registration numbers in the .oea environment: reuse an existing free account first, and register only when existing numbers are occupied. Subagents follow the same rule. Chat history lists one member per account, retains departed members as disabled “left” entries, and never uses conversation hashes as labels. Users read chat directly without being mention recipients. See the [registered identity contract](collaboration.md#registered-external-identities).

## Workspace lifecycle

The [catalog operations](catalog/README.md) apply to both SDK and control clients. Archive or restore through `sessions.set_archived` or `agents.set_archived`. List Trash using `archived=True` on the corresponding list operation. Use the returned revision for Agent changes. Permanent `sessions.delete` and `agents.remove` require archived entries. `instances.remove` skips Trash. These operations physically remove the affected managed workspaces. Project deletion also clears its archived, workflow and application workspaces.

## Host development environment and directory access (4.6.0)

Ordinary platform instances default to `read_scope="host"`, `environment_mode="host"` and `network="allow"`. They can read the host user's local files and use installed development programs and SDK configuration. OEA state and other instances remain private. Write access defaults to `write_scope="configured"` with explicit custom grants. `write_scope="project"` grants the bound project instead of inactive custom write lists; private work, output and temporary directories remain writable. An Agent's explicit configured mode uses its own write lists, including an empty list that removes inherited business writes. Missing fields retain existing inheritance. This policy does not enable tools or command execution permissions by itself.

Workspace configuration can select `read_scope="configured"` to limit reads to configured directories and private workspace paths, and `environment_mode="isolated"` for a private home/profile. The browser exposes three common controls and a [TOML configuration-file entry](workspace/README.md#workspace-settings-and-configtoml) for remaining options. `configuration.render(kind, value)` and `configuration.parse(kind, content)` convert and validate Workspace or ProjectWorkspace values without saving them; use the original revisioned Agent/project save operation to apply them. `projects.update(folder=..., expected_revision=...)` binds a project directory without moving files. `references` adds read directories; `denied_directories` excludes directories from reads and writes, including more-specific write grants. Shell and file tools share these effective grants. Development environment inheritance includes OS paths, home/profile, SDK/compiler locations, virtual-environment configuration, proxies and certificate paths; arbitrary model, MCP and controller credentials are not inherited. `environment` overrides selected variables. Temporary files and common tool caches default to private instance directories.

Project defaults are inherited unless the Agent overrides them; accepted Runs retain their snapshot intersected with current permissions. Narrowing permissions stops affected command sessions with their original receipts retained. Application calls always use configured directories and isolated environments with explicitly granted network/environment settings. Managers receive no business execution permissions. Workflow execution retains its existing authorized inheritance.

Native execution continues to require MXC SDK 1.0.1 with Windows PSEC or Linux Bubblewrap. Unsupported policies fail explicitly. Linux `network="allow"` permits outbound traffic while inbound and host loopback access remain blocked by the backend. It does not provide unrestricted host networking.

Linux host file reads preserve the private process and device views. Each instance uses managed storage under the Host data directory. New workspaces do not interrupt other running instances. Use [offline migration](migration/README.md#private-workspaces) for old external bindings.

## Managed file operations

New `ToolKit.local(files=True)` configurations include `edit_file`; old saved tool lists do not gain it automatically. On an active Run, the controller can call the same typed tool gateway:

```python
observed = await client.call("workspace.edit", {
    "run_id": run.id,
    "arguments": {"operation": "read", "path": shared_file},
    "idempotency_key": "inspect-shared-source",
})
changes = await client.call("workspace.changes", {"run_id": run.id})
```

The managed read automatically records a baseline and reports a change relative to the previous read before advancing it. Drafts use `open`, append/unique-context `write`, `diff`/`read`, `commit` and `discard`. `undo` conditionally reverses an owned event. Original action keys retain their receipts; an unknown side effect is inspected rather than replayed. The [workspace contract](workspace/README.md#managed-shared-file-awareness) defines scope, attribution, pagination, current authorization and external-observation limits.
