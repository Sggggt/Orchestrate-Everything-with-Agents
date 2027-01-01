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

## Usage center

Open **Usage** in the workbench or on a personal phone. Click a device row to filter, then select **All computers** to return. Choose today, 7, 30 or 90 days. Daily views use the requesting device's UTC offset. Today uses hourly buckets. Incoming, outgoing and cached tokens are shown separately in model details. Cache reads stay inside input totals.

The center reads settled OEA model attempts, including their original prices. Reservations, unresolved calls and local task budgets remain in the run ledger. Grouped work and child runs are counted at the individual call, never by summing overlapping budget views. Application runs are excluded.

### Provider data

Enable each source under **Usage settings**. The Host reads supported local history incrementally. It retains usage facts and offsets without importing chat text into the dashboard. Turning a source off removes its imported metrics. Keep a tool enabled in Plugins to collect new data.

| Source | Coverage |
| --- | --- |
| [Codex](https://developers.openai.com/codex/app-server/) | App Server and local session or archive records. A [response](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/protocol.rs) supersedes a counter only for a matching thread, cumulative endpoint and usage interval. Repeated response IDs count once. |
| [Claude Code](https://code.claude.com/docs/en/agent-sdk/cost-tracking) | Assistant message usage and reported limits. Reads project and child transcripts under the Claude config directory. |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) | Recognized assistant events in session logs, including compressed logs. |
| [Hermes](https://github.com/NousResearch/hermes-agent/blob/main/persistence/sqlite/_schema_ddl.py) | Reads per-model totals with the full native key, including billing mode. Single calls use the recorded time, including a single additional call confirmed by successive cumulative reports. Session aggregates use an available observation or session timestamp, are marked approximate and stay out of hourly and daily bars. A source correction replaces affected increments with the corrected snapshot. |
| Antigravity | Live cost when the ACP client reports it. The context meter cannot identify subscription limits or reconstruct older spending. |

Availability depends on the tool version, login and native retention. A client may expose only part of a period. The next enabled import revisits earlier Codex files and replaces merged Hermes records where the source still exists. A default zero amount in Hermes needs settlement evidence before it can appear as billed. [Included and estimated charges](https://github.com/NousResearch/hermes-agent/blob/main/agent/usage_pricing.py) stay separate.

Unknown payment types are excluded from API and subscription totals until classified. Choose a fallback for unclassified records, or explicitly reclassify all local records of a tool including history. Automatic classification restores the recorded billing information. Reclassification leaves source files and original amounts intact. Subscription equivalents use estimated rates. Unknown prices retain token counts. Each currency has its own totals.

Display estimates use the exact model or a recognized dated alias. The built-in USD price table uses standard rates from the [OpenAI model catalog](https://developers.openai.com/api/docs/models), including [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4) and [GPT-5.5](https://developers.openai.com/api/docs/models/gpt-5.5), and [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing). Claude cache writes use the five-minute rate. [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing) estimates use peak rates, so off-peak costs can be lower. Special tiers, regional pricing and provider discounts can change the bill. Set custom prices per million tokens or restore automatic prices. Display preferences do not change the original budget ledger.

### Device sharing

On the computer that runs the tools, open **Usage settings** and choose which connected computers may read its usage totals. The permission is separate from project and tool sharing. Usage belongs to the computer running the Agent or provider. A phone controls its paired computer and never has its own usage row. A projected provider counts only on the computer running its native client. OEA assistants run and accrue model usage on the project computer. A full personal phone can view its Host's combined totals. Restricted personal phones see only attributable usage in authorized projects. A collaborator's phone cannot read host-wide totals. Subscription limits belong to the account. The same identifiable account appears once across computers even while its local spend is filtered.

### Shared operations

Quota readings match by provider, stable account identity and meter. Desktop and Android show each identified account once, with separate limits for different meters. A live observation takes precedence over imported history for the same account and meter. A Codex chat shows only its own account's main limit. Without a confirmed Codex identity the chat shows no quota.

Expand **Unattributed quota readings** to see snapshots without an account ID. These can come from a previously displayed account. If a provider has no identified account in the selected view, the most recent unidentified reading stays visible and the remaining readings can be expanded. These display rules leave historical usage and provider billing unchanged.

- `usage.summary` accepts `days` (1, 7, 30 or 90), `offset` (minutes east of UTC), optional `project_id` and `refresh`. Each device returns `items`, `limits`, `updated_at`, inclusive `period_start` and exclusive `period_end` in milliseconds. An offline snapshot is used only within its original reporting period. Manual refresh also asks authorized computers to scan history, with one forced scan per receiving computer per ten seconds. Amounts are integer millionths of the indicated currency. An item with `time_precision=aggregate` has `bucket=-1`.
- `usage.settings` reads local source choices, device grants, built-in prices and overrides.
- `usage.configure` changes one setting. Send `provider` with `enabled` or `billing` (automatic `auto`, fallback `api` or `subscription`, explicit reclassification `force_api` or `force_subscription`), `peer_id` with `shared`, or `model` with `rates` containing `currency`, `input`, `output` and optional `read` and `write`. Omit rates to clear the override.
