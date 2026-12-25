# Keydash for Windows

## Test a key

Open **Keys → Add key**. Offline demo is the default. Select OpenAI, Anthropic
or Gemini to use a standard API key. For Gemini use the same project label
for every key in that project. Give the key a name without credentials.
Only enter credentials in password fields on your computer.

Saving a key does not contact the provider. **Send live** asks for confirmation
before each request. Confirming sends your prompt and the selected credential
to that provider. The limit is 2,000 prompt characters and 256 output tokens.
Your provider may charge you. Keydash does not retry. If the outcome is
uncertain, check provider activity before you send again.

**Dashboard** charts locally recorded requests and token counts for one key.
Choose a 7, 14 or 30 day window and an end date. Gemini uses Pacific dates.
Other providers use UTC. Hover over a bar for details. A missing token count
makes the token total unknown. The synthetic demo has its own fixed rates.
Live per-key prices remain unknown because account reports cover other activity.

## Check real charges

Open **Billing**. Choose the provider, source and a distinct label for each
account. Reusing a label for a different organization can mix their histories.

- **Provider report** fetches 30 completed UTC days. Use an authorized
  [OpenAI organization billing credential](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs)
  or [Anthropic analytics credential](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api).
  Keydash requests reports only and does not save this credential. Use the
  narrowest permissions your provider permits. Reports can lag or change.
- **CSV import** works for all three providers. For Gemini, prepare daily USD
  totals from your [Google Cloud billing records](https://docs.cloud.google.com/billing/docs/how-to/cost-table).
  Filter to the desired account and service before preparing the file. Use UTF-8,
  the exact header below and one net USD amount per date. An unmodified invoice
  export with extra columns will be rejected. Negative values represent credits.

```csv
date,usd
2026-01-30,2.75
2026-01-31,-0.15
```

Repeated CSV imports replace matching dates within the same account and source.
Successful nonempty provider reports replace their entire 30-day window.
Any date omitted from a replacement report becomes unknown.
CSV and provider reports are displayed separately. Gray marks mean missing
data. Check how many days contributed to the subtotal. A failed or empty
download leaves previous records in place. The update time is local retrieval
time displayed in UTC. Consult the provider invoice for the final bill.

The existing local history stays in place. Windows Credential Manager keeps
prompt keys. SQLite stores masked metadata, activity and billing totals.
Provider prompts use [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/methods/create),
[Anthropic Messages](https://platform.claude.com/docs/en/api/messages/create)
and [Gemini content generation](https://ai.google.dev/api/generate-content).
