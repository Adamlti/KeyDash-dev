# Provider reports

Open **KeydashReports.exe → Provider reports** and choose your provider.
If a regular key cannot retrieve the report, Keydash explains the limitation
before asking for any secret. You can still use the original **Keydash.exe**
for local data. Both editions use the same local dashboard database.

| Provider | What a regular key can read here | Alternative |
| --- | --- | --- |
| Gemini | Google does not expose aggregate usage or remaining quota through a regular AI Studio key. [Google's explanation](https://discuss.ai.google.dev/t/official-way-to-check-own-usage-limits-gemini-subscription-ai-studio-api-key-for-a-read-only-widget/206986) and [project limits](https://ai.google.dev/gemini-api/docs/rate-limits). | Check [AI Studio](https://aistudio.google.com/usage), select **Local apps** for Gemini CLI activity or import a supported billing export. |
| OpenAI | The [usage](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/completions) and [cost](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs) endpoints require organization reporting access. | Use local app logs or an export. |
| Anthropic | The [analytics API](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api) requires additional permissions. | Use Claude Code logs or an export. |
| OpenRouter | [Current key](https://openrouter.ai/docs/api/reference/limits) reports spending in credits and any remaining key limit. | See the steps below. |
| Other | Keydash has no verified direct connection yet. | [Supported local formats](collection.md). |

Local logs show observed events. They cannot establish which key paid for a
request unless the original source supplies that information. Keydash keeps
these totals separate. Admin and organization reporting credentials are
deferred. Do not paste elevated credentials.

## Connect an OpenRouter key

1. Select **OpenRouter**. Give the connection a unique, non-secret label.
2. Enter a standard key in the password field. **Save key and read spending**
   authorizes a read now, at startup and each time you click **Refresh**.
   Only the read-only edition performs these checks.
3. Select the masked key in the dashboard. The graph shows the last observed
   spending for each UTC day. Refreshing a day replaces that day's observation.
   Days can be partial. Gray days have no recorded check. The service does
   not supply the key's complete historical series, token counts or request
   counts in this report.
4. The latest day, week, month, lifetime and remaining key limit are separate
   values from the provider. The remaining limit is specific to this key.
   Unavailable figures are unknown. Failed checks preserve the last saved figures.
5. To stop future checks, open **Provider reports**, select the connection
   and click **Disconnect key and keep history**. This removes the local
   credential and leaves the provider's key and local observations intact.
   If removal fails, retry from the same dialog. A check already in flight
   cannot save after disconnect.

The key is stored in Windows Credential Manager. SQLite stores a masked suffix,
label, local identifier and spending observations. Keydash sends one HTTPS GET
to `https://openrouter.ai/api/v1/key` for each connected key per check. It sends
no prompt, local log, filename or import. Redirects are blocked. A key identified
as a management key by the response is disconnected.

## Build on Windows

After the [quick start](../README.md#quick-start), run these commands at the
repository root with the project environment active.

```powershell
python -m PyInstaller --noconfirm --clean KeydashReports.spec
python -m scripts.verify_reports
```

The output is `dist\KeydashReports.exe`. Tests use a simulated provider and a
memory vault. A passing check cannot verify an individual account's access.
