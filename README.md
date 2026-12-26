# Keydash

[![Windows verification](https://github.com/Adamlti/KeyDash-dev/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/Adamlti/KeyDash-dev/actions/workflows/windows.yml)

**Keydash is an offline Windows dashboard for developers tracking API usage and spending across OpenAI, Anthropic and Gemini.** See how many requests a test run generated, how input and output tokens changed after a code change, and what your provider reported in USD.

Keydash reads local CSV reports and keeps a history in SQLite. It never asks for an API key, sends prompts, downloads billing data or intercepts traffic from your applications.

[Run locally](#run-locally) · [Try the sample](#try-the-sample) · [Prepare a report](#prepare-a-report) · [Build for Windows](#build-for-windows)

## What you can track

| Dashboard view | What it shows | A question it helps answer |
| --- | --- | --- |
| Tokens | Daily input and output tokens in a stacked chart | Did a larger context window increase input usage? |
| Requests | Daily call counts for the selected source | Did a retry loop multiply calls during testing? |
| Reported USD | Charges and credits supplied by your report | Did spending rise on the same day as request volume? |

Select a source, choose **7, 14 or 30 days**, and set the end date. The first view ends on the latest saved day. Hover over a bar for its daily values.

### Tracking individual API keys

The detail you can see depends on your export. For a per-key view, prepare a separate daily report for each key and give it a safe label such as `search-dev` or `search-staging`. Never put the secret itself in a label, filename or CSV.

If you only have organization-wide costs, keep them under a separate label such as `team-billing`. Keydash cannot divide a shared bill among individual keys. It also keeps older per-key estimates separate from imported charges.

## Run locally

Use **Windows x64**, **Python 3.13** and **Git**. In PowerShell, check that `python --version` reports 3.13, then run the following commands.

```powershell
git clone https://github.com/Adamlti/KeyDash-dev.git
Set-Location KeyDash-dev
python -m venv .venv
$env:Path = "$PWD\.venv\Scripts;$env:Path"
python -m pip install --require-hashes -r requirements.txt
$env:PYTHONPATH = "$PWD\src"
python -m keydash.main
```

Cloning and installing packages require internet access. Once installed, the dashboard runs offline. If you already have a packaged build, open `Keydash.exe` directly.

## Try the sample

1. Open **Import CSV**, choose **OpenAI** and enter `Example dev` as the account label.
2. Click **Choose CSV and import** and select [docs/example-usage.csv](docs/example-usage.csv) from your local checkout.
3. Check the three charts. The fictional report contains **30 requests**, **24,000 tokens** and **$1.15** in net charges across three reported days.

The sample skips March 3 and records a credit on March 4. The missing day appears in gray. March 4 has a known request count of zero and a gold credit bar. The coverage label tells you how many days contributed to each subtotal.

## Prepare a report

Convert a provider export or your application's usage logs to a **UTF-8 CSV** with one row per calendar day. Use the [blank template](docs/usage-template.csv) or one of these exact headers.

| Contents | Header |
| --- | --- |
| Usage and charges | `date,requests,input_tokens,output_tokens,usd` |
| Usage only | `date,requests,input_tokens,output_tokens` |
| Charges only | `date,usd` |

- Use `YYYY-MM-DD` dates and nonnegative whole numbers for counts. Aggregate multiple requests on the same day before importing.
- Express USD as a plain decimal such as `0.45`. Use negative values for credits. If you have no billing data, choose the usage-only format so the cost stays unknown.
- Use the same day boundaries for separate usage and billing files. Keydash takes CSV dates as written.
- Each file can contain up to 1,000,000 characters. A duplicate date or malformed row rejects the entire file and preserves the previous figures.

## Keep reports up to date

**Link each report once.** Save the next export under the same filename in the same local folder. Keydash rereads linked files at startup and whenever you click **Refresh**. The refresh time tells you when the files were read. Check the latest report date to see how current the figures are.

| When you… | Keydash… |
| --- | --- |
| Import the same report again | Replaces matching daily figures without double counting. |
| Import a billing correction | Updates the supplied charges and retains usage counts and other dates. |
| Link separate usage and billing files | Uses the latest file linked for each type of data under that provider and label. |
| Move a file or supply an invalid export | Keeps the last valid figures, identifies the failed file on hover and continues with other files. |
| Choose **Unlink reports and keep history** in the import dialog | Stops reading that account's files and keeps the saved totals. |

If a file moves or its columns change, use **Import CSV** to link it again. See the [report guide](docs/live-usage.md) for more examples and upgrade instructions.

## Local data and privacy

Keydash stores daily figures, account labels and linked file paths in `%LOCALAPPDATA%\Keydash\demo.db`. The existing database name preserves history from earlier versions. Close the app before copying the database for backup.

Keep personal reports outside the repository. Keep files on a local drive. Keydash rejects network shares, linked directories and online-only files. When reporting a bug, reproduce it with the sample data and omit credentials, private paths and billing exports.

## Build for Windows

From the repository root, use the same PowerShell session and virtual environment as above. Close any running copy of the executable before rebuilding.

```powershell
python scripts/check.py
python -m PyInstaller --noconfirm --clean Keydash.spec
python scripts/verify_archive.py
```

The build produces `dist\Keydash.exe`. The archive check rejects provider clients, the simulator and private data files. See [Windows packaging and verification](docs/packaging.md) for the dependency audit and optional local diagnostic.

## Contributing

Start with the [tracker](src/keydash/application/tracking.py) for import and refresh behavior, the [SQLite ledger](src/keydash/infrastructure/ledger.py) for persistence, or the [desktop window](src/keydash/presentation/window.py) and [charts](src/keydash/presentation/charts.py) for the interface.

Add a regression test under [tests](tests/) and run `python scripts/check.py` before submitting a change. It runs lint, type checks, import rules, isolated tests and a repository audit. Tests use synthetic data and block real network and credential access. The [Windows workflow](.github/workflows/windows.yml) also scans Git history for secrets, audits dependencies and checks the packaged executable.
