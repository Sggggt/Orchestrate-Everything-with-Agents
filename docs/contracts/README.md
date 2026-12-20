# contracts module interface

Shared configuration, domain types, errors and schema validation. Construction and import do not start a Host.

Workspace write access uses `write_scope="project"` or `"configured"`. ProjectWorkspace defaults to configured access; an omitted Agent value inherits the project. An explicit Agent write mode selects its own write lists, including an empty configured list. Project/custom modes do not combine their write grants. These optional fields and the shared TOML conversion operations retain control protocol 8.0, OAP 1.0 and state schema 16; old stored records preserve their previous inheritance.

`contracts/paging.py` defines result and response-page limits; `contracts/execution.py` provides the public `ResumeExecutionLimits`. `RunSpec.display` uses `RunDisplay` for deterministic task titles, stages and item labels. Operation and tool validation share safe field diagnostics without echoing submitted values.

Source: [src/oea/contracts/](../../src/oea/contracts/)

## Python interface

- `contracts/configuration.py`: `Configuration`
- `contracts/configuration.py`: `Model`
  - `credential_name(cls, value)`
  - `endpoint(cls, value)`
  - `effective_window(self)`
  - `from_env(cls, *, prefix='OPENAI', **options)`
- `contracts/configuration.py`: `Instructions`
- `contracts/configuration.py`: `MCPBinding`
- `contracts/configuration.py`: `Tools`
  - `distinct(self)`
- `contracts/configuration.py`: `SkillBinding`
- `contracts/configuration.py`: `ContextPolicy`, `SummaryPolicy`, `ModelPricing`, `ProjectWorkspace`
- `contracts/configuration.py`: `Workspace`
- `contracts/configuration.py`: `Budget`
- `contracts/configuration.py`: `Delivery`
  - `valid_schema(cls, value)`
- `contracts/configuration.py`: `Execution`
  - `driver(self)`
- `contracts/configuration.py`: `CapabilityUse`
  - `consistent(self)`
- `contracts/configuration.py`: `UsePolicy`
- `contracts/configuration.py`: `Communication`
- `contracts/configuration.py`: `Manager`
- `contracts/configuration.py`: `AgentDefinition`
  - `unique_skills(self)`
- `contracts/configuration.py`: `manager_snapshot(definition)`
- `contracts/domain.py`: `Artifact`
  - `execution_owner(self)`
- `contracts/domain.py`: `RunResult`
- `contracts/domain.py`: `RunHandle`
- `contracts/domain.py`: `RunHandlingSelection` carries a Run identity and its original observation time for batch acknowledgement.
- `contracts/domain.py`: `RunSpec`
  - `unique_artifacts(cls, value)`
  - `bounded_input(cls, value)`
- `contracts/domain.py`: `MessageSpec`
- `contracts/domain.py`: `AgentDescriptor`
- `contracts/domain.py`: `Wait`
- `contracts/domain.py`: `Completion`
- `contracts/errors.py`: `execution_state(state, error=None)`
- `contracts/errors.py`: `RuntimeFault`
  - `as_dict(self)`
- `contracts/errors.py`: `AdapterFailure`
- `contracts/errors.py`: `require(condition, code: str, message: str, **kwargs)`
- `contracts/schema_validation.py`: `check_schema(schema)`
- `contracts/schema_validation.py`: `schema_validator(schema)`
- `contracts/schema_validation.py`: `validate_value(validator, value)`

## Dependencies and boundaries

Dependencies: the standard library and declared third-party dependencies.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

## Measurement, content and diagnostics

`contracts/measurement.py` defines `metric`, `value`, `unit` and `basis`. Boundary measurements also carry `limit`, `limit_source`, `policy_revision` and `decision`. Supported bases are measured, tokenizer_estimate, heuristic_estimate, provider_reported and unknown. Unknown values are null; an unknown limit produces an unknown decision.

`content_view` distinguishes full, excerpt, page and summarized content, with integrity, source_ref, source_complete, range and next_offset. The range unit agrees with offset_unit: unicode_codepoint for text/JSON pages and byte for artifacts. Callers use the returned continuation position. Reading the final page does not prove the original output was complete. Partial, truncated and incomplete distinguish interrupted content, capture limits and unfinished generation.

`RuntimeFault` retains cause and exposes origin, stage, purpose, reason, action_id, attempt_id, measurement, evidence_ref and continuation. The ordinary `diagnostic` function derives a display projection from these facts. provider_accepted remains null without evidence; entering send, receiving a response and reported billable usage are separate facts.

Control protocol 8.0 configuration, MCP and Web share these types. Total input, uncached input, cost and finalization/recovery reserves use distinct fields. `MessageSpec` carries a board and free-form content: `notify_only=False` requests directed handling and `True` sends a notice, without a message-purpose enum. A directed reply combines `reply_to` with recipient fields. New definitions default to `manager=None`; an explicitly configured manager uses OEA's fixed graph/tools and separate editable duties, context and budget. A null manager model reference follows the Agent default. Native Workspace policy remains distinct from explicit trusted mode.

## Conversation images

Control protocol 8.0 accepts optional `image_ids` on `runs.submit` and `messages.send` inside `spec`. Supply up to four distinct completed upload IDs from the same ordinary session. The combined limit with `artifact_ids` is 32 distinct references. Direct input is limited to PNG, JPEG and WebP, 5 MiB and 20 megapixels per image. The Host verifies scope and content before forwarding images. A compatible model is required. This field does not grant filesystem access or change OAP 1.0.

History can include upload IDs in the source metadata. The [Android protocol](../mobile.md) and [Agent Provider v1](../plugins/agent-providers.md) project them onto message items. Only the outgoing model or plugin request carries encoded pixels.
