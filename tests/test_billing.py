from datetime import UTC, datetime, timedelta

import pytest

from keydash.application.billing import API, CSV
from keydash.domain import BillingScope, Failure, InputError
from keydash.infrastructure import key_store
from keydash.infrastructure.http import LiveHTTP, Reply, mock_transport
from keydash.main import services


def test_csv_reimport_replaces_only_the_selected_account(tmp_path):
    path = tmp_path / "local.db"
    _, usage = services(path)
    billing = usage.billing
    assert billing is not None
    first = BillingScope("Gemini", "Studio", CSV)
    second = BillingScope("Gemini", "Personal", CSV)
    data = "date,usd\n2026-01-16,0.0000015\n2026-01-17,-0.002500"
    billing.import_csv(first, data)
    billing.import_csv(first, data)
    billing.import_csv(second, "date,usd\n2026-01-16,0")
    _, reopened = services(path)
    assert reopened.billing is not None
    assert [row.micros for row in reopened.billing.charges(first)] == [2, -2500]
    assert [row.micros for row in reopened.billing.charges(second)] == [0]
    assert reopened.billing.accounts("Gemini", CSV) == ["Personal", "Studio"]
    assert not reopened.billing.accounts("Gemini", API)


@pytest.mark.parametrize("bad", ["NaN", "1e4", "", "9.3,42", "€1.75"])
def test_invalid_csv_has_no_partial_writes(tmp_path, bad):
    _, usage = services(tmp_path / "local.db")
    assert usage.billing is not None
    scope = BillingScope("OpenAI", "Lab", CSV)
    with pytest.raises(InputError):
        usage.billing.import_csv(scope, f"date,usd\n2026-01-01,3\n2026-01-02,{bad}")
    assert not usage.billing.charges(scope)


def test_billing_rejects_credentials_in_labels(tmp_path, sample):
    _, usage = services(tmp_path / "local.db")
    assert usage.billing is not None
    with pytest.raises(InputError):
        usage.billing.import_csv(
            BillingScope("Gemini", sample, CSV),
            "date,usd\n2026-01-01,3",
        )
    assert not usage.billing.accounts("Gemini", CSV)


def billing_client(tmp_path, monkeypatch, provider, responses):
    seen = []

    def reply(_url, _authenticated):
        return responses.pop(0)

    transport = mock_transport(reply)
    original = transport.handle_request

    def handle(request):
        seen.append(request)
        return original(request)

    monkeypatch.setattr(transport, "handle_request", handle)
    monkeypatch.setattr(key_store, "identify", lambda _value: provider)
    keys, usage = services(tmp_path / "costs.db", LiveHTTP(transport))
    credential = keys.capture(lambda: "test-key-not-real-0001", lambda: None, provider)
    return usage.billing, credential, seen


def test_openai_costs_are_atomic_and_paged(tmp_path, monkeypatch, vault):
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    stamp = int(datetime.combine(yesterday, datetime.min.time(), UTC).timestamp())
    first = Reply(
        200,
        b'{"data":[{"start_time":%d,"results":['
        b'{"amount":{"value":0.0000015,"currency":"usd"}},'
        b'{"amount":{"value":0.0000015,"currency":"usd"}}]}],'
        b'"has_more":true,"next_page":"cursor"}' % stamp,
    )
    replies = [
        first,
        Reply(403, b""),
        first,
        Reply(200, b'{"data":[],"has_more":false}'),
    ]
    billing, credential, calls = billing_client(
        tmp_path,
        monkeypatch,
        "OpenAI",
        replies,
    )
    scope = BillingScope("OpenAI", "Main", API)
    assert billing.sync(scope, credential) == Failure.DENIED
    assert not billing.charges(scope)
    assert billing.sync(scope, credential) == 1
    (row,) = billing.charges(scope)
    expected = 3
    assert row.day == yesterday and row.micros == expected
    assert not vault.values
    assert all(call.method == "GET" for call in calls)
    assert calls[0].url.host == "api.openai.com"
    assert calls[0].url.path == "/v1/organization/costs"
    assert calls[1].url.params["page"] == "cursor"


def test_anthropic_cost_cents_and_rejected_currency(tmp_path, monkeypatch):
    day = datetime.now(UTC).date() - timedelta(days=1)
    data = (
        '{"data":[{"starting_at":"'
        + day.isoformat()
        + 'T00:00:00Z","cost":{"amount":"123.4567","currency":"USD"}}],'
        '"has_more":false}'
    ).encode()
    replies = [Reply(200, data), Reply(200, data.replace(b"USD", b"EUR"))]
    billing, credential, calls = billing_client(
        tmp_path,
        monkeypatch,
        "Anthropic",
        replies,
    )
    scope = BillingScope("Anthropic", "Main", API)
    assert billing.sync(scope, credential) == 1
    assert billing.sync(scope, credential) == Failure.MALFORMED
    (row,) = billing.charges(scope)
    expected = 1_234_567
    assert row.day == day and row.micros == expected
    assert calls[0].url.path == "/v1/organizations/analytics/cost"
    assert calls[0].url.host == "api.anthropic.com"
    assert "anthropic-beta" in calls[0].headers


def test_missing_day_in_new_report_is_unknown(tmp_path, monkeypatch):
    today = datetime.now(UTC).date()
    first = int(
        datetime.combine(
            today - timedelta(days=2), datetime.min.time(), UTC,
        ).timestamp(),
    )
    second = first + 86400
    bucket = b'{"start_time":%d,"results":[{"amount":{"value":3,"currency":"usd"}}]}'
    replies = [
        Reply(
            200,
            b'{"data":['
            + bucket % first
            + b","
            + bucket % second
            + b'],"has_more":false}',
        ),
        Reply(200, b'{"data":[' + bucket % second + b'],"has_more":false}'),
    ]
    billing, credential, _ = billing_client(tmp_path, monkeypatch, "OpenAI", replies)
    scope = BillingScope("OpenAI", "Main", API)
    expected_days = 2
    assert billing.sync(scope, credential) == expected_days
    assert billing.sync(scope, credential) == 1
    assert [row.day for row in billing.charges(scope)] == [today - timedelta(days=1)]
