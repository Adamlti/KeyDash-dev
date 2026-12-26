import json

from keydash.main import tracker
from keydash.presentation.window import TrackerWindow


def test_external_writer_updates_on_timer_restart_refresh_and_unlink(
    tmp_path,
    monkeypatch,
    qtbot,
    vault,
):
    folder = tmp_path / "logs"
    folder.mkdir()
    db = tmp_path / "app.db"
    monkeypatch.setattr(
        "keydash.presentation.apps.QFileDialog.getExistingDirectory",
        lambda *_: str(folder),
    )
    window = TrackerWindow(tracker(db))
    qtbot.addWidget(window)
    window.show()
    assert not window.apps.timer.isActive()
    window.apps.button.click()
    dialog = window.apps.dialog
    dialog.app.setCurrentText("App log")
    dialog.provider.setCurrentText("Gemini")
    dialog.account.setText("Example")
    dialog.choose.click()
    qtbot.waitUntil(lambda: window.apps.job is None)
    assert window.apps.timer.isActive()
    assert window.refresh.text() == "Refresh"

    def write(name):
        (folder / f"{name}.usage.jsonl").write_text(
            json.dumps(
                {
                    "provider": "Gemini",
                    "request_id": name,
                    "timestamp": "2026-03-31T12:30:00Z",
                    "input_tokens": 12,
                    "output_tokens": 4,
                },
            ),
        )

    write("first")
    window.apps.timer.start(100)
    qtbot.waitUntil(lambda: window.tokens.amount.text() == "16")
    window.apps.timer.stop()
    assert window.spend.amount.text() == "Unknown"
    assert window.requests.title.text() == "Usage events"
    window.close()
    write("second")
    view = TrackerWindow(tracker(db))
    qtbot.addWidget(view)
    view.show()
    qtbot.waitUntil(lambda: view.tokens.amount.text() == "32")
    write("third")
    view.refresh.click()
    qtbot.waitUntil(lambda: view.tokens.amount.text() == "48")
    view.apps.button.click()
    view.apps.dialog.stop.click()
    assert not view.apps.timer.isActive()
    write("fourth")
    view.refresh.click()
    assert view.tokens.amount.text() == "48"
    assert not vault.values
