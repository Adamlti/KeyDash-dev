"""Concurrent local clients exercised only through the documented public API."""

from __future__ import annotations

import json
from datetime import date

import pytest

from keydash.application.tracking import Source
from keydash.main import tracker
from keydash.presentation.window import TrackerWindow

DAY = date(2026, 12, 20)
REQUEST_ID = "synthetic-window-request-001"


@pytest.fixture
def copies(tmp_path):
    folder = tmp_path / "private-synthetic-folder"
    folder.mkdir()
    paths = []
    for name, inputs, outputs in [("first", 101, 11), ("second", 202, 22)]:
        path = folder / f"{name}.usage.jsonl"
        record = {
            "request_id": REQUEST_ID,
            "provider": "OpenAI",
            "timestamp": "2026-12-20T12:00:00+00:00",
            "input_tokens": inputs,
            "output_tokens": outputs,
        }
        path.write_text(json.dumps(record) + "\n", encoding="utf-8")
        paths.append(path)
    return folder, {path: path.read_bytes() for path in paths}


@pytest.fixture
def shared_clients(tmp_path, copies):
    first = tracker(tmp_path / "shared.sqlite3")
    scope = first.collector.link(copies[0], "App log", "OpenAI", "Demo")
    second = tracker(tmp_path / "shared.sqlite3")
    return first, second, scope


def current_conflict(client, scope):
    result = client.collector.scan()
    assert not result.failed
    details = [detail for detail in result.details if detail.scope == scope]
    assert len(details) == 1
    assert len(details[0].conflicts) == 1
    return details[0].conflicts[0]


def option_with_inputs(conflict, inputs):
    matches = [option for option in conflict.options if option.usage.inputs == inputs]
    assert len(matches) == 1
    return matches[0]


def assert_selected_usage(client, scope, inputs, outputs):
    snapshot = client.read(Source(scope))
    assert set(snapshot.usage) == {DAY}
    usage = snapshot.usage[DAY]
    assert usage.requests == 1
    assert usage.usage.inputs == inputs
    assert usage.usage.outputs == outputs


def row_with_inputs(picker, inputs):
    matches = [
        row
        for row in range(picker.copies.rowCount())
        if picker.copies.item(row, 3).text() == str(inputs)
    ]
    assert len(matches) == 1
    return matches[0]


@pytest.fixture
def stale_window(qtbot, shared_clients):
    first, second, scope = shared_clients
    current_conflict(first, scope)
    window = TrackerWindow(first)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.apps.job is None)
    window.apps.review.click()
    picker = window.apps.picker
    picker.copies.selectRow(row_with_inputs(picker, 101))

    latest = current_conflict(second, scope)
    second.collector.resolve(latest, option_with_inputs(latest, 202))
    assert_selected_usage(second, scope, 202, 22)

    picker.save.click()
    qtbot.waitUntil(
        lambda: (
            window.apps.job is None and "Choice not saved" in window.freshness.text()
        ),
    )
    return window, first, second, scope


def test_two_windows_review_latest_requires_a_new_explicit_choice(
    qtbot,
    stale_window,
    copies,
):
    window, first, second, scope = stale_window
    notice = window.freshness.text()
    assert REQUEST_ID not in notice
    assert str(copies[0]) not in notice
    assert all(str(path) not in notice for path in copies[1])
    assert_selected_usage(first, scope, 202, 22)

    assert window.apps.latest.isVisible()
    window.apps.latest.click()
    qtbot.waitUntil(lambda: window.apps.job is None)
    picker = window.apps.picker
    assert picker.isVisible()
    assert picker.copies.currentRow() == row_with_inputs(picker, 202)
    assert_selected_usage(second, scope, 202, 22)

    picker.copies.selectRow(row_with_inputs(picker, 101))
    qtbot.waitUntil(lambda: window.apps.job is None)
    assert_selected_usage(second, scope, 202, 22)
    picker.save.click()
    qtbot.waitUntil(lambda: window.apps.job is None)
    assert_selected_usage(second, scope, 101, 11)
    assert window.tokens.amount.text() == "112"
    assert all(path.read_bytes() == original for path, original in copies[1].items())


def test_two_windows_cancel_dismisses_stale_notice_without_replaying_choice(
    qtbot,
    stale_window,
    copies,
):
    window, first, second, scope = stale_window
    assert window.apps.dismiss.isVisible()
    window.apps.dismiss.click()
    qtbot.waitUntil(lambda: window.apps.job is None)
    assert "Choice not saved" not in window.freshness.text()
    assert not window.apps.latest.isVisible()
    assert not window.apps.dismiss.isVisible()
    assert_selected_usage(first, scope, 202, 22)
    assert_selected_usage(second, scope, 202, 22)
    assert all(path.read_bytes() == original for path, original in copies[1].items())


@pytest.mark.parametrize("scan_method", ["scan", "scan_with_retry"])
def test_noop_rescan_keeps_an_open_explicit_choice_usable(
    shared_clients,
    copies,
    scan_method,
):
    first, second, scope = shared_clients
    conflict = current_conflict(first, scope)
    selection = option_with_inputs(conflict, 202)

    result = getattr(second.collector, scan_method)()
    assert not result.failed
    first.collector.resolve(conflict, selection)

    assert_selected_usage(first, scope, 202, 22)
    assert_selected_usage(second, scope, 202, 22)
    assert all(path.read_bytes() == original for path, original in copies[1].items())
