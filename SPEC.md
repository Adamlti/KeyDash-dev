# Keydash setup contract

Keydash is a local Windows desktop dashboard built with Python 3.13 and PySide6.
The product will let a user name a provider key, send a test prompt for that key,
and see daily usage, spend and estimated funds left. SQLite holds local history.
The OS keyring holds credentials. There is no hosted component.

## Scope and checkpoints

1. Establish this contract, dependency pins, pre-commit scan and verification gate.
   Review the spec, architecture and lint configuration before app work.
2. Build one offline path. Add and name `test-key-not-real-0001`, store it via
   the keyring interface, send one test prompt through FakeAdapter, record one
   usage row, and refresh a card showing `•••0001` and exact synthetic spend.
   Show the full gate output and a screenshot using only the fake key. Wait.
3. Build and launch a PyInstaller Windows executable from a committed spec.
   Verify frozen keyring access separately from automated tests with a disposable
   fake credential and clean it up. Inspect the archive for credentials, databases
   and logs. Demonstrate failing guards on disposable inputs and remove them.
   Run the Windows CI gate with read-only contents, no secrets, full-history
   Gitleaks, dependency audit and executable build. Review the complete diff for
   weakened guards. Show evidence and the Git log, then stop.

No production provider integration, general dashboard features or milestone 1
in setup. No chat, sync, website, Alerts, Settings or Tray. Never rotate keys.

## Dependency direction

Overview, Keys and Analytics belong to presentation. They call KeyService,
UsageService, QuotaService and PricingService in application. Application uses
ProviderAdapter and infrastructure ports. Gemini, OpenAI, Anthropic and Custom
are future adapter choices. Adapters may use infrastructure. Infrastructure
owns SQLite, OS keyring, HTTP and redacting logs. No reverse dependencies,
direct UI access to adapters or infrastructure, or cross-provider imports.
Domain types depend on no layer. See [architecture](docs/architecture.md).

## Acceptance map

Test names below are the feature map. They are required evidence for the slice,
not claims that those tests already pass. Use synthetic data only. The five
property checks use Hypothesis. Run GUI tests offscreen.

| Invariant | Required behavior | Test names |
| --- | --- | --- |
| 1 | Only the key store and HTTP auth injection may handle raw values. Elsewhere use opaque key IDs or a distinct Secret. Show only three bullets and the last four characters. Reject serialization. | `test_mask_never_discloses_secret` (property), `test_secret_rejects_serialization` |
| 2 | No real keys in source, tests, fixtures, logs, screenshots or chat. A fake canary must be absent from rendered errors, logs, tracebacks and UI. | `test_canary_absent_from_logs_tracebacks_and_ui`, `test_card_shows_mask_and_exact_spend` |
| 3 | A keyring read or write failure stops the operation. No plaintext fallback, orphaned metadata or outgoing request. | `test_keyring_failure_stops_operation` |
| 4 | Use Decimal or integer micro-dollars. Daily buckets partition exact totals. Use aware instants and Pacific civil midnight for Gemini, including DST changes. | `test_daily_sums_equal_total` (property), `test_pacific_reset_across_dst` |
| 5 | Missing pricing or usage means unknown cost, totals and dependent estimates. Display unknown. Never substitute zero or guess. | `test_unknown_pricing_propagates` (property), `test_missing_usage_is_unknown` |
| 6 | Count each Gemini request ID once per project label across keys. Separate projects remain independent. No per-key summing or rotation. | `test_quota_counts_each_request_once_per_project` (property), `test_rate_limit_never_rotates_key` |
| 7 | Estimated balance equals the anchor amount minus spend from the anchor instant onward. Show “estimated” and the anchor date. Nonnegative additional spend cannot increase it. | `test_anchor_is_monotone` (property), `test_estimate_uses_anchor_date_and_excludes_prior_spend` |
| 8 | Send credentials only to catalog or explicitly confirmed hosts. Require HTTPS except localhost. Never forward auth across origins. | `test_only_approved_destinations_receive_auth`, `test_cross_origin_redirect_has_no_auth` |
| 9 | Fail real socket attempts. Use isolated fake keyring and injected MockTransport. Unexpected requests fail. | `test_network_guard_rejects_sockets`, `test_fake_keyring_is_isolated` |
| 10 | Never weaken a guard, test or lint rule to pass. Stop and ask if one appears wrong. Keep negative probes and verify failures. | `test_guard_rejects_forbidden_content`, `test_guard_rejects_tracked_artifacts`, Phase 3 violation transcripts |

## Walking slice evidence

- `test_fake_prompt_records_one_row` verifies key ID, request ID, token counts,
  timestamp and exact cost against independent fixture expectations. No raw key
  or prompt in the ledger.
- `test_adapter_golden_responses` parameterizes success, 401, 429, malformed
  payload and missing usage. Only explicit invalid credentials produce an
  invalid-key result. `test_invalid_key_error_is_scrubbed` checks its safe text.
- `test_window_opens_offscreen`, `test_add_dialog_validates` and
  `test_slow_transport_preserves_ui_heartbeat` cover startup, empty or invalid
  input, and a responsive event loop during a delayed request.

## Verification

Use `python scripts/check.py` for Ruff, mypy, import-linter, pytest and repository
audits. Run `python -m pytest -q` after each change, once via the gate when using
it. Never repeat a green suite unchanged. Fix failing tests within five attempts
or stop and report. Never commit deliberate violations. Commit each verified
version and wait at each checkpoint.
