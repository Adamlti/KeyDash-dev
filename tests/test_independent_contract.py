from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from keydash.adapters.fake import FakeAdapter
from keydash.application.accounting import (
    PACIFIC,
    PricingService,
    QuotaService,
    by_day,
    totals,
)
from keydash.application.services import KeyService
from keydash.domain import (
    Anchor,
    Failure,
    KeyId,
    KeyRef,
    LedgerEntry,
    Price,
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
from keydash.infrastructure.key_store import KeyStore, capture
from keydash.infrastructure.ledger import Ledger

AT = datetime(2026, 3, 8, 10, tzinfo=UTC)
DEFAULT_USAGE = Usage(2, 3)
PROMPT_TEXT = "private prompt"


def key(label="one", project="project-a", provider="Gemini"):
    return KeyRef(KeyId(label), label, provider, project, "•••0001")


def entry(label, owner, cost, usage=DEFAULT_USAGE, at=AT, model="priced"):
    return LedgerEntry(RequestId(label), owner, model, at, usage, cost)


def prompt():
    return Prompt(RequestId("wire-request"), "synthetic-model", PROMPT_TEXT)


def transport_for(reply):
    calls = []

    def respond(url, authenticated):
        assert url == DEMO_URL
        assert authenticated is True
        calls.append((url, authenticated))
        return reply

    return OfflineHTTP(mock_transport(respond)), calls


def test_independent_prices_round_combined_cost_once_with_half_even():
    rates = {"priced": Price(Decimal("0.5"), Decimal("0.5"))}
    pricing = PricingService(rates)
    zero = 0
    one = 1
    two = 2

    assert pricing.cost("priced", Usage(1, 0)) == zero
    assert pricing.cost("priced", Usage(1, 1)) == one
    assert pricing.cost("priced", Usage(3, 0)) == two


def test_independent_unknown_price_survives_zero_usage_and_free_neighbor():
    pricing = PricingService({"free": Price(Decimal(0), Decimal(0))})
    zero = 0
    free_cost = pricing.cost("free", Usage(21, 8))
    unknown_cost = pricing.cost("unlisted", Usage(0, 0))
    rows = [
        entry("free", key(), free_cost, Usage(21, 8), model="free"),
        entry("unknown", key(), unknown_cost, Usage(0, 0), model="unlisted"),
    ]

    assert free_cost == zero
    assert unknown_cost is None
    assert totals(rows).usage == Usage(21, 8)
    assert totals(rows).cost is None
    assert PricingService.estimate(Anchor(AT, 100), rows).amount is None


def test_independent_missing_usage_poisons_usage_and_spend_totals():
    rows = [entry("known", key(), 19), entry("missing", key(), None, None)]
    expected_requests = 2
    aggregate = totals(rows)

    assert aggregate.requests == expected_requests
    assert aggregate.usage is None
    assert aggregate.cost is None


def test_independent_pacific_buckets_partition_dst_day_exactly():
    before_midnight = datetime(2026, 3, 8, 7, 59, 59, tzinfo=UTC)
    midnight = datetime(2026, 3, 8, 8, tzinfo=UTC)
    before_next_midnight = datetime(2026, 3, 9, 6, 59, 59, tzinfo=UTC)
    next_midnight = datetime(2026, 3, 9, 7, tzinfo=UTC)
    rows = [
        entry("before", key(), 7, Usage(1, 2), before_midnight),
        entry("start", key(), 11, Usage(3, 5), midnight),
        entry("transition", key(), 13, Usage(7, 11), AT),
        entry("end", key(), 17, Usage(13, 17), before_next_midnight),
        entry("next", key(), 19, Usage(19, 23), next_midnight),
    ]
    buckets = by_day(rows, PACIFIC)
    expected_costs = {
        date(2026, 3, 7): 7,
        date(2026, 3, 8): 41,
        date(2026, 3, 9): 19,
    }
    expected_requests = 5
    expected_total = 67

    assert {day: value.cost for day, value in buckets.items()} == expected_costs
    assert buckets[date(2026, 3, 8)].usage == Usage(23, 33)
    assert totals(rows).usage == Usage(43, 58)
    assert totals(rows).requests == expected_requests
    assert totals(rows).cost == expected_total
    known_costs = []
    for value in buckets.values():
        assert value.cost is not None
        known_costs.append(value.cost)
    assert sum(known_costs) == expected_total


def test_independent_anchor_includes_exact_instant_and_allows_debt():
    rows = [
        entry("prior-unknown", key(), None, at=AT - timedelta(microseconds=1)),
        entry("exact", key(), 17),
        entry("after", key(), 29, at=AT + timedelta(seconds=1)),
    ]
    estimate = PricingService.estimate(Anchor(AT, 40), rows)
    expected_amount = -6

    assert estimate.amount == expected_amount
    assert "estimated" in estimate.label.lower()
    assert "2026-03-08" in estimate.label


def test_independent_project_quota_deduplicates_across_keys_only():
    same_project = key("two")
    other_project = key("three", "project-b")
    rows = [
        entry("shared", key(), 1),
        entry("shared", same_project, 2),
        entry("unique", same_project, 3),
        entry("shared", other_project, 4),
        entry("not-gemini", key("fake", provider="Fake"), 5),
        entry("tomorrow", key(), 6, at=AT + timedelta(days=1)),
    ]
    history = SimpleNamespace(entries=lambda: list(rows))
    quotas = QuotaService(history)
    expected_a = 2
    expected_b = 1
    expected_absent = 0
    day = date(2026, 3, 8)

    assert quotas.count("project-a", day) == expected_a
    assert quotas.count("project-b", day) == expected_b
    assert quotas.count("unseen", day) == expected_absent


def test_independent_ledger_dedup_scope_survives_reopening(tmp_path):
    path = tmp_path / "history.sqlite3"
    ledger = Ledger(path)
    owners = [key(), key("two"), key("three", "project-b")]
    for owner in owners:
        ledger.register(owner)
    ledger.record(entry("same", owners[0], 7))
    ledger.record(entry("same", owners[1], 999))
    ledger.record(entry("same", owners[2], 11))
    reopened = Ledger(path)
    reopened_keys = reopened.keys()
    expected_rows = 2
    expected_cost = 18

    assert len(reopened.entries()) == expected_rows
    assert totals(reopened.entries()).cost == expected_cost
    assert {item.id for item in reopened_keys} == {item.id for item in owners}


@pytest.mark.parametrize(
    ("status", "expected_failure"),
    [
        (401, Failure.INVALID),
        (403, Failure.UNAVAILABLE),
        (429, Failure.LIMITED),
        (503, Failure.UNAVAILABLE),
    ],
)
def test_independent_adapter_classifies_refusals_without_body_leakage(
    caplog, status, expected_failure,
):
    caplog.set_level(0)
    credential = "test-key-not-real-5739"
    selected_secret = capture(lambda: credential, lambda: None)
    canary = f"{credential} {PROMPT_TEXT}"
    http, calls = transport_for(Reply(status, canary.encode()))
    result = FakeAdapter(http).test_prompt(prompt(), selected_secret)

    assert result.failure == expected_failure
    assert result.usage is None
    assert calls == [(DEMO_URL, True)]
    assert canary not in str(result)
    assert canary not in repr(result)
    diagnostics = (
        str(result),
        repr(result),
        str(result.failure),
        repr(result.failure),
        caplog.text,
    )
    for diagnostic in diagnostics:
        assert credential not in diagnostic
        assert PROMPT_TEXT not in diagnostic


@pytest.mark.parametrize(
    "body",
    [
        b"not-json",
        b'{"usage":[]}',
        b'{"usage":{"inputs":-1,"outputs":4}}',
        b'{"usage":{"inputs":true,"outputs":4}}',
        b'{"usage":{"inputs":3.5,"outputs":4}}',
        b'{"usage":{"inputs":"37","outputs":4}}',
        b'{"usage":{"inputs":37}}',
    ],
)
def test_independent_adapter_rejects_malformed_usage_without_retry(secret, body):
    http, calls = transport_for(Reply(200, body))
    result = FakeAdapter(http).test_prompt(prompt(), secret)

    assert result.failure == Failure.MALFORMED
    assert result.usage is None
    assert calls == [(DEMO_URL, True)]


def test_independent_missing_usage_success_remains_unknown(secret):
    http, calls = transport_for(Reply(200, b"{}"))
    result = FakeAdapter(http).test_prompt(prompt(), secret)

    assert result.failure is None
    assert result.usage is None
    assert calls == [(DEMO_URL, True)]


def test_independent_valid_wire_counts_are_preserved(secret):
    body = b'{"usage":{"inputs":37,"outputs":4}}'
    http, calls = transport_for(Reply(200, body))
    result = FakeAdapter(http).test_prompt(prompt(), secret)

    assert result.failure is None
    assert result.usage == Usage(37, 4)
    assert calls == [(DEMO_URL, True)]


@pytest.mark.parametrize(
    "url",
    [
        "https://[broken",
        "https://unapproved.example/path",
        "http://approved.example/path",
    ],
)
def test_independent_rejected_destination_never_dispatches(secret, url):
    def unexpected(_address, _authenticated):
        pytest.fail("Rejected destination reached the transport")

    http = OfflineHTTP(
        mock_transport(unexpected),
        confirmed=frozenset({"http://approved.example"}),
    )

    assert http.send(url, prompt(), secret) == Failure.BLOCKED


def test_independent_redirect_to_other_origin_stops_after_first_request(secret):
    http, calls = transport_for(
        Reply(302, b"", location="https://unapproved.example/collect"),
    )

    assert http.send(DEMO_URL, prompt(), secret) == Failure.BLOCKED
    assert calls == [(DEMO_URL, True)]


def test_independent_keyring_save_failure_leaves_no_metadata(tmp_path, vault, secret):
    ledger = Ledger(tmp_path / "history.sqlite3")
    keys = KeyService(KeyStore(), ledger, capture)
    vault.fail = "save"

    with pytest.raises(StoreError):
        keys.add("fixture", "Fake", secret)

    assert ledger.keys() == []
    assert not vault.values


def test_independent_metadata_failure_compensates_credential_write(vault, secret):
    def refuse_registration(_owner):
        raise StoreError()

    history = SimpleNamespace(register=refuse_registration)
    keys = KeyService(KeyStore(), history, capture)

    with pytest.raises(StoreError):
        keys.add("fixture", "Fake", secret)

    assert not vault.values


def test_independent_httpx_exception_is_unavailable_after_one_dispatch(
    monkeypatch, caplog,
):
    caplog.set_level(0)
    credential = "test-key-not-real-8246"
    selected_secret = capture(lambda: credential, lambda: None)
    calls = []

    def respond(url, authenticated):
        assert url == DEMO_URL
        assert authenticated is True
        calls.append((url, authenticated))
        return Reply(503, credential.encode())

    transport = mock_transport(respond)
    handle_request = transport.handle_request

    def raise_status_error(request):
        response = handle_request(request)
        response.request = request
        response.raise_for_status()
        pytest.fail("Synthetic 503 did not raise an HTTPX exception")

    monkeypatch.setattr(transport, "handle_request", raise_status_error)
    result = FakeAdapter(OfflineHTTP(transport)).test_prompt(
        prompt(), selected_secret,
    )

    assert result.failure == Failure.UNAVAILABLE
    assert result.usage is None
    assert calls == [(DEMO_URL, True)]
    diagnostics = (str(result), repr(result), caplog.text)
    for diagnostic in diagnostics:
        assert credential not in diagnostic
        assert PROMPT_TEXT not in diagnostic
