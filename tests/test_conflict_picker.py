"""End-to-end local conflict reconciliation with isolated synthetic event files."""

import json
from dataclasses import replace
from datetime import date

import pytest

from keydash.application.tracking import Source
from keydash.domain import InputError, Totals, Usage
from keydash.main import tracker
from keydash.presentation.window import TrackerWindow

EARLY = date(2026, 3, 1)
LATE = date(2026, 3, 3)


def _write(path, *rows):
    events = [
        {
            "provider": "OpenAI",
            "request_id": f"private-id-{key}",
            "timestamp": f"{day}T15:16:17Z",
            "input_tokens": count,
            "output_tokens": 7,
            "text": "private-chat-canary",
        }
        for key, day, count in rows
    ]
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


def _setup(root):
    folder = root / "private-log-path"
    folder.mkdir()
    a, b = folder / "original.usage.jsonl", folder / "other.usage.jsonl"
    _write(a, ("one", EARLY, 21))
    _write(b, ("one", LATE, 60))
    db = root / "example.db"
    app = tracker(db)
    scope = app.collector.link(folder, "App log", "OpenAI", "Demo")
    return app, Source(scope), db, a, b


def _open(qtbot, app):
    ui = TrackerWindow(app)
    qtbot.addWidget(ui)
    ui.show()
    qtbot.waitUntil(lambda: ui.apps.job is None)
    return ui


def _pick(ui, inputs):
    ui.apps.review.click()
    dialog = ui.apps.picker
    table = dialog.copies
    for row in range(table.rowCount()):
        if table.item(row, 3).text() == str(inputs):
            table.selectRow(row)
            assert dialog.save.isEnabled()
            return dialog
    pytest.fail("Missing copy")


def test_first_choice_cancel_restart_change_and_unmodified_files(tmp_path, qtbot):
    app, source, db, a, b = _setup(tmp_path)
    third = a.with_name("another.usage.jsonl")
    third.write_bytes(a.read_bytes())
    originals = {p: p.read_bytes() for p in (a, b, third)}
    ui = _open(qtbot, app)
    assert ui.empty.isVisible()
    assert ui.apps.review.isVisible()
    assert ui.apps.review.text() == "Resolve conflicts (1)"
    ui.apps.review.click()
    picker = ui.apps.picker
    assert not picker.save.isEnabled()
    assert picker.choice() is None
    rows = [picker.copies.item(i, 1).text() for i in range(picker.copies.rowCount())]
    assert sorted(rows) == ["2026-03-01 15:16:17", "2026-03-03 15:16:17"]
    picker.copies.selectRow(0)
    picker.cancel.click()
    assert not app.read(source).usage
    _pick(ui, 60).save.click()
    qtbot.waitUntil(lambda: ui.apps.job is None)
    assert ui.tokens.amount.text() == "67"
    assert ui.requests.amount.text() == "1"
    assert ui.spend.amount.text() == "Unknown"
    assert "Conflicting records" not in ui.freshness.text()
    assert ui.apps.review.text() == "Review choices"
    ui.refresh.click()
    qtbot.waitUntil(lambda: ui.apps.job is None)
    assert app.read(source).usage == {LATE: Totals(1, Usage(60, 7), None)}
    ui.close()
    view = _open(qtbot, tracker(db))
    assert view.apps.review.text() == "Review choices"
    assert view.tokens.amount.text() == "67"
    view.apps.review.click()
    current = view.apps.picker
    assert not current.save.isEnabled()
    assert current.choice()[1].usage == Usage(60, 7)
    current.cancel.click()
    _pick(view, 21).save.click()
    qtbot.waitUntil(lambda: view.apps.job is None)
    assert view.tokens.amount.text() == "28"
    assert app.read(source).usage == {EARLY: Totals(1, Usage(21, 7), None)}
    assert {p: p.read_bytes() for p in originals} == originals
    for secret in (b"private-id-one", b"private-chat-canary", b"original.usage.jsonl"):
        assert secret not in db.read_bytes()


def test_different_conflicts_do_not_share_selections(tmp_path, qtbot):
    app, source, _, a, b = _setup(tmp_path)
    _write(a, ("one", EARLY, 21), ("two", EARLY, 81))
    _write(b, ("one", LATE, 60), ("two", LATE, 31))
    ui = _open(qtbot, app)
    assert ui.apps.review.text() == "Resolve conflicts (2)"
    ui.apps.review.click()
    dialog = ui.apps.picker
    dialog.copies.selectRow(0)
    first = dialog.choice()[1]
    dialog.events.setCurrentIndex(1)
    assert not dialog.save.isEnabled()
    dialog.copies.selectRow(0)
    second = dialog.choice()[1]
    dialog.save.click()
    qtbot.waitUntil(lambda: ui.apps.job is None)
    assert ui.apps.review.text() == "Resolve conflicts (1)"
    assert app.read(source).usage == {second.day: Totals(1, second.usage, None)}
    _pick(ui, first.usage.inputs).save.click()
    qtbot.waitUntil(lambda: ui.apps.job is None)
    assert ui.apps.review.text() == "Review choices"
    assert ui.requests.amount.text() == "2"


def test_stale_modal_refuses_changed_data_and_reopens(tmp_path, qtbot):
    app, source, _, _, b = _setup(tmp_path)
    ui = _open(qtbot, app)
    picker = _pick(ui, 21)
    _write(b, ("one", LATE, 999))
    picker.save.click()
    qtbot.waitUntil(lambda: ui.apps.job is None)
    assert "Choice not saved" in ui.freshness.text()
    assert not app.read(source).usage
    _pick(ui, 999).save.click()
    qtbot.waitUntil(lambda: ui.apps.job is None)
    assert "Choice not saved" not in ui.freshness.text()
    assert ui.tokens.amount.text() == "1,006"
    _write(b, ("one", LATE, 2222))
    ui.apps.start()
    qtbot.waitUntil(lambda: ui.apps.job is None)
    assert ui.apps.review.text() == "Resolve conflicts (1)"
    assert ui.tokens.amount.text() == "1,006"


def test_selection_is_scoped_to_live_folder_and_exact_candidates(tmp_path):
    app, source, db, a, b = _setup(tmp_path)
    other = tmp_path / "separate"
    other.mkdir()
    (other / a.name).write_bytes(a.read_bytes())
    (other / b.name).write_bytes(b.read_bytes())
    collector = app.collector
    other_source = Source(collector.link(other, "App log", "OpenAI", "Separate"))
    conflict = collector.scan().details[0].conflicts[0]
    choice = conflict.options[0]
    with pytest.raises(InputError):
        collector.resolve(conflict, replace(choice, usage=Usage(90, 12)))
    assert not app.read(source).usage
    conflict = collector.scan().details[0].conflicts[0]
    collector.resolve(conflict, choice)
    assert app.read(source).usage == {choice.day: Totals(1, choice.usage, None)}
    assert not app.read(other_source).usage
    fresh = tracker(db).collector
    assert fresh.scan().details[1].conflicts[0].selected is None
    fresh.unlink(source.scope)
    fresh.link(a.parent, "App log", "OpenAI", "Demo")
    with pytest.raises(InputError):
        collector.resolve(conflict, conflict.options[1])
    assert fresh.scan().details[0].conflicts[0].selected is None


def test_returning_conflict_requires_new_review(tmp_path):
    app, _, db, a, b = _setup(tmp_path)
    conflict = app.collector.scan().details[0].conflicts[0]
    app.collector.resolve(conflict, conflict.options[0])
    original = b.read_bytes()
    b.write_bytes(a.read_bytes())
    assert not app.collector.scan().details[0].conflicts
    b.write_bytes(original)
    assert tracker(db).collector.scan().details[0].conflicts[0].selected is None


def test_another_window_cannot_overwrite_a_newer_decision(tmp_path):
    app, source, db, _, _ = _setup(tmp_path)
    other = tracker(db).collector
    stale = other.scan().details[0].conflicts[0]
    current = app.collector.scan().details[0].conflicts[0]
    chosen = current.options[0]
    app.collector.resolve(current, chosen)
    with pytest.raises(InputError):
        other.resolve(stale, stale.options[1])
    assert other.scan().details[0].conflicts[0].selected == chosen
    assert app.read(source).usage == {chosen.day: Totals(1, chosen.usage, None)}


def test_pending_scan_cannot_prune_or_overwrite_newer_choice(tmp_path, monkeypatch):
    app, source, db, _, other = _setup(tmp_path)
    other.unlink()
    writer = tracker(db).collector
    collect = app._history.collect

    def finish_after_choice(folder, rows, versions):
        # Window A saw a single copy. B now finds two and selects the new one.
        assert not versions
        assert [e.usage for e in rows] == [Usage(21, 7)]
        _write(other, ("one", LATE, 60))
        conflict = writer.scan().details[0].conflicts[0]
        writer.resolve(conflict, conflict.options[1])
        return collect(folder, rows, versions)

    monkeypatch.setattr(app._history, "collect", finish_after_choice)
    assert app.collector.scan().failed == (source.scope,)
    reopened = tracker(db)
    for _ in range(2):
        saved = reopened.collector.scan().details[0].conflicts[0].selected
        assert saved is not None
        assert saved.usage == Usage(60, 7)
        assert reopened.read(source).usage == {LATE: Totals(1, Usage(60, 7), None)}
