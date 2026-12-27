"""Isolate every test, including GUI workers, from the OS vault and network."""

import socket
from datetime import UTC, datetime
from decimal import Decimal
from itertools import count
from types import SimpleNamespace

import pytest

from keydash.adapters.fake import FakeAdapter, canned
from keydash.application.accounting import PricingService
from keydash.application.services import MODEL, KeyService, UsageService
from keydash.domain import Price, RequestId
from keydash.infrastructure import key_store
from keydash.infrastructure.http import DEMO_URL, OfflineHTTP, mock_transport
from keydash.infrastructure.ledger import Ledger


class MemoryVault:
    def __init__(self):
        self.values = {}
        self.fail = None

    def set_password(self, service, identity, value):
        if self.fail == "save":
            raise OSError(value)
        self.values[service, identity] = value

    def get_password(self, service, identity):
        value = self.values.get((service, identity))
        if self.fail == "load":
            raise OSError(value)
        return value

    def delete_password(self, service, identity):
        if self.fail == "delete":
            raise OSError
        del self.values[service, identity]


@pytest.fixture(autouse=True)
def vault(monkeypatch):
    memory = MemoryVault()
    monkeypatch.setattr(key_store.Windows, "WinVaultKeyring", lambda: memory)
    for method in ("get_password", "set_password", "delete_password", "get_keyring"):
        monkeypatch.setattr(f"keyring.{method}", _blocked)
    return memory


def _blocked(*_args, **_kwargs):
    pytest.fail("Live network or credential access blocked.")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    for name in ("connect", "connect_ex", "sendto", "send", "sendall"):
        monkeypatch.setattr(socket.socket, name, _blocked)
    for name in (
        "create_connection",
        "getaddrinfo",
        "gethostbyname",
        "gethostbyname_ex",
    ):
        monkeypatch.setattr(socket, name, _blocked)


@pytest.fixture(scope="session")
def qapp_args():
    return ["keydash-test", "-platform", "offscreen"]


@pytest.fixture
def sample():
    return "test-key-not-real-0001"


@pytest.fixture
def secret(sample):
    return key_store.capture(lambda: sample, lambda: None)


@pytest.fixture
def rig(tmp_path):
    ledger = Ledger(tmp_path / "history.db")
    store = key_store.KeyStore()
    keys = KeyService(store, ledger, key_store.capture)
    rates = PricingService({MODEL: Price(Decimal("1.25"), Decimal("5"))})
    clock = datetime(2026, 3, 8, 9, tzinfo=UTC)
    calls = []

    def handle(url, authenticated):
        if url != DEMO_URL or not authenticated:
            pytest.fail("Unexpected request")
        calls.append(url)
        return state.respond(url, authenticated)

    http = OfflineHTTP(mock_transport(handle))
    adapter = FakeAdapter(http)
    sequence = count(1)
    usage = UsageService(
        keys,
        ledger,
        adapter,
        rates,
        lambda: clock,
        lambda: RequestId(f"fixture-request-{next(sequence)}"),
    )
    state = SimpleNamespace(
        ledger=ledger,
        keys=keys,
        usage=usage,
        respond=canned,
        adapter=adapter,
        calls=calls,
        clock=clock,
        store=store,
    )
    return state
