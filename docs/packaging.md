# Windows packaging and verification

Use a Windows x64 checkout with Python 3.13 and Git. From the repository root
in PowerShell, install the locked dependencies and use the project interpreter.

```powershell
python -m venv .venv
$env:Path = "$PWD\.venv\Scripts;$env:Path"
python -m pip install --require-hashes -r requirements.txt
python scripts/check.py
python -m pip_audit --strict --disable-pip --require-hashes -r requirements.txt
python -m PyInstaller --noconfirm --clean Keydash.spec
python scripts/verify_archive.py
```

The GitHub Actions job downloads Gitleaks 8.30.1 from the pinned release,
checks its SHA-256 and scans all history. For the same check locally, install
that verified executable in `.tools` as described in the workflow, then run
`pre-commit install` and `.tools\gitleaks.exe git --log-opts=--all --redact --no-banner`.
Use the gate once per change. At a checkpoint the verifier runs it.

## Local packaging proof

Run `dist\Keydash.exe` normally to open the offline tracker. For a separate
manual check of the installed Windows credential backend, run the following
from the repository root. Keep this out of automated tests and CI.

```powershell
$probe = Start-Process -FilePath .\dist\Keydash.exe -ArgumentList '--verify-frozen' -WindowStyle Hidden -PassThru -Wait
$probe.ExitCode
```

The probe imports synthetic daily data into a temporary database, reopens it,
checks the hidden dashboard totals and uses a random disposable credential under a
unique Keydash demo target. It compares the stored value, deletes that target
and confirms absence. No credential is printed. A nonzero result is a failure.

| Exit | Meaning |
| --- | --- |
| 0 | Window, database and credential round trip succeeded |
| 10 | Execution outside the frozen app |
| 11 | Window failed the visibility check |
| 12 | Startup or local storage failure |
| 13 | Credential verification or cleanup failure |

The archive check writes `build/evidence/archive.txt`. It separates Python
module names from file paths and inspects the standard library ZIP in memory.
The public CA bundle must have the exact digest of the pinned certifi release.
A name ending in `.log` in the module list denotes Python code. An actual log
file in the executable or the library ZIP fails verification.
The archive must contain the tracker and chart modules. The build fails if
provider adapters, HTTPX, the HTTP transport or simulator screens are included.
