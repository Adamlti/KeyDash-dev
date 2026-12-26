"""Reproduce the published offline compatibility checks from the repository."""

from pathlib import Path

import pytest

from keydash.main import tracker
from keydash.presentation.window import TrackerWindow

EXAMPLES = Path(__file__).resolve().parents[1] / "docs" / "examples"


@pytest.mark.parametrize(
    ("provider", "name", "expected"),
    [
        ("OpenAI", "openai-usage.csv", ("390", "5", "Unknown")),
        ("Anthropic", "anthropic-usage.json", ("5,590,800", "4,210", "Unknown")),
        ("Gemini", "gemini-billing.jsonl", ("Unknown", "Unknown", "$1.23")),
    ],
)
def test_documented_export(tmp_path, qtbot, provider, name, expected):
    db = tmp_path / "daily.db"
    path = tmp_path / name
    path.write_bytes((EXAMPLES / name).read_bytes())
    tracker(db).import_file(path, provider, "Sample")
    window = TrackerWindow(tracker(db))
    qtbot.addWidget(window)
    window.refresh.click()
    assert "Imported report" in window.source.currentText()
    assert (
        window.tokens.amount.text(),
        window.requests.amount.text(),
        window.spend.amount.text(),
    ) == expected


def test_documented_app_example(tmp_path, qtbot):
    db = tmp_path / "app.db"
    name = "sample.usage.jsonl"
    (tmp_path / name).write_bytes((EXAMPLES / "writer" / name).read_bytes())
    tracker(db).collector.link(tmp_path, "App log", "OpenAI", "Sample")
    window = TrackerWindow(tracker(db))
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: window.apps.job is None)
    assert window.tokens.amount.text() == "250"
    assert window.requests.amount.text() == "2"
    assert window.spend.amount.text() == "Unknown"
