"""Freshness reflects data coverage even when no totals changed."""

import json
from datetime import UTC, datetime, timedelta

from PySide6.QtCore import QDate

from keydash.application.collection import SourceHealth
from keydash.domain import BillingScope
from keydash.main import tracker
from keydash.presentation.health import app_summary
from keydash.presentation.window import TrackerWindow


def test_report_age_and_missing_days_for_separate_metrics(tmp_path, qtbot):
    app = tracker(tmp_path / "db")
    counts = tmp_path / "usage.csv"
    bill = tmp_path / "usd.csv"
    counts.write_text(
        "date,requests,input_tokens,output_tokens\n2020-03-01,0,0,0\n2020-03-03,2,2,2",
    )
    bill.write_text("date,usd\n2020-03-01,0")
    app.import_file(counts, "OpenAI", "Example")
    app.import_file(bill, "OpenAI", "Example")
    view = TrackerWindow(app)
    qtbot.addWidget(view)
    view.show()
    assert "2 files refreshed" in view.status.text()
    assert "Usage 2020-03-03" in view.freshness.text()
    assert "Billing 2020-03-01" in view.freshness.text()
    assert "days old" in view.freshness.text()
    assert "12 of 14 days missing" in view.freshness.text()
    assert "13 of 14 days missing" in view.freshness.text()
    view.period.days.setCurrentIndex(0)
    assert "5 of 7 days missing" in view.freshness.text()
    view.period.end.setDate(QDate(2020, 2, 29))
    assert "7 of 7 days missing" in view.freshness.text()
    assert view.spend.amount.text() == "Unknown"


def test_warning_survives_unchanged_scan_and_clears_on_repair(tmp_path, qtbot):
    app = tracker(tmp_path / "db")
    app.collector.link(tmp_path, "Claude Code", "Anthropic", "Demo")
    path = tmp_path / "session.jsonl"
    path.write_text('{"type":"unsupported","text":"private-canary"}')
    view = TrackerWindow(app)
    qtbot.addWidget(view)
    view.show()
    qtbot.waitUntil(lambda: view.apps.job is None)
    assert view.freshness.isVisible()
    assert "No recognized usage" in view.freshness.text()
    assert "private-canary" not in view.apps.status.toolTip()
    view.refresh.click()
    qtbot.waitUntil(lambda: view.apps.job is None)
    assert "No recognized usage" in view.freshness.text()
    row = {
        "type": "assistant",
        "timestamp": "2020-01-01T02:30:00Z",
        "message": {"id": "one", "usage": {"input_tokens": 10, "output_tokens": 2}},
    }
    path.write_text(json.dumps(row))
    view.refresh.click()
    qtbot.waitUntil(lambda: view.apps.job is None)
    assert "No recognized" not in view.freshness.text()
    assert "2020-01-01 02:30 UTC" in view.freshness.text()
    assert "Over 24 hours old" in view.freshness.text()
    copy = tmp_path / "duplicate.jsonl"
    copy.write_text(json.dumps({**row, "timestamp": "2020-01-02T02:30:00Z"}))
    view.refresh.click()
    qtbot.waitUntil(lambda: view.apps.job is None)
    assert "Conflicting records (1)" in view.freshness.text()
    assert "Demo" in view.apps.status.toolTip()
    assert view.tokens.amount.text() == "12"
    copy.unlink()
    view.refresh.click()
    qtbot.waitUntil(lambda: view.apps.job is None)
    assert "Conflicting" not in view.freshness.text()
    assert view.tokens.amount.text() == "12"


def test_age_uses_event_time_instead_of_scan_time():
    scope = BillingScope("OpenAI", "Example", "Codex")
    now = datetime.now(UTC)
    assert not app_summary(SourceHealth(scope, now - timedelta(hours=23), ()))[1]
    assert app_summary(SourceHealth(scope, now - timedelta(hours=25), ()))[1]
    assert app_summary(SourceHealth(scope, now + timedelta(hours=1), ()))[1]
