from datetime import date

from keydash.main import tracker
from keydash.presentation.window import TrackerWindow

HEADER = "date,requests,input_tokens,output_tokens,usd"


def test_startup_and_refresh_read_disk_without_a_picker(tmp_path, qtbot, monkeypatch):
    path = tmp_path / "report.csv"
    db = tmp_path / "usage.db"
    path.write_text(f"{HEADER}\n2026-03-01,1,2,3,0.75")
    tracker(db).import_file(path, "OpenAI", "A")
    path.write_text(f"{HEADER}\n2026-03-01,4,5,6,0.25")

    def forbidden(*_args):
        raise AssertionError

    monkeypatch.setattr(
        "keydash.presentation.window.QFileDialog.getOpenFileName",
        forbidden,
    )
    monkeypatch.setattr(
        "keydash.infrastructure.key_store.Windows.WinVaultKeyring", forbidden,
    )
    view = TrackerWindow(tracker(db))
    qtbot.addWidget(view)
    assert view.tokens.amount.text() == "11"
    assert view.spend.amount.text() == "$0.25"
    assert "1 file refreshed" in view.status.text()
    assert view.refresh.text() == "Refresh"
    path.write_text(f"{HEADER}\n2026-03-02,3,20,5,1.50")
    view.refresh.click()
    view.refresh.click()
    assert view.period.dates()[-1] == date(2026, 3, 2)
    assert view.tokens.amount.text() == "36"
    assert view.requests.amount.text() == "7"
    assert view.spend.amount.text() == "$1.75"


def test_bad_file_shows_warning_retry_and_unlink_keep_history(tmp_path, qtbot):
    db = tmp_path / "usage.db"
    report = tmp_path / "charges.csv"
    report.write_text("date,usd\n2026-03-03,1.2")
    tracker(db).import_file(report, "Anthropic", "Studio")
    report.write_text("date,usd\n2026-03-03,wrong")
    view = TrackerWindow(tracker(db))
    qtbot.addWidget(view)
    view.show()
    assert "failed" in view.status.text()
    assert "charges.csv" in view.status.toolTip()
    assert view.spend.amount.text() == "$1.20"
    report.write_text("date,usd\n2026-03-03,-0.10")
    view.refresh.click()
    assert view.spend.amount.text() == "-$0.10"
    assert not view.status.toolTip()
    view.import_button.click()
    assert view.dialog.unlink.isVisible()
    view.dialog.unlink.click()
    assert not tracker(db).links()
    report.write_text("date,usd\n2026-03-03,99")
    view.refresh.click()
    assert view.spend.amount.text() == "-$0.10"
