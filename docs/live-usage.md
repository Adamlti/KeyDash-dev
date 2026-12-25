# Keydash for Windows · offline usage tracker

Open **Keydash.exe** to see history saved by earlier versions on this PC.
The tracker never sends prompts, connects to providers or requests credentials.
It does not monitor other apps. **Reload local data** reads the local database.
Older credentials in Windows Credential Manager are left alone.

## Import a daily report

1. Save your figures in a local UTF-8 CSV. Convert provider exports to one of
   the formats below. [Start with a blank template](usage-template.csv).
2. Click **Import CSV**, select OpenAI, Anthropic or Gemini and type a short
   account label. Use a different label for each organization or project.
   Keep credentials and personal data out of both labels and files.
3. Click **Choose CSV and import**. Pick a file stored directly on your device.
   Copy files from shares, linked folders or cloud drives to local storage first.

Example with fictional daily totals

```csv
date,requests,input_tokens,output_tokens,usd
2026-03-01,12,8000,1200,0.45
2026-03-03,0,0,0,-0.05
```

For usage alone use `date,requests,input_tokens,output_tokens`. For charges
alone use `date,usd`. Use the exact column order and one row per date.
Use nonnegative whole counts and plain USD decimals, including negative
credits. Charges round to the nearest millionth of a dollar, ties to even.
Each file is limited to one million characters. A malformed row or repeated
date rejects the whole file.

Importing again replaces only the figures supplied for that provider,
account and date. For instance, importing a correction to charges leaves
usage intact. Use matching day boundaries for separate exports. Report dates
are taken as written. Reimport to add activity since the last export.

## Read your charts

Choose the source and a 7, 14 or 30 day window. The initial window ends on
the latest saved date. Hover over bars for daily values. Each subtotal covers
the indicated days only. Gray marks missing information. Zero is a known value.
Gold shows a credit. Reported USD comes from the file or a previously saved
billing report. Keydash cannot verify these figures against a provider.

Earlier local request history is shown separately by key. Those costs are
estimates. Missing usage or pricing leaves the affected total unknown.
Gemini request history uses Pacific dates and other history uses UTC.
Imported figures, prior billing reports and local history are never added
together. The app continues to use the existing local Keydash database.
