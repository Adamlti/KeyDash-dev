"""Ambiguous files must never replace previously accepted daily figures."""

import json
from datetime import date

import pytest

from keydash.domain import InputError, Usage
from keydash.main import tracker

AMOUNT = {"value": "1.20", "currency": "USD"}
LINE = {"amount": AMOUNT, "line_item": "A"}
FLAT = {"amount_currency": "usd", "amount_value": "1.20", "line_item": "A"}
COMBINED = {
    "input_tokens": 1,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
    "output_tokens": 2,
    "cost_usd": "1.20",
}
BUCKET = {"start_time": 1767225600, "end_time": 1767312000, "results": [LINE]}
HEADER = "start_time,amount_currency,amount_value,line_item"
ROW = "1767225600,usd,1.20,Example"
CLOUD = {
    "service": {"description": "Gemini API"},
    "usage_start_time": "2026-01-02T06:00:00Z",
    "cost": "1.12",
    "currency": "USD",
    "credits": [],
}


def _claude(model, amount):
    return {
        "starting_at": "2026-01-01T00:00:00Z",
        "ending_at": "2026-01-02T00:00:00Z",
        "group": {"model": model},
        "cost": {"amount": amount, "currency": "USD"},
    }


def _page(*buckets):
    return json.dumps({"has_more": False, "data": buckets})


def _mixed_claude(*, legacy):
    charge = _claude("A", "120")
    bucket = charge.copy()
    amount = bucket.pop("cost")
    if legacy:
        return _page({**bucket, "results": [COMBINED, amount]})
    return _page({**bucket, "usage": COMBINED}, charge)


@pytest.mark.parametrize(
    ("provider", "bad"),
    [
        ("OpenAI", _page(BUCKET, BUCKET)),
        (
            "OpenAI",
            json.dumps(
                {"has_more": False, "data": [BUCKET], "costs": {"2026-01-01": [FLAT]}},
            ),
        ),
        (
            "OpenAI",
            json.dumps(
                {"has_more": True, "usage": {}, "costs": {"2026-01-01": [LINE]}},
            ),
        ),
        ("Gemini", "Date,Service,Subtotal (USD),cost_usd\n2026-01-01,Gemini API,1,9"),
        ("Gemini", json.dumps([{**CLOUD, "cost_usd": "9"}])),
        ("Anthropic", "usage_date,cost_usd,Subtotal (USD)\n2026-01-01,2,9"),
        ("Anthropic", _mixed_claude(legacy=True)),
        ("Anthropic", _mixed_claude(legacy=False)),
        (
            "OpenAI",
            _page(
                {
                    **BUCKET,
                    "results": [
                        LINE,
                        {
                            "num_model_requests": 1,
                            "input_tokens": 2,
                            "output_tokens": 5,
                        },
                    ],
                },
            ),
        ),
        ("Anthropic", "usage_date,cost_usd,amount,currency\n2026-01-01,2,200,USD"),
        ("OpenAI", _page({**BUCKET, "results": [LINE, FLAT]})),
        ("OpenAI", json.dumps({"usage": {}, "costs": {"2026-01-01": [FLAT, LINE]}})),
        ("OpenAI", f"{HEADER},input_cached_tokens\n{ROW},23"),
        ("OpenAI", f"{HEADER},input_audio_tokens\n{ROW},23"),
        (
            "Anthropic",
            _page(
                _claude("A", "120"),
                {
                    "starting_at": "2026-01-01T00:00:00Z",
                    "ending_at": "2026-01-02T00:00:00Z",
                    "group": {"model": "A"},
                    "results": [{"amount": "120", "currency": "USD"}],
                },
            ),
        ),
        ("OpenAI", f"{HEADER}\n{ROW}\n2026-01-01,USD,1.200,Example"),
        ("Anthropic", _page(_claude("A", "2"), _claude("A", "3"))),
        ("OpenAI", _page(BUCKET, {**BUCKET, "results": [{**LINE, "line_item": "B"}]})),
        ("OpenAI", _page({**BUCKET, "results": [LINE, LINE]})),
        ("OpenAI", _page({**BUCKET, "results": [{**LINE, "input_tokens": 100}]})),
        ("OpenAI", f"{HEADER}\n{ROW}\n{ROW} "),
        (
            "OpenAI",
            f"{HEADER},input_tokens,output_tokens,num_model_requests\n{ROW},1,2,3",
        ),
        ("OpenAI", f"{HEADER},start_time_iso\n{ROW},2026-01-02T00:00:00Z"),
        ("OpenAI", f"{HEADER},currency\n{ROW},eur"),
        ("OpenAI", json.dumps({"usage": {"2026-01-01": [LINE]}, "costs": {}})),
        ("Anthropic", "usage_date,cost_usd\n2026-01-01,2\n2026-01-01,2"),
        ("Anthropic", "usage_date,cost_usd\n2026-01-01,2\n2026-01-01T00:00:00Z,2.00"),
        (
            "Gemini",
            "Date,Service,Subtotal (USD)\n"
            "2026-01-01,Gemini API,2\n2026-01-01T00:00:00Z,Gemini API,2",
        ),
        (
            "Gemini",
            json.dumps(
                [CLOUD, {**CLOUD, "usage_start_time": "2026-01-01T22:00:00-08:00"}],
            ),
        ),
        (
            "Gemini",
            json.dumps(
                [
                    {**CLOUD, "credits": [{"amount": "-0.10"}, {"amount": "-0.09"}]},
                    {**CLOUD, "credits": [{"amount": "-0.09"}, {"amount": "-0.1"}]},
                ],
            ),
        ),
        ("Anthropic", "usage_date,cost_usd,output_tokens\n2026-01-01,2,20"),
        (
            "Gemini",
            "Date,Service description,Subtotal (USD)\n"
            "2026-01-01,Gemini API,1\n2026-01-01,Cloud Storage,9",
        ),
        (
            "Gemini",
            "Date,Service,Service_Description,Subtotal (USD)\n"
            "2026-01-01,Gemini API,Storage,9",
        ),
        ("Gemini", "Date,Subtotal (USD)\n2026-01-01,9"),
        ("Gemini", json.dumps([CLOUD, CLOUD])),
        (
            "Gemini",
            json.dumps(CLOUD) + "\n" + json.dumps(dict(reversed(list(CLOUD.items())))),
        ),
    ],
)
def test_reject_before_import_or_refresh(tmp_path, provider, bad):
    app = tracker(tmp_path / "db")
    path = tmp_path / "daily.csv"
    path.write_text("date,usd\n2026-01-01,3")
    source = app.import_file(path, provider, "Example")
    links = app.links()
    path.write_text(bad)
    with pytest.raises(InputError):
        app.import_file(path, provider, "Example")
    assert app.refresh().failed == tuple(links)
    assert app.links() == links
    assert app.read(source).charges == {date(2026, 1, 1): 3_000_000}
    assert not app.read(source).usage


def test_distinct_items_can_have_same_amount_and_day(tmp_path):
    app = tracker(tmp_path / "db")
    path = tmp_path / "daily.json"
    path.write_text(_page({**BUCKET, "results": [LINE, {**LINE, "line_item": "B"}]}))
    source = app.import_file(path, "OpenAI", "Example")
    assert not app.refresh().failed
    assert app.read(source).charges == {date(2026, 1, 1): 2_400_000}


def test_numeric_looking_google_labels_are_distinct(tmp_path):
    app = tracker(tmp_path / "db")
    path = tmp_path / "billing.json"
    rows = [
        {**CLOUD, "labels": [{"key": "account", "value": label}]}
        for label in ("01", "1")
    ]
    path.write_text(json.dumps(rows))
    source = app.import_file(path, "Gemini", "Example")
    assert not app.refresh().failed
    assert app.read(source).charges == {date(2026, 1, 1): 2_240_000}


def test_distinct_anthropic_groups_keep_separate_charges(tmp_path):
    app = tracker(tmp_path / "db")
    path = tmp_path / "daily.json"
    path.write_text(_page(_claude("A", "2"), _claude("B", "2")))
    source = app.import_file(path, "Anthropic", "Example")
    assert app.read(source).charges == {date(2026, 1, 1): 40_000}


def test_same_anthropic_group_can_report_separate_usage_and_cost(tmp_path):
    app = tracker(tmp_path / "db")
    path = tmp_path / "daily.json"
    charge = _claude("A", "120")
    bucket = charge.copy()
    del bucket["cost"]
    usage = {k: v for k, v in COMBINED.items() if k != "cost_usd"}
    path.write_text(_page({**bucket, "usage": usage}, charge))
    source = app.import_file(path, "Anthropic", "Example")
    assert app.read(source).charges == {date(2026, 1, 1): 1_200_000}
    assert app.read(source).usage[date(2026, 1, 1)].usage == Usage(1, 2)
