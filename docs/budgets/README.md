# budgets module interface

Work-cost ledgers, transactional reservations, normalized provider usage and traceable corrections; no execution slots or concurrency admission. Source: [src/oea/budgets/](../../src/oea/budgets/).

`Budgets.create` creates project/session budgets. Child Runs, subgraphs, summaries and recovery share the original root ledger. `model` reserves before sending and `settle` settles the original attempt; replayed receipts never charge twice, and late reports correct the original item. `headroom` and `tails` expose finalization/recovery allowance; `get` and `for_run` read facts.

Workbench token budgets use `max_uncached_input_tokens` and `max_output_tokens`. Confirmed provider cache hits are deducted from the input budget; new input that writes a cache still counts. Before sending, reserve the full current estimate, then release confirmed hits during settlement. Unknown usage retains its estimate. Context windows and full-input statistics continue counting cached input.

In Agent settings, open **Tools and run settings** and find **Run budget**. **Uncached input token limit** applies to cumulative input after confirmed cache hits are deducted. The optional **Total input token limit (including cached tokens)** in **Advanced settings** counts the full input. If both limits are set, both apply to subsequent work.

`ModelPricing` pins currency, revision and per-million-token input/output/cache-read/cache-write rates. Cached tokens remain part of full input/context while cost uses configured rates. Reasoning already included in output is not added again. Missing cache prices require an explicit upper bound; unreliable prices cannot be reported as known cost. The hot path does not fetch prices or exchange rates.

`max_cost` bounds local cost commitments based on request estimates and generation allowances. Actual provider usage can correct reservations; a local input estimate cannot guarantee the exact provider bill.

Exploration retains `finalization_fraction` and `recovery_fraction`. Before a large request would consume finalization reserve, prepare it again locally with finalization guidance, without an extra provider request. Finalization and recovery use their existing reserves. Hard limits never prevent saving files, logs and partial results already produced.

| Usage scope | Contents |
| --- | --- |
| `run_direct` | Actions of this Run |
| `root_work` | This root work and its children |
| `shared_budget` | The complete shared ledger |

Direct usage does not grow with sibling work. Reports include scope, child-work marker, measurement time and price revision. `provider_reported` contains only provider reports and is null when absent; `estimated`, `reserved` and `needs_review` distinguish estimates, in-flight reservations and unresolved usage. `cost.currencies` retains settled, estimated, in-flight and unresolved amounts by currency, without blindly adding them. `reserves` appears only in shared-budget scope and remains inside the original budget.

Raw usage, normalization revision and price snapshots remain in the original call's `usage_measurements`. A zero from local pre-send rejection is local accounting, not a provider report. Attempts record send, response, completed generation and failure separately; terminal state does not establish unknown historical facts.

Output-token caps are optional and default to no configured task cap. Model and task limits already saved remain effective. An unbounded provider generation is tracked as an unknown allowance, rather than fabricated as a known zero. Actual output is settled from the original provider receipt; a hard cost budget requires a valid bounded reservation before dispatch.
