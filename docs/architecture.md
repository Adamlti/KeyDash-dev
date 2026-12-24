# Keydash architecture

The setup path uses a synthetic provider and local storage. The same application
interfaces will serve the other providers. Only the fake path ships in setup.

## Ownership and dependencies

| Module | Responsibility |
| --- | --- |
| `main.py` | Compose implementations and start the UI. No Qt Widgets import here. |
| `presentation/` | Own widgets and a worker boundary. Submit commands and render masked data on the GUI thread. |
| `application/` | Validate commands, select a provider, price usage, deduplicate and aggregate the ledger. |
| `adapters/` | Map one provider's request and response shapes to domain values. Each concrete adapter depends on the common base, never another provider. |
| `infrastructure/` | Own credential access, HTTP policy, persistence and sanitized diagnostics. |
| `domain.py` | Define immutable values and ports shared across layers. No layer imports. |

Dependencies point down the table. The UI reaches storage and adapters only
through application services. The composition root wires concrete dependencies.
Use structural protocols for injected stores, clocks and transports. Reserve
subclasses for varying provider behavior. Keep records as frozen, slotted
dataclasses with no I/O.

## Values and boundaries

- `KeyId` and `RequestId` are distinct opaque identifiers. A `KeyRef` has an ID,
  name, provider, optional project label and masked suffix. A `Secret` is a
  dedicated opaque class, never a str subclass or dataclass. Its text and repr
  are the masked suffix. It rejects pickle and JSON serialization. Never log a
  request, response, credential, prompt, exception body or user-supplied URL.
- The credential input hands an opaque reader to a factory owned by
  `infrastructure/key_store.py`. Only the store reads the value, validates it
  and wraps it. Clear the input immediately, including on failure. No raw
  string in a signal, view model or service parameter. Keyring stores by ID.
  Fail closed on backend errors. Persist metadata only after a successful write
  and compensate for metadata failures.
- `Usage` contains nonnegative integer input and output tokens. Missing data
  is `None`. A `LedgerEntry` contains request ID, key ID, provider, project label,
  model, aware UTC instant, optional usage and optional integer micro-dollar cost.
  Use a unique request ID in SQLite. Never persist headers, prompts or credentials.
- `Price` stores exact Decimal rates per million tokens, constructed from decimal
  text. Multiply each rate by its token count, add, then round once to whole
  micro-dollars using half-even. A known zero is distinct from unknown. If any
  selected cost is missing, its aggregate and dependent balance are unknown.
  `Anchor` records an aware instant and integer micro-dollar amount. Include
  entries at the instant. Label estimates with the date and never clamp debt.

## Service interfaces

| Operation | Result and contract |
| --- | --- |
| `KeyService.add(name, provider, secret, project)` | Validate nonblank name and credential, require a Gemini project label and return a KeyRef. |
| `UsageService.test_prompt(key_id, prompt)` | Resolve one key and issue one request off the GUI thread. Persist a sanitized result once. Return a card snapshot or safe typed failure. |
| `UsageService.daily(key_id, zone)` | Group by civil date after timezone conversion. Return token and cost totals with missing fields preserved. |
| `PricingService.cost(model, usage)` | Return integer micro-dollars or None. The fake rate table is test data only. |
| `PricingService.estimate(anchor, entries)` | Subtract known spend since the anchor or return unknown with anchor date. |
| `QuotaService.count(project, day)` | Count distinct Gemini request IDs for that label across keys in America/Los_Angeles. Use successive local midnights, including 23- and 25-hour days. |

`adapters/base.py` defines the `ProviderAdapter` ABC. Its abstract
`test_prompt(request, secret) -> PromptResult` accepts a typed request and a
Secret and returns normalized usage or a sanitized failure category.
FakeAdapter uses deterministic fixture responses. Gemini, OpenAI, Anthropic
and Custom will implement the same contract later. No untyped values cross
this boundary. Parse untrusted response fields before constructing records.

## Request path

1. The UI validates the name and hands off credential capture. The card receives
   only a KeyRef. A worker receives the selected ID and the transient prompt.
2. Application assigns a request ID and resolves the credential through the
   key store. The adapter constructs a provider-specific request.
3. `infrastructure/http.py` validates the normalized scheme, host and effective
   port against the catalog or explicit user confirmation before attaching auth.
   Reject userinfo, unapproved destinations and cleartext except exact localhost.
   Only `_inject_auth` unwraps the credential. Disable automatic redirect following.
   Reject cross-origin redirects. Use injected MockTransport in tests.
4. Normalize 401, 429, malformed and missing-usage responses separately. Discard
   unsafe error context. Route only sanitized events through the redacting logger
   in `infrastructure/redaction.py`. Failures never trigger key substitution.
5. Price, record once through `infrastructure/ledger.py`, and return a masked
   snapshot. The UI stays responsive and renders unknown values explicitly.

## Local verification on Windows

Use Python 3.13 in a virtual environment. Install the Windows lock with
`python -m pip install --require-hashes -r requirements.txt`. The PySide6
Essentials wheel supplies Qt Widgets. Install Gitleaks 8.30.1 in
`.tools/`, then run `pre-commit install` and `python scripts/check.py`.
The hook scans the staged diff with full redaction. Never commit local
credentials, databases, diagnostic logs or screenshots.

Use the Python 3.13 Windows lock for reproducible installs. To regenerate it
after intentional changes to pins, run
`uv pip compile pyproject.toml --group dev --python 3.13 --generate-hashes -o requirements.txt`.
Ruff TID251 recognizes qualified builtins. The gate also inspects Python syntax
for bare float conversions and float literals in money modules, and bare dynamic
execution calls throughout the tree. Owner exceptions remove one API at a time.

Before the application exists the gate exercises the real import contracts
against a disposable package graph. Once `src/` exists the gate uses it directly.
Guard tests use only temporary files and synthetic inputs. The slice adds
autouse socket and keyring isolation before any provider or GUI tests.
