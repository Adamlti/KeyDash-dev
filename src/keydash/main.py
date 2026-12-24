"""Composition root for the local-only demo."""

from decimal import Decimal
from pathlib import Path

from keydash.adapters.fake import FakeAdapter
from keydash.application.accounting import PricingService
from keydash.application.services import MODEL, KeyService, UsageService
from keydash.domain import Price
from keydash.infrastructure.key_store import KeyStore, capture
from keydash.infrastructure.ledger import Ledger
from keydash.presentation.window import launch


def services(path: Path) -> tuple[KeyService, UsageService]:
    history = Ledger(path)
    keys = KeyService(KeyStore(), history, capture)
    rates = {MODEL: Price(Decimal("1.25"), Decimal("5"))}
    return keys, UsageService(keys, history, FakeAdapter(), PricingService(rates))


if __name__ == "__main__":
    raise SystemExit(launch(services))
