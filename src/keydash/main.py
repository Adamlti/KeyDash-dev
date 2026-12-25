"""Composition root for the local-only demo."""

import sys
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from keydash.adapters.costs import CostReports
from keydash.adapters.fake import FakeAdapter
from keydash.adapters.live import LiveAdapter
from keydash.application.accounting import PricingService
from keydash.application.billing import BillingService
from keydash.application.services import MODEL, KeyService, UsageService
from keydash.domain import LIVE_MODELS, Price
from keydash.infrastructure.http import LiveHTTP
from keydash.infrastructure.key_store import KeyStore, capture
from keydash.infrastructure.ledger import Ledger
from keydash.presentation.window import launch, verify_window


def services(
    path: Path, http: LiveHTTP | None = None,
) -> tuple[KeyService, UsageService]:
    history = Ledger(path)
    keys = KeyService(KeyStore(), history, capture)
    rates = {MODEL: Price(Decimal("1.25"), Decimal("5"))}
    usage = UsageService(keys, history, FakeAdapter(), PricingService(rates))
    client = http or LiveHTTP()
    for provider in LIVE_MODELS:
        usage.connect(provider, LiveAdapter(provider, client))
    usage.billing = BillingService(history, CostReports(client))
    return keys, usage


def _verify_frozen() -> int:
    if not getattr(sys, "frozen", False):
        return 10
    try:
        with TemporaryDirectory() as temporary:
            if not verify_window(*services(Path(temporary) / "probe.db")):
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
    raise SystemExit(launch(services))
