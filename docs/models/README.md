# API Box and model execution

API Box is a user-scoped directory of model connections. Each entry has a unique name and a stable ID; its upstream model identifier, endpoint, generation parameters, optional pricing and write-only credential are managed centrally. Agent definitions contain Box references, not inline API configuration.

Choose an Agent default during creation. Main-instance conversations can select a model for subsequent new tasks or update the Agent default. Other instances keep their explicit choices. Manager settings default to following the Agent model (`manager.model_ref=None`); unlinking selects an independent model reference. Manager instance overrides remain unavailable. An accepted Run pins its resolved configuration and version; changing a selection does not replace an active Run. Resume preserves the pinned model unless explicit refresh is requested. Disabling or revoking a connection blocks subsequent requests.

Independent summary-model references are preserved. API Box is available without a selected project. After correcting a connection, the task's resume form offers **Use current model settings**; leaving it unchecked retains the accepted snapshot. Connection probes use the existing short, isolated Run with an explicit project/session/Agent context, at most one model call and 128 output tokens. Configuration readiness, a successful connection, tool availability and business correctness are separate facts.

Model execution, usage normalization, cached-token accounting, request limits and root-budget inheritance retain their existing contracts. No new budget mechanism is introduced.

For installations predating 4.0, upgrade stopped earlier state into a separate target with the offline converter. It imports all model roles, verifies references, removes legacy inline API fields from active definitions and instance configurations, and removes only unreferenced legacy credentials. Source backups and recoverable historical receipts remain intact. The historical 4.0.0-to-4.0.1 update required no conversion. Protocol-four state requires the backed-up [protocol-five/schema-9 role upgrade](../migration/README.md#manager-roles) before using OEA 4.2.0.

Exact `models`, `agents`, `instances` and `runs` parameters are maintained by the shared typed registry.

The connection form offers provider presets, an explicit protocol selector and optional model-list retrieval. Retrieving a list does not prove generation works. A saved credential can be reused only with its original address and protocol; changing either unbinds the credential from the new configuration while preserving immutable historical versions. Enter a replacement key when changing providers. Advanced fields not displayed in the form remain intact, and prices retain decimal precision.

## Generation limits and timeouts

`max_output_tokens` defaults to `null`; OEA does not insert a universal generation limit. OpenAI-compatible requests omit the selected output-limit parameter when neither the model nor the accepted task supplies a limit. Anthropic Messages requires a positive `max_tokens`, so its model connection must declare an output limit. Existing numeric settings remain unchanged. A finite accepted task output budget can narrow the outgoing request. An unknown limit is not a zero-token allowance; hard cost limits require a defensible reservation before sending.

The default request timeout is 600 seconds, matching the [OpenAI Python SDK](https://github.com/openai/openai-python/blob/main/src/openai/_constants.py) and [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python/blob/main/src/anthropic/_constants.py). Three total attempts are a maximum for existing bounded summary recovery, not a promise that every failure is retried. Unknown sends and deterministic protocol errors retain their original reconciliation rules.

## Wire protocols

API Box's **API protocol** selector saves `Model.protocol`: `openai` (the default for existing connections) or `anthropic`. SDK, HTTP and control MCP use the same configuration. Set a versioned API base URL such as `https://api.openai.com/v1` or `https://api.anthropic.com/v1`; the adapter appends `/chat/completions` or `/messages`.

OpenAI retains its Bearer authentication, generation parameters and stream format. Anthropic uses `x-api-key` and the pinned `anthropic-version: 2023-06-01`, converts system messages, assigned images, function declarations and tool results to Messages blocks, and waits for `message_stop`. Native block order, thinking signatures and redacted thinking are preserved for subsequent tool turns and host restarts. Switching the endpoint, model, credential, thinking mode or protocol removes incompatible continuation fields from the working projection while keeping original history.

For Anthropic, `max_output_tokens` maps to `max_tokens`; `token_parameter` is only used by OpenAI. `thinking: "enabled"` maps to adaptive thinking and requires a model supporting it; `disabled` is sent explicitly, and an omitted value leaves the provider default. `reasoning_effort` maps to `output_config.effort`. Parameters remain explicit and must be supported by the selected upstream model. No model-name guessing or automatic provider fallback is used.

Native Anthropic selects the existing Anthropic usage normalization for input, cache reads, cache creation and output. `usage_format` remains independently configurable on OpenAI-compatible gateways. Both protocols share the existing execution, budget, credential, request-size, cancellation, reconnect and receipt mechanisms; no new budget policy is introduced. Protocol-specific encoding and decoding live in `models/protocols`, with transport and request encoding boundaries in the existing model module.

Protocol references: [Messages](https://platform.claude.com/docs/en/api/messages), [streaming](https://platform.claude.com/docs/en/build-with-claude/streaming), [API versions](https://platform.claude.com/docs/en/api/versioning).

## Request encoding boundaries

The complete request is encoded once as compact UTF-8 JSON, checked against the 40 MiB limit using actual encoded bytes, and sent unchanged with `Content-Type: application/json`. Context permits 32 MiB of encoded images, leaving 8 MiB for text, tools and JSON framing; both use shared contracts constants. Each image remains limited to 5 MiB, with original hashes, current grants and path checks. Context estimates image cost rather than treating base64 characters as text tokens, so transport limits account for encoding expansion.

Oversized or invalid JSON is rejected before acquiring a connection or sending, with `request_sent: false`. This boundary does not alter Context, image grants or model output allowance, trim input, reset history or automatically resend.

## Streaming output boundaries

SSE lines and individual events remain limited to 1 MiB. Retained output is measured in UTF-8 bytes of text, refusals and tool-call IDs, names and arguments, including retained reasoning_content, reasoning_details and tool signatures. Repeated protocol framing and discarded metadata do not count.

Retention is bounded by `max(2 MiB, requested output tokens * 128 bytes)` and follows the actual outgoing allowance; 131072 tokens yields 16 MiB. This bounds transport and memory, without replacing provider token measurement or reducing the requested output allowance. Tool argument fragments are accumulated and joined on completion or failure.

Limit failures, broken streams, timeouts and protocol errors preserve accepted text, tool fragments and received usage. Unfinished calls remain in `ModelFailure.partial.tool_calls` and are saved as `discarded_tool_calls` on the model action receipt for reconciliation.

For ordinary generation, `ModelExecutor` reconnects at most five times after connection-establishment failure or a retryable interruption of a response stream, within the original Run and budget. A send with unknown outcome before response headers requires original-receipt reconciliation. Probes and summaries retain their own attempt limits. `model.reconnecting` records reconnect number, limit and original attempt ID.

## Preparation and attempt facts

`prepare_request` in `models/request.py` returns a PreparedRequest containing the uniquely encoded body, output allowance and actual byte measurement. Request, image, SSE and output-retention limits are shared in contracts/configuration.py with their existing defaults.

Context's itemized estimates feed root-budget accounting. The effective input window deducts the actual planned output allowance and safety reserve. The transaction rechecks the root budget and updates affected input limits if the allowance shrinks. Entering finalization prepares the request once with finalization guidance before sending, without adding an external attempt.

Preparation, entering send, HTTP response receipt and termination are stored on the original action's JSON metadata and same-transaction events. Reconnects and explicit retries retain `action_id`; each request has a separate `attempt_id` and usage record, and previous attempts enter `model_failures`. Streams write phase facts without persisting every text fragment. Missing send-stage reports from custom adapters remain unknown.

captured_output_bytes measures valid content retained by transport; saved_output_bytes measures text and tool fields actually saved after secret processing. Neither includes protocol framing. Reaching the generation allowance preserves finish_reason and marks incomplete; unfinished tool fragments enter only discarded_tool_calls. Explicit structured provider quota codes may classify quota; HTTP 403 alone cannot.

For HTTP 400/413 with structured `context_length_exceeded` or `max_context_length_exceeded`, the adapter records confirmed rejection and returns `MODEL_CONTEXT_REJECTED`. The default graph can recover once on the original action using a persisted, smaller projection. The graph owns this recovery; the model executor owns transport reconnection.

On success and failure, `input_comparison` links projection version, model/tool fingerprints, predicted input, provider input and deviation; unknown reports remain null. Cancellation propagates while preserving accepted text, tool fragments and usage on the original receipt. Live streams carry action/attempt, sequence and block ID. `models/stream.py` maintains only an active in-process projection and at most 16 reread snapshots totaling 16 MiB, never replacing durable receipts.

## Summaries and protocol fidelity

`Model.thinking`, `reasoning_effort` and generation parameters are sent only as explicitly configured. Tool continuations retain required provider reasoning fields and opaque signatures. Summaries never split logical tool groups. Deterministic configuration errors do not automatically repeat requests.

`summary_model_ref` selects the summary model and `ContextPolicy.summary` its policy. The `memory_tokens` text target is not a total generation limit. At most three justified attempts share the original budget and receipts. Empty text with length termination may adjust the allowance; unknown sends require reconciliation without a new key. If all attempts fail, preserve previous memory and subsequent durable facts/references; suspend the original graph if its hard window still cannot fit.
