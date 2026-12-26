# Local app collection and provider exports

## Connect a local app

Open **Local apps**, select the app and give the folder a short label. Click
**Choose folder and start**. Start with a single project if you want to
limit how much session history Keydash reads. No folder is selected by default.

| App | Typical folder under your Windows user profile | What counts as an event |
| --- | --- | --- |
| Codex | `.codex\sessions` or a dated subfolder | A change in cumulative input or output counts in a `rollout-*.jsonl` session. Repeated totals are ignored. |
| Claude Code | `.claude\projects` or one project | An assistant message with usage and a unique message ID. Input includes cache writes and reads. |
| Gemini CLI | `.gemini\tmp` or a project’s `chats` folder | A Gemini message with token data in a `session-*.json` or `session-*.jsonl` file. Tool input and thought output count once. |
| App log | A dedicated folder for one app and provider | One unique request ID in a `*.usage.jsonl` file in that folder. |

Keydash scans on startup, on **Refresh**, and every 30 seconds while open.
Changed files are read again in the background. Counts cover observed records
only. A usage event may represent a different unit from a billable request.
Missing usage records, unsupported versions and disabled history can leave gaps.
Gemini dates use Pacific time. Other app events use UTC.

Keydash scans up to three subfolder levels for Codex and Claude Code and two
for Gemini CLI. It skips hidden dot directories, network paths and linked
folders. One file may be up to 128 MiB. Each JSONL line may be up to 16 Mi
characters. A malformed line leaves that file’s previous records intact. The
next scan retries it. Hover over a warning for the affected app and label.

Session logs can include prompts, replies and tool results. Choose only
folders you are authorized to read. Keydash parses records in memory and saves
the folder location, label, provider, app, daily token counts and hashed event
IDs. It does not save message text. Reusing a label for the same app and
provider changes its linked folder and keeps earlier history. Use distinct
labels for unrelated projects. **Stop collecting and keep history** removes
the folder link. The source files stay untouched.

### Write events from another app

Use [the example folder](examples/writer). Have the application append one
UTF-8 JSON object per line to a local file such as `daily.usage.jsonl`.
Keep IDs stable across retries and unique across files for that source.
Provide a timestamp with an explicit offset and nonnegative whole counts.

```json
{"provider":"OpenAI","timestamp":"2026-03-09T10:00:00Z","request_id":"example-1","input_tokens":80,"output_tokens":20}
```

Choose **App log** and select the matching provider. Use a separate folder for
each provider. Conflicting providers reject the file. App logs cannot set
charges or run prompts.

## Provider exports

Open **Import CSV**, select a provider and label, then **Choose report and
import**. The picker accepts CSV, JSON, JSONL and NDJSON. Each report is
limited to one million characters. For usage and costs under the same label,
link the two reports separately. Keep app activity and provider totals separate
to avoid double counting. Use USD only.

| Source | Accepted files | Accounting |
| --- | --- | --- |
| OpenAI | Daily UTC usage and cost JSON buckets, the Cookbook report, or CSV with `start_time` (Unix seconds) or `start_time_iso` and either `num_model_requests,input_tokens,output_tokens` or `amount_currency,amount_value` | Cached inputs are already included. Dollar line items and credits sum by day. |
| Anthropic | Daily UTC JSON rows with `starting_at`, `ending_at` and `usage`, `cost` or legacy `results`. CSV with `usage_date` and `cost_usd` or `input_tokens,cache_creation_input_tokens,cache_read_input_tokens,output_tokens`. Usage CSV may include `requests` and `cost_usd`. | JSON amount is in fractional cents. CSV cost is in dollars. Missing request counts stay unknown. |
| Gemini | Google Cloud Billing standard export as a JSON array or newline-delimited objects. Each row needs `service.description` of Gemini API or Generative Language API, `usage_start_time`, `currency`, `cost` and a `credits` array. A daily CSV with `Date,Subtotal (USD)` is also accepted. | Filter to Gemini before exporting. JSON uses Pacific dates and sums signed credits with cost. Billing alone has no request or token totals. |

Use exact column names and ISO dates. Multiple provider rows on the same date
are added together, so exclude summary rows and repeated copies. For OpenAI
and Anthropic bucket responses, combine all pages before import, retaining
one `data` array with `has_more` false and no next cursor. Keydash rejects
incomplete pagination and intervals other than one UTC day. For other formats
use the [standard daily CSV guide](live-usage.md).

## Compatibility evidence

Use a separate label for each example. Restart Keydash and click **Refresh**.
The values should stay unchanged.

| Evidence | Expected result | Scope |
| --- | --- | --- |
| [OpenAI Cookbook sample](https://github.com/openai/openai-cookbook/blob/main/examples/completions_usage_api/sample.json) | 7 requests, 590 tokens, USD 0.355 | The published synthetic file was imported directly and checked against the [published totals](https://developers.openai.com/cookbook/examples/completions_usage_api). |
| [OpenAI daily CSV](examples/openai-usage.csv) | 5 requests, 390 tokens | Constructed two-model example. |
| [Anthropic daily JSON](examples/anthropic-usage.json) | 4,210 requests, 5,590,800 tokens | Uses the numerical fields from [Anthropic’s documented example](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api). The example row is wrapped as a complete one-day file. |
| [Gemini billing JSONL](examples/gemini-billing.jsonl) | USD 1.23 after credits, usage unknown | Constructed rows based on the [Google Cloud Billing standard export schema](https://docs.cloud.google.com/billing/docs/how-to/export-data-bigquery-tables/standard-usage). |

[Provider tests](../tests/test_provider_exports.py) check rounding, unknowns,
credits, date boundaries and invalid reports. [Example tests](../tests/test_examples.py)
check the files included here through the dashboard.
[App tests](../tests/test_collection_apps.py) use synthetic log formats.
These checks cover the listed shapes. Individual account exports, localized
column names and every CLI version have not been verified.
