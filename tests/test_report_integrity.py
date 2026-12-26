"""Ambiguous files must never replace previously accepted daily figures."""

import json
from datetime import date

import pytest

from keydash.domain import InputError
from keydash.main import tracker

AMOUNT = {"value": "1.20", "currency": "USD"}
LINE = {"amount": AMOUNT, "line_item": "A"}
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


def _page(*buckets):
    return json.dumps({"has_more": False, "data": buckets})


@pytest.mark.parametrize(
    ("provider", "bad"),
    [
        ("OpenAI", _page(BUCKET, BUCKET)),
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
