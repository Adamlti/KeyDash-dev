import copy
import json
import socket
import traceback
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from keydash.adapters.fake import canned
from keydash.application.accounting import QuotaService
from keydash.application.services import MODEL
from keydash.domain import (
    Card,
    Failure,
    InputError,
    LedgerEntry,
    Prompt,
    RequestId,
    StoreError,
    Usage,
)
from keydash.infrastructure.http import (
    DEMO_URL,
    OfflineHTTP,
    Reply,
    mock_transport,
)
from keydash.infrastructure.key_store import capture
from keydash.infrastructure.ledger import Ledger
from keydash.main import services

REQUEST = Prompt(RequestId("one"), MODEL, "hello")
GOLDEN = Path(__file__).parent / "fixtures" / "responses.json"


@given(st.integers(0, 9999))
def test_mask_never_discloses_secret(suffix):
    fake = f"test-key-not-real-{suffix:04}"
    wrapped = capture(lambda: fake, lambda: None)
    assert str(wrapped) == repr(wrapped) == f"•••{suffix:04}"
    assert fake not in f"{wrapped!r}"
    assert not isinstance(wrapped, str)


def test_secret_rejects_serialization(secret):
    with pytest.raises(TypeError):
        json.dumps(secret)
    with pytest.raises(TypeError):
        copy.deepcopy(secret)
    with pytest.raises(TypeError):
        secret.__reduce_ex__(5)


def test_network_guard_rejects_sockets():
    with (
        socket.socket() as client,
        pytest.raises(pytest.fail.Exception, match="blocked"),
    ):
        client.connect(("127.0.0.1", 1))


def test_fake_keyring_is_isolated(rig, vault, secret, sample):
    assert not vault.values
    key = rig.keys.add("Local", "Fake", secret)
    assert list(vault.values.values()) == [sample]
    assert repr(rig.store.load(key.id)) == key.mask
    rig.store.remove(key.id)
    with pytest.raises(StoreError):
        rig.store.load(key.id)


def test_packaging_probe_cleans_only_its_own_entry(rig, vault, secret, monkeypatch):
    rig.keys.add("Existing", "Fake", secret)
    original = vault.values.copy()
    rig.store.verify_disposable()
    assert vault.values == original

    def mismatched_read(service, identity):
        return "incorrect" if (service, identity) in vault.values else None

    monkeypatch.setattr(vault, "get_password", mismatched_read)
    with pytest.raises(StoreError):
        rig.store.verify_disposable()
    assert vault.values == original


@pytest.mark.parametrize("operation", ["save", "load"])
def test_keyring_failure_stops_operation(rig, vault, secret, sample, operation):
    vault.fail = operation
    with pytest.raises(StoreError) as raised:
        key = rig.keys.add("Local", "Fake", secret)
        rig.usage.test_prompt(key.id, "private message")
    assert len(rig.keys.keys()) == int(operation == "load")
    assert not rig.calls
    assert not rig.ledger.entries()
    assert sample.encode() not in rig.ledger.path.read_bytes()
    assert sample not in "".join(traceback.format_exception(raised.value))
    assert raised.value.__context__ is None


def test_provider_rejected_before_any_storage(rig, secret, sample, vault):
    vault.fail = "save"
    for provider in (sample, "Unknown", "Fake "):
        with pytest.raises(InputError, match="provider") as error:
            rig.keys.add("Demo", provider, secret)
        assert sample not in str(error.value)
    assert not vault.values and not rig.keys.keys()
    assert sample.encode() not in rig.ledger.path.read_bytes()


def test_shipped_services_use_selected_credential(tmp_path, monkeypatch, sample):
    transport = type(mock_transport(canned))
    original = transport.handle_request
    other = "test-key-not-real-0002"
    expected = iter((other, sample))
    matches: list[bool] = []

    def inspect_header(instance, request):
        matches.append(request.headers.get_list("X-API-Key") == [next(expected)])
        return original(instance, request)

    monkeypatch.setattr(transport, "handle_request", inspect_header)
    keys, usage = services(tmp_path / "demo.db")
    first = keys.add("First", "Fake", keys.capture(lambda: sample, lambda: None))
    second = keys.add("Second", "Fake", keys.capture(lambda: other, lambda: None))
    expected_cost = 320
    for key in (second, first):
        card = usage.test_prompt(key.id, "hello")
        assert isinstance(card, Card) and card.key == key
        assert card.totals.requests == 1 and card.totals.cost == expected_cost
    assert matches == [True, True]


@pytest.mark.parametrize(
    ("inputs", "outputs", "cost"),
    [(4, 0, 5), (0, 1, 5)],
)
def test_shipped_token_rates(tmp_path, monkeypatch, secret, inputs, outputs, cost):
    body = json.dumps({"usage": {"inputs": inputs, "outputs": outputs}}).encode()
    monkeypatch.setattr("keydash.adapters.fake.canned", lambda *_: Reply(200, body))
    keys, usage = services(tmp_path / "demo.db")
    key = keys.add("Demo", "Fake", secret)
    result = usage.test_prompt(key.id, "hello")
    assert isinstance(result, Card) and result.totals.cost == cost


def test_transport_exception_is_scrubbed_and_not_recorded(rig, secret, sample, caplog):
    def unreachable(*_args):
        raise OSError(sample)

    rig.respond = unreachable
    key = rig.keys.add("Demo", "Fake", secret)
    result = rig.usage.test_prompt(key.id, "hello")
    assert result is Failure.UNAVAILABLE
    assert sample not in caplog.text + str(result)
    assert rig.calls == [DEMO_URL] and not rig.ledger.entries()


def test_fake_prompt_records_one_row(rig, secret, sample):
    key = rig.keys.add("Local", "Fake", secret)
    prompt = "private sample message"
    result = rig.usage.test_prompt(key.id, prompt)
    assert isinstance(result, Card)
    assert result.key.mask == "•••0001"
    expected_cost = 320
    assert result.totals.cost == expected_cost
    assert rig.calls == [DEMO_URL]
    reopened = Ledger(rig.ledger.path)
    assert reopened.keys() == [key]
    (row,) = reopened.entries()
    assert row.id and row.at == rig.clock
    assert row.id == RequestId("fixture-request-1")
    assert row.key.id == key.id and row.model == MODEL
    assert row.usage == Usage(128, 32) and row.cost == expected_cost
    reopened.record(row)
    assert reopened.entries() == [row]
    assert rig.usage.daily(key.id, rig.clock.tzinfo)[rig.clock.date()] == result.totals
    data = rig.ledger.path.read_bytes()
    assert sample.encode() not in data and prompt.encode() not in data


def test_ledger_deduplicates_requests_within_each_gemini_project(rig, secret):
    first = rig.keys.add("First", "Gemini", secret, "alpha")
    second = rig.keys.add("Second", "Gemini", secret, "alpha")
    other = rig.keys.add("Other", "Gemini", secret, "beta")
    shared = RequestId("shared")
    for key in (first, second, other, other):
        rig.ledger.record(
            LedgerEntry(shared, key, MODEL, rig.clock, Usage(1, 1), 1),
        )
    reopened = Ledger(rig.ledger.path)
    assert [(row.key, row.id) for row in reopened.entries()] == [
        (first, shared),
        (other, shared),
    ]
    quota = QuotaService(reopened)
    assert quota.count("alpha", rig.clock.date()) == 1
    assert quota.count("beta", rig.clock.date()) == 1


@pytest.mark.parametrize(
    ("case", "status", "body", "failure"),
    json.loads(GOLDEN.read_text(encoding="utf-8")),
)
def test_adapter_golden_responses(rig, secret, case, status, body, failure):
    rig.respond = lambda *_: Reply(status, body.encode())
    result = rig.adapter.test_prompt(REQUEST, secret)
    assert result.failure == (Failure[failure] if failure else None)
    assert result.usage == (Usage(37, 4) if case == "success" else None)


def test_missing_usage_is_unknown(rig, secret):
    rig.respond = lambda *_: Reply(200, b"{}")
    key = rig.keys.add("Local", "Fake", secret)
    result = rig.usage.test_prompt(key.id, "hello")
    assert result.totals.usage is None and result.totals.cost is None
    assert rig.ledger.entries()[0].cost is None


def test_explicit_error_in_success_response_is_not_recorded(rig, secret):
    rig.respond = lambda *_: Reply(200, b'{"error":"failed","usage":null}')
    key = rig.keys.add("Local", "Fake", secret)
    assert rig.usage.test_prompt(key.id, "hello") is Failure.UNAVAILABLE
    assert not rig.ledger.entries()


def test_rate_limit_never_rotates_key(rig, secret):
    rig.respond = lambda *_: Reply(429, b"{}")
    key = rig.keys.add("First", "Fake", secret)
    rig.keys.add("Second", "Fake", secret)
    assert rig.usage.test_prompt(key.id, "hello") is Failure.LIMITED
    assert rig.calls == [DEMO_URL]
    assert not rig.ledger.entries()


def test_invalid_key_error_is_scrubbed(rig, secret, sample, caplog):
    rig.respond = lambda *_: Reply(401, sample.encode())
    key = rig.keys.add("Local", "Fake", secret)
    result = rig.usage.test_prompt(key.id, "hello")
    assert result is Failure.INVALID
    assert "INVALID" in caplog.text
    assert sample not in caplog.text + str(result)
    assert not rig.ledger.entries()


@pytest.mark.parametrize(
    ("url", "approved"),
    [
        (DEMO_URL, True),
        ("https://approved.invalid/v1", True),
        ("https://approved.invalid:8080/v1", False),
        ("https://approved.invalid.attacker.invalid", False),
        ("https://name@approved.invalid", False),
        ("http://approved.invalid/v1", False),
        ("http://localhost:8765/test", True),
        ("http://localhost.attacker.invalid", False),
        ("https://other.invalid", False),
    ],
)
def test_only_approved_destinations_receive_auth(secret, url, approved):
    calls = []

    def observe(destination, authenticated):
        calls.append((destination, authenticated))
        return Reply(200, b"{}")

    allowed = frozenset(
        {
            "https://approved.invalid",
            "http://approved.invalid",
            "http://localhost:8765",
        },
    )
    result = OfflineHTTP(mock_transport(observe), allowed).send(url, REQUEST, secret)
    assert calls == ([(url, True)] if approved else [])
    assert (result is Failure.BLOCKED) == (not approved)


def test_cross_origin_redirect_has_no_auth(secret):
    calls = []

    def redirect(destination, authenticated):
        calls.append((destination, authenticated))
        return Reply(307, b"", "https://other.invalid")

    http = OfflineHTTP(mock_transport(redirect))
    assert http.send(DEMO_URL, REQUEST, secret) is Failure.BLOCKED
    assert calls == [(DEMO_URL, True)]
