# context module interface

Continuation instructions arriving between incomplete tool receipts are projected after completing the tool-call group. Original history order, durable receipts and page positions remain intact. Selection and summarization keep the paired tool calls with these continuation instructions.

Original content, context references, history, phase memory and bounded model projections.

Agent settings expose the summary model and summary body length limit; manager settings expose independent choices. A null `summary_model_ref` follows the current conversation model, including an ordinary instance model override. `context.memory_tokens` defaults to 4096; an existing null value resolves to that default, and an explicit positive integer overrides it. This is a body ceiling, not a fixed reservation or the reasoning/generation allowance in `context.summary.max_output_tokens`. Small input budgets use actual memory size and still validate the assembled input and original history references.

Source: [src/oea/context/](../../src/oea/context/)

## Projection and history boundaries

- Original content, phase memory and active projections are stored separately. If MCP text and structured content contain the same JSON, the model receives one copy. Large tool output uses short previews/source references, with full content readable from the original action receipt.
- Tool calls/results remain grouped. Memory updates process incremental history while retaining original-content reads. Summary failure never overwrites previous memory, and successful earlier phases remain usable for recovery.
- The current Run's input appears once, after existing memory/previous-turn history and before current model/tool continuations. Older messages collected at turn start are recognized by original send time and appear before the new task. Current notifications enter at execution boundaries. Full-text/reference selection and failed-summary recovery preserve this ordering without rewriting history or separating tool pairs.
- Latest phase memory follows instance and insertion order. Active projection starts from the oldest bounded history page after that memory. Row-window exhaustion invokes incremental summarization without first requiring token pressure. Each success durably advances contiguous history positions/source references without scanning all history.
- Assistant/tool groups remain complete across pages and enter summaries or active projections only after pairing. Large summaries split at complete groups into contiguous increments fitting the effective input budget. If one group plus memory still cannot fit, return an explicit model-context error while preserving originals.
- input_tokens is an explicit UTF-8 heuristic estimate including current messages and tool schemas; the effective window also deducts output and safety reserves. Estimates remain distinct from provider reports and actual bills.
- Original-content reads verify project, instance or explicit shared grants. Source tools and Skills must still be authorized at read time.

## Python interface

- `context/store.py`: `source_permission(origin)`
- `context/store.py`: `estimated_tokens(value)`
- `context/store.py`: `message_groups(messages)`
- `context/store.py`: `prune_text(text, token_budget, notice)`
- `context/store.py`: `ContextStore`
  - `ContextStore(store, *, redact=..., command_facts=None)` receives command-fact access from the Host. Standalone use conservatively follows original evidence. Restoring memory with active command references requires this reader.
  - `check_access(db, instance, source)`
  - `async authorize_reference(self, run, instance, reference, authorize)`
  - `async source(self, run, instance, text, origin, *, action_key=None)`
  - `async read(self, run, instance, reference, *, offset=0, limit=8192, authorize=None)`
  - `async revoke(self, reference: str, instance_id: str, *, project_id: str)`
  - `async append(self, run, instance, message, key, *, on_insert=None)`
  - `async message(self, instance_id, key)`
  - `async input(self, run, instance)`
  - `async inbox(self, run, instance)`
  - `async reply(self, run, instance, request_id)`
  - `async tool_result(self, run, instance, policy, call, result, *, action_key=None, error=None, on_insert=None, identity=None)`
  - `async history(self, instance_id, *, after=0, limit=20)`
  - `async project(self, run, instance, definition, instructions, tools, *, summarize, output_tokens=None, summary_reserve=None, prepare_tools=None, input_cap=None, observations=(), input_observations=())`

## Dependencies and boundaries

Dependencies: contracts, storage.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

## Bounded content selection

Projections record model/tool fingerprints, history positions, memory references and the estimation method. `history_views` retains the full/reference choices already sent, and `observation_views` records source-action references and complete-group positions for runtime updates. The original bodies remain in history and action receipts. New runtime facts append at complete message-group boundaries; unchanged facts are not repeatedly inserted. No second execution loop or copy of the complete transcript is introduced.

Already-sent reference views do not expand when more space becomes available. Normal continuations append messages; bounded selection and compaction run at a declared context boundary. Node guidance remains scoped to the current node and is placed before its model/tool continuation. Changing node guidance, model, authorized tool contracts or compacted memory can introduce a necessary cache boundary. This is a prompt-cache optimization, not response caching or permission reuse.

An explicit auto-compaction threshold triggers at that fraction of the effective input limit. The reduction target leaves room for the complete planned output, avoiding a succession of tiny history rewrites. Protected latest groups and unresolved evidence still take precedence over that target; the hard model boundary is checked independently. With no explicit threshold, reduction follows the available model or input limit.

Optional maximum input, tool-output, memory, recent-group and summary-output settings default to automatic configuration. Explicit saved limits remain effective. Automatic tool output and memory settings add no separate fixed token cap; summaries must still reduce context and preserve source reads. A known model window deducts the complete planned output and an automatic five-percent estimation margin, following [Codex's effective context-window convention](https://github.com/openai/codex/blob/00964a36b0f37047225c0549f03db6dcbd3b7df4/codex-rs/protocol/src/openai_models.rs). An explicit safety margin overrides that convention. Unknown model capacity stays unknown; requests retain byte limits and confirmed-overflow recovery rather than inventing a model window.

Summary requests retain the native conversation framing and append a summarization instruction, following [deepseek-harness's summarizer](https://github.com/deepseek-ai/deepseek-harness/blob/da0d9842537f4ce472691d53ad9467eaa5a0b0a8/packages/compaction/compaction-basic/src/summarizer.ts). A different summary model receives portable history without incompatible private continuation fields. Summary responses cannot dispatch tools. Only valid, smaller memory advances the covered position; failure preserves the previous memory and subsequent source evidence.

Anthropic cache markers are added to request-local content blocks, without changing stored messages or signed thinking. Provider-reported total input includes cache reads and writes. `instances.history.context_usage` reports the latest main-call input, model window, effective input limit and whether the value is estimated; unknown capacity never becomes a fabricated percentage. Cache-read token ratios are measured separately from structural prefix reuse.

Window-rejection recovery uses deterministic selection/summarization at a lower input_cap. Failure retains original memory and model failure. context.recovered records original action/attempt, before/after hashes, estimates and projections. The execution boundary checks this evidence; it does not authorize resending an unknown outcome.

`context/selection.py` contains pure functions used at context boundaries, with a fast path for ordinary input. Selection retains the previously admitted representation until reduction is needed, then selects complete groups. Reference views unload structured tool text while retaining status, truncation, diagnostics and original-content access. Call IDs, names, arguments and results always remain grouped, including across pages.

Keep a feasible view of every group before considering a contiguous summary prefix when even minimum views cannot fit. The latest complete group, unpaired calls and unresolved groups lacking a trustworthy compact view cannot enter that prefix. Compactable commands retain identity, lifecycle and evidence through the status view; recent_turns affects only fixed recent utility. The suffix cannot skip messages. Summary input space accounts for its own output reserve and uses the existing callback in segments, preserving memory/source-chain recovery semantics.

Dynamic programming uses 2048 capacity bins, refined to 4096 when needed. Costs round upward and capacity downward, with rolling scores and compact backtracking; the summary-prefix phase needs only one unretained state. If quantization has no solution, check unquantized minimum views and use a deterministic fallback rather than triggering a false summary. Optimality applies only to current candidates, quantized costs and fixed utility. Recheck projected token estimates, then check actual encoded request bytes separately.

Fixed costs use the actual assembly, including the marker for an empty observation snapshot. If a non-summary selection still exceeds the configured input budget, cached candidates permit one strictly smaller selection and then an actual minimum-reference check before the existing summary path. A replacement-memory allowance requires a real archived prefix; old memory is not omitted from accounting while still present. Each successful summary advances its durable cursor, and selection targets report the adopted fallback. The input limit is never raised to accommodate the result. Normal projections add no model calls or database reads for this correction.

## Command facts and compaction

Historical tool results retain their original observation. After exec_command yields running, the call/result pair is complete even though its command session continues. Current trusted execution facts determine compaction eligibility. A later terminal message on another page, or terminal facts read only through session inspection, must not make an old running receipt permanently protect the whole prefix.

ContextStore reads compact metadata through Host-injected read-only command facts. Original action, Run, instance and source scope constrain access. A command ID or state field in text grants nothing, and a business result's status is not platform process state. Original messages/receipts remain unchanged; deterministic projections add current status.

| Trusted fact | Projection and compaction responsibility |
| --- | --- |
| Command terminal with confirmed stop | Compact the old observation while retaining exit code, termination reason and source references, including nonzero-exit failure facts |
| Command active in its original Host | Retain command identity, current state, read entry and output references; a closed historical call group may be shortened |
| Ownership lost or outcome unknown | Retain unknown status and reconciliation references; never infer success, restart the command or remove execution-layer review requirements |
| Tool call has no matching result | Preserve the protocol boundary without separating calls and results |
| Output truncated or not fully read | Retain completeness facts and range references without inferring the command is still running |

Command references travel with existing memory-source metadata so later projections can refresh status. The kernel retains identity instead of relying on the summary model to remember IDs. Status views participate in normal selection, bounded prefix summaries and failed-summary recovery, counting toward input budgets. Unresolved external effects retain the original ledger/reconciliation contract.

Parsing scales with the bounded page and distinct commands referenced by memory. Duplicate observations on a page share one read; archived-page caches are released while active references remain. Queries reuse existing action associations. Fact reads do not wait, consume output, call models or scan command directories/full history. Pagination bounds history reads, not command lifetime.

A projection uses the lifecycle snapshot captured during preparation, omitting changing clock fields when state is unchanged. If a command terminates during summarization, its captured active reference survives and the next projection reads terminal status through it; neither summary nor command is resent to catch up.

Status views appear before the latest complete message group, preserving the stable prefix and the complete region containing current calls, provider continuation fields and results. They never appear between a call and its result.

Summaries advance only the contiguous history actually covered. Terminal evidence outside that interval retains its source reference without skipping intervening history. History added during summarization remains in the tail, and lifecycle facts refresh during projection. Failure never advances memory or loses evidence; reads and recovery never resend commands.

Host-owned system rules are assembled separately from editable role duties. Directed replies combine reply_to and actual recipient fields; textual mentions alone do not deliver. Managers may read evidence belonging to ordinary instances of the same Agent/session without receiving the source tool’s execution authority.

Each manager decision receives a bounded current roster with ordinary-instance IDs, latest Run states and goal previews. Further pages and complete results/artifacts are read on demand; worker transcripts are not automatically copied. This factual view is rebuilt from durable state after recovery, counts toward input selection and failed-summary recovery, and is not appended to conversation history. Working memory retains the plan, acceptance checks, decisions and evidence references.

The same window-recovery attempt retains its prepared factual snapshot in the original projection receipt, including after restart. New decisions refresh it. Current authorization, reservations and finalization guidance still apply at dispatch; a changed budget phase invalidates automatic recovery instead of silently changing the verified reduced request.

Managers see the existing shared root budget during normal decisions, including remaining output tokens, configured input/call limits and cost headroom when available. Cost headroom includes open reservations; unknown cost remains unknown. Delegated descendants, summaries and recovery share the original budget; separately accepted roots keep their own budget unless explicitly bound to a shared one. The existing finalization and recovery reserves apply, without per-instance quotas or resource admission.

Host-owned instructions have two parts: common rules shared across roles, and capability/permission/tool guidance selected from the effective run/node configuration and current grants. Tool-free nodes receive no tool usage rules. Business capabilities, Skill catalogs and workspace policy are described only when applicable. Deferred tool contracts still load on demand. Settings and external MCP edit duties or authorized configuration; they cannot supply or replace the generated system-rule text.

Workflows use separate engine-owned instances and private node/member families. They do not enter ordinary group chat, manager rosters or manager creation counts. Host-owned workflow facts are distinct from editable tasks and versioned input evidence. A handoff grants complete business results and artifacts, not the producer's private model instructions or tool trace. Authorized helpers use node-private notifications and original waits; supervisor visibility grants no manager access.
