"""Check reconciliation against a real temporary ledger with synthetic files."""

import json
from datetime import UTC, date, datetime

import pytest

from keydash.application.tracking import Source
from keydash.domain import Totals, Usage
from keydash.main import tracker

DAY = date(2026, 3, 9)
STAMP = "2026-03-09T01:00:00Z"
EVENT = {
    "request_id": "first",
    "provider": "OpenAI",
    "timestamp": STAMP,
    "input_tokens": 7,
    "output_tokens": 2,
}
FIXED = {**EVENT, "input_tokens": 100, "timestamp": "2026-03-10T01:30:00Z"}


def _write(path, *rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


@pytest.mark.parametrize("reverse", [True, False])
def test_conflicts_preserve_prior_and_resolve_after_removal(tmp_path, reverse):
    db = tmp_path / "db"
    app = tracker(db)
    source = Source(app.collector.link(tmp_path, "App log", "OpenAI", "Example"))
    first, second = tmp_path / "a.usage.jsonl", tmp_path / "z.usage.jsonl"
    if reverse:
        first, second = second, first
    _write(first, FIXED)
    app.collector.scan()
    _write(second, EVENT, {**EVENT, "request_id": "other"})
    for instance in (app, tracker(db)):
        second.touch()
        for _ in range(2):
            health = instance.collector.scan().details[0]
            assert "Conflicting records (1)" in health.warnings[0]
            assert health.latest == datetime(2026, 3, 9, 1, tzinfo=UTC)
            assert instance.read(source).usage == {
                date(2026, 3, 10): Totals(1, Usage(100, 2), None),
                DAY: Totals(1, Usage(7, 2), None),
            }
    first.unlink()
    assert not instance.collector.scan().details[0].warnings
    assert instance.read(source).usage == {DAY: Totals(2, Usage(14, 4), None)}


def test_new_conflict_excluded_until_copies_agree(tmp_path):
    app = tracker(tmp_path / "db")
    source = Source(app.collector.link(tmp_path, "App log", "OpenAI", "Example"))
    _write(tmp_path / "a.usage.jsonl", EVENT)
    other = tmp_path / "b.usage.jsonl"
    _write(other, FIXED)
    assert app.collector.scan().details[0].warnings
    assert not app.read(source).usage
    _write(other, EVENT)
    assert not app.collector.scan().details[0].warnings
    assert app.read(source).usage == {DAY: Totals(1, Usage(7, 2), None)}


def test_unrecognized_files_stay_visible_and_bad_tail_isolated(tmp_path):
    app = tracker(tmp_path / "db")
    folder = tmp_path / "claude"
    folder.mkdir()
    scope = app.collector.link(folder, "Claude Code", "Anthropic", "Example")
    assert "No matching" in app.collector.scan().details[0].warnings[0]
    bad = folder / "log.jsonl"
    _write(bad, {"type": "other", "secret": "private-chat-canary"})
    for _ in range(2):
        health = app.collector.scan().details[0]
        assert health.latest is None
        assert "No recognized" in health.warnings[0]
        assert "canary" not in str(health)
    bad.write_text("{")
    good = Source(app.collector.link(tmp_path, "App log", "OpenAI", "Example"))
    _write(tmp_path / "good.usage.jsonl", EVENT)
    assert app.collector.scan().failed == (scope,)
    assert app.read(good).usage == {DAY: Totals(1, Usage(7, 2), None)}


def _sample(total, last, stamp=STAMP):
    return {
        "timestamp": stamp,
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {
                "total_token_usage": {"input_tokens": total, "output_tokens": 0},
                "last_token_usage": {"input_tokens": last, "output_tokens": 0},
            },
        },
    }


def test_gap_in_codex_counts_uses_same_day_delta_only(tmp_path):
    app = tracker(tmp_path / "db")
    source = Source(app.collector.link(tmp_path, "Codex", "OpenAI", "Example"))
    _write(
        tmp_path / "rollout-example.jsonl",
        {"type": "session_meta", "payload": {"id": "example"}},
        _sample(10, 10),
        _sample(35, 5),
        _sample(35, 5),
        _sample(100, 7, "2026-03-10T01:00:00Z"),
    )
    assert "gaps" in app.collector.scan().details[0].warnings[0]
    assert app.read(source).usage == {
        DAY: Totals(2, Usage(35, 0), None),
        date(2026, 3, 10): Totals(1, Usage(7, 0), None),
    }
