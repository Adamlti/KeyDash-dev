# Keydash for Windows · offline usage tracker

Open **Keydash.exe** to see history saved by earlier versions on this PC.
The tracker never sends prompts, connects to providers or requests credentials.
Every launch and every click on **Refresh** rereads the local reports
you have linked, then updates the charts. **Local apps** also checks selected
log folders every 30 seconds. See [collection and provider formats](collection.md).
Older credentials in Windows Credential Manager are left alone.

## Link a daily report once

Earlier versions only stored the figures. Select each existing CSV once
after upgrading so Keydash knows where to find it.

1. Save your figures in a local UTF-8 CSV. Convert provider exports to one of
   the formats below. [Start with a blank template](usage-template.csv).
2. Click **Import CSV**, select OpenAI, Anthropic or Gemini and type a short
   account label. Use a different label for each organization or project.
   Keep credentials and personal data out of both labels and files.
3. Click **Choose report and import**. Pick a file stored directly on your device.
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
are taken as written.

## Keep the dashboard current

Save the next export at the same location and under the same name. Reopen
Keydash or click **Refresh** to update all linked accounts. The timestamp
shows when Keydash read the files. **Latest saved** shows the newest usage
and billing dates in local history separately. Dates older than yesterday
show their age. The dashboard counts missing days in the selected range,
including days before the first report. A recorded zero counts as present.
Keydash only scans folders you explicitly link in **Local apps**.

For each account, the last file chosen for usage supplies usage, and the
last file chosen for billing supplies charges. A combined file can supply
both. Selecting a new billing file leaves the usage link intact. Keep the
same headers when updating a file. If the layout or location changes,
use **Import CSV** to select the new file.

A missing or invalid file leaves the last good figures visible. Hover over
the warning to identify the file. Other files still refresh. Restore the
file and click **Refresh** to retry.

If two windows update the same account, a delayed automatic refresh can
retry once by rereading the file. It cannot restore a link you removed or
replaced. If a manual import or unlink is out of date, use **Review latest
version** to see the saved figures, or **Cancel** to close the dialog.
Reopen **Import CSV** to make a new decision.

Keydash saves the file paths in its local database. Keep each file dedicated
to one provider and account. To stop reading an account's reports, open
**Import CSV**, select the provider and account, and click **Unlink reports
and keep history**. This leaves the files and saved figures in place.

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
