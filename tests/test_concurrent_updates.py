"""Deterministic races at the point between reading a file and saving its data."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

import pytest

from keydash.application.tracking import Source
from keydash.domain import InputError, StaleChoiceError, Totals, Usage
from keydash.main import tracker
from keydash.presentation.window import TrackerWindow

DAY = date(2026, 4, 6)


def _log(path, count):
    path.write_text(
        json.dumps(
            {
                "timestamp": f"{DAY}T16:30:00Z",
                "provider": "OpenAI",
                "request_id": "example",
                "input_tokens": count,
                "output_tokens": 4,
            },
        ),
    )


@pytest.mark.parametrize("race", ["single", "retry", "exhaust"])
def test_competing_scans_only_retry_fresh_inputs(tmp_path, monkeypatch, race):
    db = tmp_path / "db"
    first, second = tracker(db), tracker(db)
    logs = tmp_path / "logs"
    logs.mkdir()
    scope = first.collector.link(logs, "App log", "OpenAI", "Studio")
    path = logs / "a.usage.jsonl"
    _log(path, 1)
    attempts = []
    original = first._history.collect

    def delayed(folder, rows, versions):
        attempts.append(rows[0].usage.inputs)
        if len(attempts) == 1 or race == "exhaust":
            _log(path, 10 ** len(attempts))
            assert not second.collector.scan().failed
        return original(folder, rows, versions)

    monkeypatch.setattr(first._history, "collect", delayed)
    scan = first.collector.scan if race == "single" else first.collector.scan_with_retry
    result = scan()
    assert attempts == ([1] if race == "single" else [1, 10])
    assert result.failed == (() if race == "retry" else (scope,))
    final = 100 if race == "exhaust" else 10
    assert tracker(db).read(Source(scope)).usage == {
        DAY: Totals(1, Usage(final, 4), None),
    }


def test_retry_keeps_newer_choice_and_does_not_rescan_other_source(
    tmp_path,
    monkeypatch,
):
    db = tmp_path / "db"
    first, second = tracker(db), tracker(db)
    logs = tmp_path / "logs"
    logs.mkdir()
    scope = first.collector.link(logs, "App log", "OpenAI", "Studio")
    other = first.collector.link(tmp_path, "App log", "OpenAI", "Other")
    _log(logs / "a.usage.jsonl", 1)
    _log(tmp_path / "b.usage.jsonl", 3)
    attempts = []
    original = first._history.collect

    def delayed(folder, rows, versions):
        attempts.append(folder.scope)
        if attempts == [scope]:
            _log(logs / "c.usage.jsonl", 10)
            conflict = second.collector.scan().details[0].conflicts[0]
            second.collector.resolve(conflict, conflict.options[1])
        return original(folder, rows, versions)

    monkeypatch.setattr(first._history, "collect", delayed)
    result = first.collector.scan_with_retry()
    assert not result.failed
    assert attempts == [scope, scope, other]
    selected = result.details[0].conflicts[0].selected
    assert selected is not None and selected.usage == Usage(10, 4)
    assert first.read(Source(scope)).usage == {DAY: Totals(1, Usage(10, 4), None)}
    assert first.read(Source(other)).usage == {DAY: Totals(1, Usage(3, 4), None)}


def test_old_folder_dialog_cannot_remove_a_replacement(tmp_path):
    db = tmp_path / "db"
    first, second = tracker(db), tracker(db)
    logs = tmp_path / "logs"
    logs.mkdir()
    opened = tuple(first.collector.folders())
    scope = second.collector.link(logs, "App log", "OpenAI", "Studio")
    with pytest.raises(InputError):
        first.collector.link(tmp_path, "App log", "OpenAI", "Studio", expected=opened)
    opened = tuple(first.collector.folders())
    second.collector.link(tmp_path, "App log", "OpenAI", "Studio")
    with pytest.raises(InputError):
        first.collector.unlink(scope, expected=opened)
    assert first.collector.folders()[0].path == str(tmp_path)


def test_simultaneous_saves_commit_only_one_choice(tmp_path, monkeypatch):
    db = tmp_path / "db"
    first, second = tracker(db), tracker(db)
    scope = first.collector.link(tmp_path, "App log", "OpenAI", "Sharing")
    _log(tmp_path / "a.usage.jsonl", 1)
    _log(tmp_path / "b.usage.jsonl", 10)
    ready = Barrier(2, timeout=10)

    def choose(client, index):
        conflict = client.collector.scan().details[0].conflicts[0]
        save = client._history.save_choice

        def together(*args):
            ready.wait()
            return save(*args)

        monkeypatch.setattr(client._history, "save_choice", together)
        option = conflict.options[index]
        try:
            client.collector.resolve(conflict, option)
        except StaleChoiceError:
            return None
        else:
            return option

    first.collector.scan()
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(choose, (first, second), (0, 1)))
    assert results.count(None) == 1
    winner = next(choice for choice in results if choice)
    reopened = tracker(db)
    assert reopened.read(Source(scope)).usage == {DAY: Totals(1, winner.usage, None)}
    assert reopened.collector.scan().details[0].conflicts[0].selected == winner


def _report(path, count):
    path.write_text(
        f"date,requests,input_tokens,output_tokens,usd\n{DAY},1,{count},4,{count}.25",
    )


@pytest.mark.parametrize("action", ["refresh", "unlink", "relink", "manual", "repeat"])
def test_delayed_report_cannot_overwrite_newer_commit(tmp_path, monkeypatch, action):
    db = tmp_path / "db"
    first, second = tracker(db), tracker(db)
    path = tmp_path / "daily.csv"
    _report(path, 1)
    source = first.import_file(path, "OpenAI", "Studio")
    _report(path, 2)
    attempts = []
    original = first._load

    def delayed(file, provider):
        parsed = original(file, provider)
        usage = parsed.usage[DAY].usage
        assert usage is not None
        attempts.append(usage.inputs)
        if len(attempts) == 1 or action == "repeat":
            _report(path, 10 ** len(attempts))
            if action in ("unlink", "relink"):
                second.unlink(source.scope)
            if action in ("relink", "manual"):
                second.import_file(path, "OpenAI", "Studio")
            elif action != "unlink":
                assert not second.refresh().failed
        return parsed

    monkeypatch.setattr(first, "_load", delayed)
    if action == "manual":
        with pytest.raises(InputError):
            first.import_file(path, "OpenAI", "Studio")
    else:
        assert bool(first.refresh().failed) == (action != "refresh")
    assert attempts == ([2, 10] if action in ("refresh", "repeat") else [2])
    assert bool(first.links()) == (action != "unlink")
    expected = {"unlink": 1, "repeat": 100}.get(action, 10)
    saved = tracker(db).read(source)
    assert saved.usage == {DAY: Totals(1, Usage(expected, 4), None)}
    assert saved.charges == {DAY: expected * 1_000_000 + 250000}


def test_stale_report_unlink_review_reads_saved_values_only(tmp_path, qtbot):
    db = tmp_path / "db"
    first, second = tracker(db), tracker(db)
    path = tmp_path / "old.csv"
    _report(path, 1)
    source = first.import_file(path, "OpenAI", "Studio")
    window = TrackerWindow(first)
    qtbot.addWidget(window)
    window.show()
    window.import_button.click()
    dialog = window.dialog
    new = tmp_path / "new.csv"
    _report(new, 10)
    second.import_file(new, "OpenAI", "Studio")
    _report(new, 100)
    dialog.unlink.click()
    assert "changed elsewhere" in dialog.error.text()
    assert dialog.cancel.isVisible()
    assert not dialog.account.isEnabled()
    assert dialog.choose.text() == "Review latest version"
    dialog.choose.click()
    assert window.spend.amount.text() == "$10.25"
    assert first.links()[0].path == str(new)
    assert first.read(source).charges == {DAY: 10_250_000}


def test_failed_combined_update_rolls_back_version_links_and_usage(
    tmp_path,
    monkeypatch,
):
    first = tracker(tmp_path / "db")
    path = tmp_path / "old.csv"
    _report(path, 1)
    source = first.import_file(path, "OpenAI", "Studio")
    version = first.links()[0].version
    old = first.read(source)
    new = tmp_path / "new.csv"
    _report(new, 22)

    def fail(*_args):
        raise OSError

    monkeypatch.setattr(first._history, "_write_costs", fail)
    with pytest.raises(OSError):
        first.import_file(new, "OpenAI", "Studio")
    assert first.links()[0].version == version
    assert first.links()[0].path == str(path)
    assert first.read(source) == old
