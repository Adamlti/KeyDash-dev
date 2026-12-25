# Keydash setup report

**24 December 2026 · Windows desktop · Code and tests through `c3f34a4`**

The offline demo passed local verification. All 111 tests passed, and the new
independent tests caught all nine deliberately introduced faults. The full
review found no blockers or major issues. One minor gap remains in test
isolation. The last verified GitHub Actions run covers `ffeda34`, three commits
before this snapshot.

**Recommendation for Adam.** Keep the project at the setup checkpoint. Before
relying on the latest code in a release, verify that revision on the Windows
runner. Move test isolation earlier in startup before adding live providers.
Milestone 1 has not started.

## What works today

A user can name a synthetic key, save it using Windows Credential Manager,
run a prompt through the offline adapter, and see local SQLite usage and spend.
The Phase 2 screenshot shows one request for the masked key **•••0001**.
At the demo rates, 128 input tokens × 1.25 plus 32 output tokens × 5 equals
**320 micro-dollars ($0.000320)**. These figures are synthetic.

The accounting services support daily totals, project quotas and estimated
balances. The desktop slice displays a single selected key's totals. Live
providers, real billing and a complete analytics interface remain outside setup.

## Evidence by revision

| Revision | Evidence | Result |
| --- | --- | --- |
| `c3f34a4` | Local verifier ran the full gate on the final test changes | PASS. Ruff clean, mypy clean across 27 files, six of six import contracts kept, 111 tests passed in 1.91 seconds, 44 paths audited with zero violations. |
| `c3f34a4` | Full static review of 40 tracked files and guard history | No blockers or major findings. One minor observation below. No weakened tests, lint rules, import contracts, exclusions or Gitleaks settings. |
| `c3f34a4` | Local Gitleaks scan of all 11 commits through the snapshot | No leaks detected. |
| `5b29625` | Local Windows executable, archive inventory and frozen smoke check | PASS. The next two commits changed only the independent tests. Source, build spec and dependency lock match this snapshot. |
| `ffeda34` | [Windows Actions run 51633373231](https://github.com/Adamlti/KeyDash-dev/actions/runs/51633373231) | All 12 recorded steps succeeded, including full-history Gitleaks, the gate, dependency audit, executable build and archive inspection. No hosted result is claimed for newer commits. |

## Review findings

| Finding | Outcome | Evidence |
| --- | --- | --- |
| Failed key switch left stale totals visible | Closed. Clear the card and block submission until the selected key loads. | `tests/test_gui.py:109–137` |
| A credential could be saved as provider metadata | Closed. Reject unsupported labels before writing to the vault or database. | `tests/test_slice.py:103–110` |
| A saved request could appear to have failed | Closed. A read-only refresh recovers totals. Repeated refresh attempts still produce one request and one row. | `tests/test_gui.py:139–175` |
| The shipped rates and selected credential lacked direct tests | Closed. Tests check both price components and two selected credentials at the mock transport. | `tests/test_slice.py:113–147` |
| No dedicated HTTPX exception case | Closed. The mock raises a genuine HTTP status exception. Both this and an operating-system transport error yield an unavailable result. | `tests/test_independent_contract.py:324–358` and `tests/test_slice.py:150–159` |

**Open · Minor.** In `tests/conftest.py:11–17,40–63`, application imports
precede the automatic socket and vault fixtures. A future import-time call
could bypass isolation. The reviewer found no current import-time access.
Install the guards before collection and add a regression probe for that case.

## How the tests were challenged

The test writer used a fresh context with the contract and a temporary public
interface brief. The writer did not read the application source or existing
tests. The suite grew from 84 to 111 cases. Each of the following changes was
made in its own temporary copy. In each copy, exactly one independent case
failed as expected. The application in the working tree was unchanged.

| Area | Deliberate mistakes caught | Detected |
| --- | --- | --- |
| Accounting | Charge an unknown rate as zero, round ties up, bucket dates in UTC instead of Pacific time | 3 of 3 |
| Quotas and persistence | Count another provider's requests, overwrite the first cost when a request is repeated | 2 of 2 |
| HTTP | Treat 403 as an invalid key, accept a Boolean token count, let HTTPX exceptions escape | 3 of 3 |
| Credential cleanup | Leave a fake vault entry after registration fails | 1 of 1 |

## Guard and packaging proof

- Disposable probes triggered the Gitleaks hook, Ruff's forbidden-import rule,
  the import contract for keyring, the money-type audit and strict mypy. The
  probes were removed. The only raw-secret unwrap call is inside HTTP auth
  injection at `src/keydash/infrastructure/http.py:35`.
- The frozen Windows probe exited 0. It opened the packaged Qt window with a
  temporary ledger, wrote and read back a disposable fake credential, deleted
  it and confirmed its absence. This check ran separately from pytest.
- The archive check inspected 856 entries, 154 standard-library ZIP members
  and 1,159 modules. No prohibited private files were identified. It checks
  paths, allowed runtime files, selected signatures and the pinned public CA
  digest. It cannot rule out every possible secret embedded in compiled code.

**Executable** · `dist/Keydash.exe` · 46,139,641 bytes

**SHA-256** · `f59b329697dbc3ecf787a20ecd7558d3a2fbe359cf2023dc6e9e9bf587d99775`

## Git log through the reviewed snapshot

Newest first. The first three commits were local at the time of the report.

```text
c3f34a4 Exercise HTTPX status exceptions through the isolated mock transport
049a40b Add independent offline contract tests for accounting, quotas, storage and HTTP failures
5b29625 Prevent stale key totals and repeat submissions, validate providers and test shipped services
ffeda34 Harden artifact checks and preserve exact pricing and provider errors
69a9d65 Verify Windows builds, locked dependencies and history in read-only CI
31aa8a5 Package the Windows demo and verify a disposable frozen vault round trip
991de0a Connect the offscreen-tested desktop slice and isolate project request IDs
bfd808e Implement offline credential, prompt and ledger services with isolated risk tests
e69f182 Require independent read-only verification at every checkpoint
f52b5ee Use SPEC.md as the feature map for isolated test writing
7bc9267 Establish Keydash setup contract, locked toolchain and verification gate
```

The [setup contract](../SPEC.md), [architecture](architecture.md) and
[packaging instructions](packaging.md) define the scope and reproduction steps.
Screenshots, executable files and verification transcripts stay outside Git.
