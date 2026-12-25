from datetime import date

import pytest

from keydash.application.tracking import Tracker
from keydash.domain import Failure, InputError, Totals, Usage
from keydash.infrastructure.http import LiveHTTP
from keydash.infrastructure.ledger import Ledger

HEADER = "date,requests,input_tokens,output_tokens"
DAY = date(2026, 3, 1)


def test_exchange_without_a_mock_is_blocked_before_auth(secret, monkeypatch):
    def forbidden(*_args):
        pytest.fail("Attempted authentication")

    monkeypatch.setattr("keydash.infrastructure.http._inject_auth", forbidden)
    secret.provider = "OpenAI"
    assert LiveHTTP().exchange("OpenAI", secret, payload={}) is Failure.BLOCKED
    assert LiveHTTP().exchange("OpenAI", secret, query={}) is Failure.BLOCKED


@pytest.mark.parametrize("provider", ["OpenAI", "Anthropic", "Gemini"])
def test_reimport_and_partial_corrections_survive_restart(tmp_path, provider):
    db = tmp_path / "tracker.db"
    tracker = Tracker(Ledger(db))
    path = tmp_path / "local.csv"
    path.write_text(
        f"{HEADER},usd\n2026-03-01,2,30,40,-0.0050015", encoding="utf-8-sig",
    )
    source = tracker.import_file(path, provider, " A ")
    tracker.import_file(path, provider, "A")
    assert tracker.read(source).charges == {DAY: -5002}
    assert tracker.read(source).usage == {DAY: Totals(2, Usage(30, 40), None)}
    path.write_text(f"{HEADER}\n2026-03-01,3,5,7")
    tracker.import_file(path, provider, "A")
    assert tracker.read(source).charges == {DAY: -5002}
    path.write_text("date,usd\n2026-03-01,0")
    tracker.import_file(path, provider, "A")
    tracker = Tracker(Ledger(db))
    assert tracker.sources() == [source]
    assert tracker.read(source).usage == {DAY: Totals(3, Usage(5, 7), None)}
    assert tracker.read(source).charges == {DAY: 0}


@pytest.mark.parametrize(
    "row",
    [
        "2026-03-01,4,8,0,4",
        "2026-02-30,1,0,0,1",
        "2026-03-02,-1,3,0,0",
        "2026-03-02,2,1.2,4,0",
        "2026-03-02,0,0,0,NaN",
        "2026-03-02,1,2,3",
    ],
)
def test_bad_last_row_keeps_both_histories_unchanged(tmp_path, rig, row):
    tracker = Tracker(rig.ledger)
    path = tmp_path / "local.csv"
    path.write_text(f"{HEADER},usd\n2026-03-01,1,2,3,4\n{row}")
    with pytest.raises(InputError):
        tracker.import_file(path, "OpenAI", "A")
    assert tracker.sources() == []
