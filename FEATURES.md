# Concurrent dashboard updates

The offline dashboard must keep the most recent accepted values when two windows
share local history. Saving app usage, removing superseded choices and advancing
the source version are atomic. A late scan cannot overwrite a later committed
correction or a user's choice. Automatic checks may retry a version conflict
once using current inputs. A stale manual decision is never replayed.

If another window has changed the selected record, the dashboard tells the
user the decision was not saved. **Review latest version** opens the latest
available copies and **Cancel** dismisses the notice. A new choice requires
explicit confirmation. No prompt text, raw IDs or private paths belong in
the notice. No original log files are rewritten.

Report imports protect usage and billing together. An outdated refresh may not
relink a removed file, replace a different file or override a newer import
with previously read figures. Unrelated sources continue updating.

## Public interfaces for offline examples

- `keydash.main.tracker(database_path)` opens one independent client per call.
  `client.collector.link(folder, "App log", "OpenAI", "Demo")` returns a scope.
  Write local UTF-8 `*.usage.jsonl` files with one JSON object per line containing
  `request_id`, `provider`, offset-aware ISO `timestamp`, `input_tokens` and
  `output_tokens`. Copies share an ID. Use only synthetic records.
- `collector.scan()` is a single attempt. `collector.scan_with_retry()` handles
  automatic checks. Each returns `failed` and `details`. Each source detail
  has `scope` and `conflicts`. A conflict has `options` and `selected`.
  Each option has `day`, `usage.inputs` and `usage.outputs`.
  `collector.resolve(conflict, option)` accepts only a current explicit choice.
  Stale choices raise `keydash.domain.InputError`. A no-op rescan must leave
  a valid open selection usable.
- `client.read(keydash.application.tracking.Source(scope))` returns `usage`
  keyed by date with `requests`, `usage.inputs`, `usage.outputs`, and separate
  `charges` keyed by date in integer micro-dollars.
- `keydash.presentation.window.TrackerWindow(client)` opens the dashboard.
  Wait for `window.apps.job is None` after asynchronous operations. Click
  `window.apps.review` to open `window.apps.picker`. Choose a row with
  `picker.copies.selectRow(index)` (input tokens in column 3) and click
  `picker.save`. A stale decision shows `window.apps.latest` and
  `window.apps.dismiss` buttons. The message includes "Choice not saved"
  in `window.freshness.text()`. Review opens a refreshed picker if copies
  still conflict. The saved option remains selected until the user changes it.
  `window.tokens.amount.text()` gives the formatted token total.
