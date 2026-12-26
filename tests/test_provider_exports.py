"""Check exported numbers through the import, storage, refresh and chart path."""

import json
from datetime import date

import pytest

from keydash.domain import InputError, Totals, Usage
from keydash.main import tracker
from keydash.presentation.window import TrackerWindow

DAY = date(2026, 1, 1)
CLOUD = {
    "service": {"description": "Gemini API"},
    "usage_start_time": "2026-01-02T06:00:00Z",
    "cost": "1.12",
    "currency": "USD",
    "credits": [{"amount": "-0.20"}, {"amount": "-0.02"}],
}
CLAUDE = {
    "starting_at": "2026-01-01T00:00:00Z",
    "ending_at": "2026-01-02T00:00:00Z",
}


@pytest.mark.parametrize(
    ("provider", "report", "expected"),
    [
        (
            "OpenAI",
            "start_time,end_time,num_model_requests,input_tokens,"
            "output_tokens,input_cached_tokens,model\n"
            "1767225600,1767312000,4,280,80,10,A\n"
            "1767225600,1767312000,1,20,10,0,B",
            ("390", "5", "Unknown"),
        ),
        (
            "OpenAI",
            "start_time_iso,amount_currency,amount_value,line_item\n"
            "2026-01-01T00:00:00Z,usd,0.0800004,A\n"
            "2026-01-01T00:00:00Z,usd,-0.0249996,B",
            ("Unknown", "Unknown", "$0.055001"),
        ),
        (
            "Anthropic",
            "usage_date,model,input_tokens,cache_creation_input_tokens,"
            "cache_read_input_tokens,output_tokens,cost_usd\n"
            "2026-01-01,A,100,40,70,10,0.035",
            ("220", "Unknown", "$0.035"),
        ),
        (
            "Anthropic",
            json.dumps(
                {
                    "has_more": False,
                    "data": [
                        {
                            **CLAUDE,
                            "results": [{"amount": "123.78912", "currency": "USD"}],
                        },
                    ],
                },
            ),
            ("Unknown", "Unknown", "$1.237891"),
        ),
        (
            "Gemini",
            json.dumps(CLOUD) + "\n" + json.dumps({**CLOUD, "cost": "0.55"}),
            ("Unknown", "Unknown", "$1.23"),
        ),
        (
            "Gemini",
            "Date,Service,Subtotal (USD)\n"
            "2026-01-01,Gemini API,0.75\n2026-01-01,Gemini API,-0.25",
            ("Unknown", "Unknown", "$0.50"),
        ),
    ],
)
def test_export_to_chart(tmp_path, qtbot, provider, report, expected):
    tokens, requests, amount = expected
    db = tmp_path / "history.db"
    path = tmp_path / "export.csv"
    path.write_text(report, encoding="utf-8-sig")
    tracker(db).import_file(path, provider, "Studio")
    view = TrackerWindow(tracker(db))
    qtbot.addWidget(view)
    view.refresh.click()
    assert "1 file refreshed" in view.status.text()
    assert view.period.dates()[-1] == DAY
    assert view.tokens.amount.text() == tokens
    assert view.requests.amount.text() == requests
    assert view.spend.amount.text() == amount


def test_usage_and_cost_json_keep_provider_units_separate(tmp_path):
    app = tracker(tmp_path / "db")
    path = tmp_path / "claude.json"
    usage = {
        "requests": 3,
        "uncached_input_tokens": 12,
        "cache_read_input_tokens": 20,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 2,
            "ephemeral_1h_input_tokens": 4,
        },
        "output_tokens": 7,
    }
    path.write_text(
        json.dumps({"data": [{**CLAUDE, "usage": usage}], "has_more": False}),
    )
    source = app.import_file(path, "Anthropic", "Studio")
    assert app.read(source).usage == {DAY: Totals(3, Usage(38, 7), None)}
    cost = tmp_path / "cost.json"
    cost.write_text(
        json.dumps(
            {
                "has_more": False,
                "data": [{**CLAUDE, "cost": {"currency": "USD", "amount": "7.5"}}],
            },
        ),
    )
    app.import_file(cost, "Anthropic", "Studio")
    assert app.read(source).charges == {DAY: 75000}
    other = tmp_path / "usage.json"
    other.write_text(
        json.dumps(
            {
                "data": [
                    {
                        "start_time": 1767225600,
                        "end_time": 1767312000,
                        "results": [
                            {
                                "num_model_requests": 3,
                                "input_tokens": 55,
                                "output_tokens": 4,
                            },
                        ],
                    },
                ],
                "has_more": False,
            },
        ),
    )
    second = app.import_file(other, "OpenAI", "Studio")
    assert app.read(second).usage == {DAY: Totals(3, Usage(55, 4), None)}


@pytest.mark.parametrize(
    ("provider", "report"),
    [
        (
            "Anthropic",
            {
                "has_more": True,
                "data": [{**CLAUDE, "cost": {"amount": "4", "currency": "USD"}}],
            },
        ),
        ("Gemini", [{**CLOUD, "currency": "EUR"}]),
        ("Gemini", [CLOUD, {**CLOUD, "service": {"description": "Storage"}}]),
        (
            "OpenAI",
            {
                "has_more": False,
                "data": [
                    {
                        "start_time": 1767225600,
                        "end_time": 1767229200,
                        "results": [{"amount": {"value": 1, "currency": "USD"}}],
                    },
                ],
            },
        ),
        ("OpenAI", CLOUD),
        (
            "Anthropic",
            {
                "has_more": False,
                "data": [{**CLAUDE, "cost": {"amount": "NaN", "currency": "USD"}}],
            },
        ),
    ],
)
def test_bad_exports_do_not_commit_partial_figures(tmp_path, provider, report):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(report))
    app = tracker(tmp_path / "db")
    with pytest.raises(InputError):
        app.import_file(path, provider, "Studio")
    assert not app.sources()
    assert not app.links()
