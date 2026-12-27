# Keydash

[![Windows verification](https://github.com/Adamlti/KeyDash-dev/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/Adamlti/KeyDash-dev/actions/workflows/windows.yml)

**Track AI usage and spending on Windows.** Choose the offline dashboard or the optional read-only edition. Neither sends prompts.

| Edition | What it can read |
| --- | --- |
| `Keydash.exe` | Local app logs, saved history and imported reports. Runs entirely offline. |
| `KeydashReports.exe` | The same local sources plus per-key spending from OpenRouter when you explicitly connect a standard key. |

**Using Gemini?** A regular Gemini key cannot retrieve historical usage or remaining quota. Open **Provider reports → Gemini** in the read-only edition for local tracking options. [What each provider makes available](docs/provider-reports.md)

### Offline dashboard

Keydash charts daily requests, input and output tokens, and reported USD charges for OpenAI, Anthropic and Gemini.

Choose **Local apps** to collect usage from Codex, Claude Code, Gemini CLI or your own app’s local logs. Keydash checks linked folders at startup, on **Refresh** and every 30 seconds while open. It never asks for API keys, sends prompts, contacts providers or intercepts traffic.

For reported charges, use **Import CSV**. It also accepts supported JSON reports. Linked exports refresh on startup and on **Refresh**. Save newer exports in the same place to update the figures.

[Connect an app](docs/collection.md#connect-a-local-app) · [Provider formats and test results](docs/collection.md#provider-exports)

[Quick start](#quick-start) · [Sample CSV](docs/example-usage.csv) · [Blank template](docs/usage-template.csv) · [Troubleshooting](#troubleshooting) · [Build for Windows](#build-for-windows)

![Sample for March 1–4. Three reported days total 24,000 tokens, 30 requests and $1.15 after a five-cent credit. March 3 has no report.](docs/sample-chart.svg)

## Quick start

**Already have `Keydash.exe`?** Open it and [try the sample](#try-the-sample).

**Running from source?** Use Windows x64, Python 3.13 and Git. Open PowerShell and run the following commands. Cloning and installing packages require internet access. The dashboard runs offline.

```powershell
git clone https://github.com/Adamlti/KeyDash-dev.git
Set-Location KeyDash-dev
python -m venv .venv
$env:Path = "$PWD\.venv\Scripts;$env:Path"
python -m pip install --require-hashes -r requirements.txt
$env:PYTHONPATH = "$PWD\src"
python -m keydash.main
```

For the optional read-only interface, run `python -m scripts.start_reports` in the same environment. [Build and verify the read-only edition](docs/provider-reports.md#build-on-windows).

### Try the sample

1. Save [example-usage.csv](docs/example-usage.csv) locally or use the copy in the repository’s `docs` folder.
2. Click **Import CSV**, select **OpenAI** and enter `Example dev` as the account label.
3. Click **Choose report and import** and select the sample. Expect **24,000 tokens**, **30 requests** and **$1.15** in net charges.

The dashboard opens on the latest saved day, March 4 in this example. Choose **7, 14 or 30 days** and hover over a bar for details. The default view shows **3 of 14 days** because the sample contains three daily rows.

- **March 3 is missing.** Gray marks a day with no report. It contributes nothing to the subtotal.
- **March 4 has zero requests.** The report explicitly records zero usage and a **$0.05 credit**, shown in gold.

## Try automatic collection

1. Open **Local apps**, select **App log** and **OpenAI**, and enter `Example writer`.
2. Click **Choose folder and start** and select [docs/examples/writer](docs/examples/writer). The dashboard should show **2 usage events** and **250 tokens**.
3. To disconnect, open **Local apps**, select the source, and click **Stop collecting and keep history**.

App logs and provider bills stay in separate views. The app counts observed usage events. Only provider reports supply reported charges. See [how to connect real sessions](docs/collection.md).

### Choose between conflicting copies

When two logs disagree about the same event, select the affected app in the dashboard and click **Resolve conflicts**. Compare the event time, usage day and token counts. Select the correct row and click **Use selected copy**. Keydash counts it once and leaves the original files untouched.

You can change a saved selection with **Review choices**. If another event still needs a decision, use **Resolve conflicts** and select the event marked **Choice saved**. [How saved choices work](docs/collection.md#resolve-warnings)

If another window saves a change first, Keydash warns you and keeps the newer figures. Click **Review latest version** to compare the current copies, or **Cancel** to leave the saved choice alone.

## Prepare your own report

Convert your provider export or application logs into a UTF-8 CSV with **one row per calendar day**. Start from the [blank template](docs/usage-template.csv) or use the exact header that matches your data.

| Data available | CSV header | Example row |
| --- | --- | --- |
| Usage and charges | `date,requests,input_tokens,output_tokens,usd` | `2026-03-01,12,8000,1200,0.45` |
| Usage only | `date,requests,input_tokens,output_tokens` | `2026-03-01,12,8000,1200` |
| Charges only | `date,usd` | `2026-03-01,0.45` |

Use `YYYY-MM-DD` dates, nonnegative whole counts and plain USD decimals. Enter credits as negative amounts. If costs are unavailable, use the usage-only header. Entering `0` means the charge was known to be zero.

### Choose a label that matches the report

- **Separate usage and billing files for the same account** — Import both under the same provider and label. Use matching day boundaries. Keydash reads dates as written.
- **Per-key usage** — Prepare a separate report for each key and use a label such as `search-dev`. Keep credentials out of labels, paths and reports.
- **Shared costs** — Use a separate label such as `team-billing`. Keydash cannot allocate an organization-wide bill to individual keys. Older per-key estimates stay separate from reported charges.

## Keep reports current

Save each updated export under the same name in the same local folder. Reopen Keydash or click **Refresh** to reread all linked accounts. The refresh time shows when Keydash read the files. **Latest saved** shows how recent the usage and billing figures are separately. Missing days stay unknown.

| Action | Result |
| --- | --- |
| Refresh the same file twice | Matching daily figures are replaced without double counting. |
| Correct a single day’s charges | Usage and all other dates stay intact. Omitting a date does not delete its history. |
| Link a new billing file after a combined report | The new file supplies charges. The original file still supplies usage. |
| Select **Import CSV** → choose the account → **Unlink reports and keep history** | Automatic imports stop for that account. Its saved figures and original files remain. |

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| Conflicting app records | Click **Resolve conflicts** to compare copies. Cancel to keep any previously accepted value until you decide. |
| Old or missing usage | Check when the app last recorded usage. Verify the linked folder and supported format. An idle app can also trigger the 24-hour warning. |
| Refresh shows a warning | Hover over the warning to identify the file. Restore it and click **Refresh**, or use **Import CSV** if its path or columns changed. Other files still refresh. |
| Import rejects a report | Check the header, column order and dates. Remove repeated rows or buckets, verify the service on Google Cloud exports and keep the file within 1,000,000 characters. An invalid row rejects the whole file and preserves your saved figures. |
| The file is on a share or cloud drive | Copy it to a local folder outside the repository. Keydash rejects network shares, linked directories and online-only files. |
| Older figures appear but never update | Earlier versions saved figures without file locations. Use **Import CSV** once for each report to link it. |

See the [report guide](docs/live-usage.md) for more examples and upgrade instructions.

## Privacy and backups

Keydash stores daily figures, account labels, linked paths and app usage events with hashed identifiers in `%LOCALAPPDATA%\Keydash\demo.db`. The database name preserves compatibility with earlier versions. Keydash parses selected session logs locally and discards chat content. Close Keydash before copying the database for backup. Back up your original reports separately.

Keep personal reports outside the repository. For bug reports, reproduce the problem with the sample and omit credentials, private paths and billing exports.

## Build for Windows

Close any running copy of the executable. From the repository root, use the same PowerShell session and virtual environment as in [Quick start](#quick-start).

```powershell
python scripts/check.py
python -m PyInstaller --noconfirm --clean Keydash.spec
python scripts/verify_archive.py
```

The build produces `dist\Keydash.exe`. The archive check rejects provider clients, the simulator and private data files. See [Windows packaging and verification](docs/packaging.md) for the dependency audit and optional local diagnostic.

## Contributing

Start with [imports and refresh](src/keydash/application/tracking.py), [SQLite storage](src/keydash/infrastructure/ledger.py), [the desktop window](src/keydash/presentation/window.py) or [charts](src/keydash/presentation/charts.py).

Add a regression test under [tests](tests/) and run `python scripts/check.py` before submitting a change. It checks lint, types, import rules, isolated tests and repository contents. Tests use synthetic data and block network and credential access. The [Windows workflow](.github/workflows/windows.yml) also scans history for secrets, audits dependencies and verifies the packaged executable.
