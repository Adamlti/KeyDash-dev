from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from keydash.application.accounting import (
    PACIFIC,
    PricingService,
    QuotaService,
    by_day,
    totals,
)
from keydash.domain import (
    Anchor,
    KeyId,
    KeyRef,
    LedgerEntry,
    Price,
    RequestId,
    Usage,
)

START = datetime(2026, 3, 8, 8, tzinfo=UTC)
COSTS = st.lists(st.integers(0, 1_000_000), max_size=50)


def entry(i, cost, project="alpha", key="first", at=START):
    ref = KeyRef(KeyId(key), "Demo", "Gemini", project, "•••0001")
    return LedgerEntry(RequestId(str(i)), ref, "model", at, Usage(2, 1), cost)


@given(COSTS)
def test_daily_sums_equal_total(costs):
    rows = [
        entry(i, cost, at=START + timedelta(hours=i * 3))
        for i, cost in enumerate(costs)
    ]
    daily = by_day(rows, PACIFIC)
    spend = tokens = 0
    for bucket in daily.values():
        assert bucket.cost is not None and bucket.usage is not None
        spend += bucket.cost
        tokens += bucket.usage.inputs
    assert spend == sum(costs)
    assert sum(bucket.requests for bucket in daily.values()) == len(rows)
    assert tokens == len(rows) * 2
    assert totals(rows).cost == sum(costs)


@given(COSTS, st.integers(0, 1_000_000))
def test_anchor_is_monotone(costs, amount):
    anchor = Anchor(START, amount)
    rows = [entry(i, cost) for i, cost in enumerate(costs)]
    before = PricingService.estimate(anchor, rows)
    after = PricingService.estimate(anchor, [*rows, entry(-1, amount)])
    assert before.amount is not None and after.amount is not None
    assert before.amount == amount - sum(costs)
    assert after.amount <= before.amount


def test_estimate_uses_anchor_date_and_excludes_prior_spend():
    rows = [entry(0, None, at=START - timedelta(seconds=1)), entry(1, 21)]
    result = PricingService.estimate(Anchor(START, 20), rows)
    assert result.amount == -1
    assert result.label == "Estimated since 2026-03-08"


@given(st.lists(st.integers(0, 30), min_size=1, max_size=50))
def test_quota_counts_each_request_once_per_project(ids):
    rows = [entry(i, 0) for i in ids]
    rows.extend(entry(i, 0, key="second") for i in ids)
    rows.extend([entry(42, 0, key="second"), entry(45, 0, project="beta")])
    quota = QuotaService(SimpleNamespace(entries=lambda: rows))
    assert quota.count("alpha", START.date()) == len(set(ids)) + 1
    assert quota.count("beta", START.date()) == 1


@pytest.mark.parametrize(
    ("month", "day", "hour", "duration"), [(3, 8, 8, 23), (11, 1, 7, 25)],
)
def test_pacific_reset_across_dst(month, day, hour, duration):
    start = datetime(2026, month, day, hour, tzinfo=UTC)
    end = start + timedelta(hours=duration)
    tick = timedelta(microseconds=1)
    rows = [
        entry(i, 1, at=at)
        for i, at in enumerate((start - tick, start, end - tick, end))
    ]
    quota = QuotaService(SimpleNamespace(entries=lambda: rows))
    within_day = 2
    assert quota.count("alpha", date(2026, month, day)) == within_day


@given(COSTS)
def test_unknown_pricing_propagates(costs):
    pricing = PricingService({})
    missing = pricing.cost("unknown", Usage(2, 1))
    assert missing is None
    rows = [entry(i, cost) for i, cost in enumerate(costs)]
    rows.append(entry(-1, missing))
    assert totals(rows).cost is None
    assert by_day(rows, UTC)[START.date()].cost is None
    assert PricingService.estimate(Anchor(START, 100), rows).amount is None


def test_round_once_and_preserve_known_zero():
    pricing = PricingService({"demo": Price(Decimal("0.5"), Decimal("0.5"))})
    assert pricing.cost("demo", Usage(1, 0)) == 0
    assert pricing.cost("demo", Usage(1, 1)) == 1
    rounded_up = 2
    assert pricing.cost("demo", Usage(1, 2)) == rounded_up
    assert pricing.cost("demo", None) is None
    with pytest.raises(ValueError, match="integer"):
        entry(1, 0.1)


def test_high_precision_rates_keep_the_fraction_above_a_tie():
    price = Price(Decimal("0.50000000000000000000000000001"), Decimal("0"))
    assert PricingService({"demo": price}).cost("demo", Usage(1, 0)) == 1
