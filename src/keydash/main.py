"""Offline desktop entry point."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from keydash.application.tracking import Tracker
from keydash.infrastructure.key_store import KeyStore
from keydash.infrastructure.ledger import Ledger
from keydash.presentation.window import launch, verify_window

# Preserve the old simulation API for source consumers only.
if __name__ != "__main__" and not getattr(sys, "frozen", False):
    from keydash.application.simulation import services

    __all__ = ["services", "tracker"]


def tracker(path: Path) -> Tracker:
    return Tracker(Ledger(path))


def _verify_frozen() -> int:
    if not getattr(sys, "frozen", False):
        return 10
    try:
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            report = directory / "daily.csv"
            report.write_text(
                "date,requests,input_tokens,output_tokens,usd\n2026-03-01,1,0,0,0",
                encoding="utf-8",
            )
            db = directory / "probe.db"
            tracker(db).import_file(report, "OpenAI", "Sample")
            # The hidden dashboard must read the changed report on startup.
            report.write_text(
                "date,requests,input_tokens,output_tokens,usd\n2026-03-01,1,2,3,1.25",
                encoding="utf-8",
            )
            if not verify_window(tracker(db)):
                return 11
    except Exception:
        return 12
    try:
        KeyStore().verify_disposable()
    except Exception:
        return 13
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify-frozen"]:
        raise SystemExit(_verify_frozen())
    raise SystemExit(launch(tracker))
