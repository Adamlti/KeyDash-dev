"""Inspect the optional reporting edition independently of the offline binary."""

from hashlib import sha256
from pathlib import Path

from scripts.verify_archive import inspect_archive

EXE = Path("dist/KeydashReports.exe")


def validate_reports(modules: list[str]) -> None:
    blocked = (
        "keydash.adapters",
        "keydash.application.services",
        "keydash.application.simulation",
        "keydash.presentation.billing",
        "keydash.presentation.dialog",
        "keydash.presentation.simulator",
    )
    for module in modules:
        if any(module == name or module.startswith(name + ".") for name in blocked):
            message = f"Unexpected simulator or model adapter: {module}"
            raise SystemExit(message)
    required = {
        "httpx",
        "httpcore",
        "keydash.application.connections",
        "keydash.presentation.reports",
        "keydash.infrastructure.http",
    }
    if missing := required.difference(modules):
        message = f"Missing reporting modules: {sorted(missing)}"
        raise SystemExit(message)


if __name__ == "__main__":
    validate_reports(inspect_archive(EXE, Path("build/evidence/reports-archive.txt")))
    print(
        "Read-only reporting components present. Model adapters and simulator absent.",
    )
    print(f"SHA256 {sha256(EXE.read_bytes()).hexdigest()}")
