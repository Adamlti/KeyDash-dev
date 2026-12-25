"""Black-box checks for durable offline imports and failure isolation."""

from datetime import date

import pytest

from keydash.domain import InputError
from keydash.main import tracker

DAY = date(2026, 3, 1)
USAGE = "date,requests,input_tokens,output_tokens"
COMBINED = USAGE + ",usd"
BILLING = "date,usd"


def test_separate_reports_and_combined_file_replacement(tmp_path):
    db = tmp_path / "history.db"
    both = tmp_path / "combined.csv"
    bill = tmp_path / "billing.csv"
    both.write_text(f"{COMBINED}\n{DAY},1,2,3,4")
    bill.write_text(f"{BILLING}\n{DAY},2.5")
    app = tracker(db)
    source = app.import_file(both, "Gemini", "A")
    app.import_file(bill, "Gemini", "A")
    both.write_text(f"{COMBINED}\n{DAY},9,20,30,100")
    bill.write_text(f"{BILLING}\n{DAY},-0.025")
    app = tracker(db)
    expected_requests = 9
    for _ in range(2):
        result = app.refresh()
        assert result.checked == len([both, bill]) and not result.failed
        assert app.read(source).charges == {DAY: -25000}
        assert app.read(source).usage[DAY].requests == expected_requests
    app.import_file(both, "Gemini", "A")
    assert app.refresh().checked == 1
    assert app.read(source).charges == {DAY: 100000000}


def test_failure_isolated_and_recoverable_without_new_link(tmp_path):
    db = tmp_path / "history.db"
    app = tracker(db)
    paths = [tmp_path / f"{i}.csv" for i in range(3)]
    sources = []
    for provider, path in zip(["OpenAI", "Gemini", "Anthropic"], paths, strict=True):
        path.write_text(f"{COMBINED}\n{DAY},1,2,3,4")
        sources.append(app.import_file(path, provider, "A"))
    paths[0].rename(tmp_path / "moved.csv")
    paths[1].write_text(f"{COMBINED}\n{DAY},2,3,4,5\nbad")
    paths[2].write_text(f"{COMBINED}\n{DAY},4,5,6,7")
    result = tracker(db).refresh()
    assert {x.scope.provider for x in result.failed} == {"Gemini", "OpenAI"}
    assert [app.read(s).usage[DAY].requests for s in sources] == [1, 1, 4]
    assert [app.read(s).charges[DAY] for s in sources] == [4000000, 4000000, 7000000]
    for path in paths:
        path.write_text(f"{COMBINED}\n{DAY},5,0,0,0")
    assert not app.refresh().failed
    assert [app.read(s).usage[DAY].requests for s in sources] == [5, 5, 5]


def test_unlink_keeps_history_and_prevents_cross_account_updates(tmp_path):
    db = tmp_path / "history.db"
    app = tracker(db)
    path = tmp_path / "report.csv"
    path.write_text(f"{USAGE}\n{DAY},7,8,9")
    old = app.import_file(path, "Anthropic", "Studio")
    with pytest.raises(InputError):
        app.import_file(path, "OpenAI", "Second")
    app.unlink(old.scope)
    assert tracker(db).refresh().checked == 0
    new = app.import_file(path, "OpenAI", "Second")
    path.write_text(f"{USAGE}\n{DAY},1,1,1")
    assert not app.refresh().failed
    original_requests = 7
    assert app.read(old).usage[DAY].requests == original_requests
    assert app.read(new).usage[DAY].requests == 1


def test_failed_relink_and_locality_checks_protect_last_import(tmp_path, monkeypatch):
    db = tmp_path / "history.db"
    path = tmp_path / "daily.csv"
    path.write_text(f"{BILLING}\n{DAY},1")
    app = tracker(db)
    source = app.import_file(path, "OpenAI", "A")
    other = tmp_path / "broken.csv"
    other.write_text("broken")
    with pytest.raises(InputError):
        app.import_file(other, "OpenAI", "A")
    path.write_text(f"{USAGE}\n{DAY},12,1,2")
    assert app.refresh().failed
    assert not app.read(source).usage
    path.write_text(f"{BILLING}\n{DAY},2")
    with monkeypatch.context() as patch:
        patch.setattr("keydash.application.tracking.is_local_file", lambda _p: False)
        assert app.refresh().failed
    assert app.read(source).charges == {DAY: 1000000}
    assert not app.refresh().failed
    assert app.read(source).charges == {DAY: 2000000}
