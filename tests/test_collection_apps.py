"""Synthetic external app histories only. No real profile or transcript access."""

import json
from datetime import date
from pathlib import Path

import pytest

from keydash.application.tracking import Source
from keydash.domain import InputError, Totals, Usage
from keydash.main import tracker

STAMP = "2026-03-09T01:00:00Z"
DAY = date(2026, 3, 9)


def _write(path, *rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _codex(inputs, outputs):
    return {
        "timestamp": STAMP,
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {
                "total_token_usage": {
                    "input_tokens": inputs,
                    "output_tokens": outputs,
                    "cached_input_tokens": 1,
                },
            },
        },
    }


def test_codex_cumulative_usage_new_files_restart_and_unlink(tmp_path):
    db = tmp_path / "history.db"
    folder = tmp_path / "sessions"
    day = folder / "2026" / "03" / "09"
    day.mkdir(parents=True)
    app = tracker(db)
    scope = app.collector.link(folder, "Codex", "OpenAI", "Studio")
    source = Source(scope)
    assert not app.collector.scan().failed
    first = day / "rollout-one.jsonl"
    meta = {"type": "session_meta", "payload": {"id": "unique-session-canary"}}
    _write(
        first,
        meta,
        {"type": "response_item", "text": "private-chat-canary"},
        _codex(10, 4),
        _codex(10, 4),
        _codex(35, 8),
    )
    assert app.collector.scan().updated == 1
    assert not app.collector.scan().updated
    assert app.read(source).usage == {DAY: Totals(2, Usage(35, 8), None)}
    second = day / "rollout-copy.jsonl"
    second.write_bytes(first.read_bytes())
    app = tracker(db)
    assert not app.collector.scan().failed
    assert app.read(source).usage == {DAY: Totals(2, Usage(35, 8), None)}
    assert not app.read(source).charges
    assert b"private-chat-canary" not in db.read_bytes()
    assert b"unique-session-canary" not in db.read_bytes()
    app.collector.unlink(scope)
    _write(first, meta, _codex(100, 90))
    assert not tracker(db).collector.scan().updated
    assert app.read(source).usage == {DAY: Totals(2, Usage(35, 8), None)}


def test_claude_cache_and_message_updates(tmp_path):
    app = tracker(tmp_path / "db")
    source = Source(app.collector.link(tmp_path, "Claude Code", "Anthropic", "Work"))
    row = {
        "timestamp": STAMP,
        "type": "assistant",
        "message": {
            "id": "m1",
            "usage": {
                "input_tokens": 3,
                "cache_creation_input_tokens": 8,
                "cache_read_input_tokens": 4,
                "output_tokens": 6,
            },
        },
    }
    _write(tmp_path / "conversation.jsonl", {"type": "user"}, row, row)
    assert not app.collector.scan().failed
    assert app.read(source).usage == {DAY: Totals(1, Usage(15, 6), None)}


@pytest.mark.parametrize("suffix", ["json", "jsonl"])
def test_gemini_session_uses_pacific_dates(tmp_path, suffix):
    app = tracker(tmp_path / "db")
    source = Source(app.collector.link(tmp_path, "Gemini CLI", "Gemini", "Studio"))
    path = tmp_path / f"session-one.{suffix}"
    row = {
        "timestamp": STAMP,
        "type": "gemini",
        "id": "reply",
        "tokens": {"input": 30, "output": 12, "cached": 7, "thoughts": 4, "tool": 3},
    }
    _write(path, {"messages": [row]} if suffix == "json" else row)
    assert not app.collector.scan().failed
    assert app.read(source).usage == {date(2026, 3, 8): Totals(1, Usage(33, 16), None)}


def test_bad_tail_retries_other_apps_stay_separate(tmp_path):
    app = tracker(tmp_path / "db")
    source = Source(app.collector.link(tmp_path, "App log", "OpenAI", "Dev"))
    row = {
        "provider": "OpenAI",
        "request_id": "one",
        "input_tokens": 10,
        "output_tokens": 2,
        "timestamp": STAMP,
    }
    path = tmp_path / "run.usage.jsonl"
    _write(path, row)
    _write(tmp_path / "unrelated.jsonl", {**row, "request_id": "skip"})
    assert not app.collector.scan().failed
    _write(path, row, {**row, "request_id": "two"})
    with path.open("a") as stream:
        stream.write('{"partial"')
    assert app.collector.scan().failed == (source.scope,)
    assert app.read(source).usage == {DAY: Totals(1, Usage(10, 2), None)}
    _write(path, row, {**row, "request_id": "two"})
    assert not app.collector.scan().failed
    assert app.read(source).usage == {DAY: Totals(2, Usage(20, 4), None)}
    report = tmp_path / "report.csv"
    report.write_text("date,requests,input_tokens,output_tokens\n2026-03-09,3,15,9")
    csv = app.import_file(report, "OpenAI", "Dev")
    assert app.read(csv).usage == {DAY: Totals(3, Usage(15, 9), None)}
    assert app.read(source).usage == {DAY: Totals(2, Usage(20, 4), None)}


def test_corrected_day_moves_existing_event_without_changing_totals(tmp_path):
    app = tracker(tmp_path / "db")
    source = Source(app.collector.link(tmp_path, "App log", "OpenAI", "Dev"))
    row = {
        "provider": "OpenAI",
        "request_id": "first",
        "timestamp": STAMP,
        "input_tokens": 9,
        "output_tokens": 12,
    }
    path = tmp_path / "daily.usage.jsonl"
    _write(path, row)
    assert not app.collector.scan().failed
    assert app.read(source).usage == {DAY: Totals(1, Usage(9, 12), None)}
    _write(path, row, {**row, "timestamp": "2026-03-10T01:00:00Z"})
    assert not app.collector.scan().failed
    assert app.read(source).usage == {date(2026, 3, 10): Totals(1, Usage(9, 12), None)}


def test_no_remote_or_unlinked_scan(tmp_path, monkeypatch, sample):
    app = tracker(tmp_path / "db")

    def forbidden(*_args):
        pytest.fail("Unexpected directory scan")

    monkeypatch.setattr(Path, "iterdir", forbidden)
    with pytest.raises(InputError):
        app.collector.link(Path("//example.invalid/share/jobs"), "Codex", "OpenAI", "X")
    with pytest.raises(InputError):
        app.collector.link(tmp_path, "Claude Code", "OpenAI", "X")
    with pytest.raises(InputError):
        app.collector.link(tmp_path, "Codex", "OpenAI", sample)
    assert not app.collector.scan().failed
