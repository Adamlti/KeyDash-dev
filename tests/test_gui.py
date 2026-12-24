"""Exercise the real widgets, worker and ledger with synthetic inputs."""

import traceback
from threading import Event

import pytest
from PySide6.QtCore import QObject, QTimer

from keydash.adapters.fake import canned
from keydash.domain import Failure, StoreError
from keydash.infrastructure.http import Reply
from keydash.presentation.window import Dashboard


@pytest.fixture
def window(qtbot, rig):
    dashboard = Dashboard(rig.keys, rig.usage)
    qtbot.addWidget(dashboard)
    dashboard.show()
    return dashboard


def add_key(window, sample, name="Research sandbox"):
    window.add.click()
    dialog = window.dialog
    dialog.name.setText(name)
    dialog.credential.setText(sample)
    dialog.save.click()
    assert not dialog.isVisible()
    assert not dialog.credential.text()
    assert window.panel.isVisible()


def run_prompt(window, qtbot):
    window.prompt.setText("Describe an eclipse.")
    window.send.click()
    qtbot.waitUntil(window.send.isEnabled, timeout=5000)


def rendered_text(window):
    return "\n".join(
        str(child.property("text"))
        for child in window.findChildren(QObject)
        if child.isWidgetType()
    )


def test_window_opens_offscreen(window, qapp):
    assert qapp.platformName() == "offscreen"
    assert window.isVisible() and window.empty.isVisible()
    assert not window.panel.isVisible()
    assert window.add.isEnabled()


def test_add_dialog_validates(window, rig, sample, vault):
    window.add.click()
    dialog = window.dialog
    for name, value in [("   ", sample), ("Demo", ""), ("Demo", "invalid")]:
        dialog.name.setText(name)
        dialog.credential.setText(value)
        dialog.save.click()
        assert dialog.isVisible() and dialog.error.text()
        assert not dialog.credential.text()
        assert not rig.keys.keys() and not vault.values
    dialog.name.setText(sample)
    dialog.credential.setText(sample)
    dialog.save.click()
    assert not rig.keys.keys() and not vault.values
    dialog.credential.setText(sample)
    dialog.reject()
    assert not dialog.credential.text()


def test_card_shows_mask_and_exact_spend(window, rig, qtbot, sample):
    add_key(window, sample)
    assert sample not in rendered_text(window)
    window.send.click()
    assert not rig.calls
    window.prompt.setText(sample)
    window.send.click()
    assert not rig.calls and not window.prompt.text()
    run_prompt(window, qtbot)
    assert "Test complete" in window.status.text()
    assert window.name.text() == "Research sandbox"
    assert window.key_mask.text() == "•••0001"
    assert window.requests.text() == "1"
    assert window.inputs.text() == "128"
    assert window.outputs.text() == "32"
    assert window.spend.text() == "$0.000320"
    assert sample not in rendered_text(window)
    assert len(rig.ledger.entries()) == 1
    add_key(window, "test-key-not-real-0002", "Other")
    assert not window.prompt.text()
    assert window.spend.text() == "$0.000000"
    window.selector.setCurrentIndex(0)
    assert window.spend.text() == "$0.000320"
    assert sample not in rendered_text(window)


def test_card_shows_unknown_instead_of_zero(window, rig, qtbot, sample):
    rig.respond = lambda *_: Reply(200, b"{}")
    add_key(window, sample)
    run_prompt(window, qtbot)
    assert window.requests.text() == "1"
    assert window.inputs.text() == window.outputs.text() == "Unknown"
    assert window.spend.text() == "Unknown"


def test_failed_switch_clears_card(window, rig, qtbot, sample, monkeypatch):
    add_key(window, sample)
    add_key(window, "test-key-not-real-0002", "Other")
    run_prompt(window, qtbot)
    assert window.spend.text() == "$0.000320"

    def fail_read():
        raise OSError(sample)

    with monkeypatch.context() as patch:
        patch.setattr(rig.ledger, "entries", fail_read)
        window.selector.setCurrentIndex(0)
        assert window.name.text() == "Totals unavailable"
        assert not window.key_mask.text() and not window.prompt.text()
        assert window.requests.text() == window.spend.text() == "—"
        assert window.inputs.text() == window.outputs.text() == "—"
        assert not window.send.isEnabled() and not window.prompt.isEnabled()
        assert window.refresh.isVisible()
        assert "Could not load" in window.status.text()
        assert sample not in rendered_text(window)
        window.send.click()
        window.refresh.click()
        assert not window.send.isEnabled()
    window.refresh.click()
    assert window.name.text() == "Research sandbox"
    assert window.key_mask.text() == "•••0001"
    assert window.requests.text() == "0" and window.spend.text() == "$0.000000"
    assert window.send.isEnabled() and window.prompt.isEnabled()
    assert len(rig.calls) == len(rig.ledger.entries()) == 1


def test_refresh_does_not_resend(window, rig, qtbot, sample, monkeypatch):
    add_key(window, sample)

    def fail_read():
        raise OSError(sample)

    with monkeypatch.context() as patch:
        patch.setattr(rig.ledger, "entries", fail_read)
        window.prompt.setText("Run once")
        window.send.click()
        qtbot.waitUntil(window.refresh.isVisible, timeout=5000)
        assert "Test recorded" in window.status.text()
        assert window.spend.text() == "—" and not window.prompt.text()
        assert not window.send.isEnabled() and not window.prompt.isEnabled()
        window.send.click()
        window.refresh.click()
        assert "Test recorded" in window.status.text()
        assert sample not in rendered_text(window)
    window.refresh.click()
    assert window.send.isEnabled() and not window.refresh.isVisible()
    assert not window.prompt.text() and not window.status.text()
    assert window.requests.text() == "1" and window.spend.text() == "$0.000320"
    assert len(rig.calls) == len(rig.ledger.entries()) == 1


def test_write_failure_never_claims_success(window, rig, qtbot, sample, monkeypatch):
    add_key(window, sample)

    def fail_write(_entry):
        raise OSError(sample)

    monkeypatch.setattr(rig.ledger, "record", fail_write)
    run_prompt(window, qtbot)
    assert window.status.text() == Failure.LOCAL.value
    assert not window.refresh.isVisible() and not rig.ledger.entries()
    assert sample not in rendered_text(window)


def test_canary_absent_from_logs_tracebacks_and_ui(
    window,
    rig,
    vault,
    sample,
    caplog,
    qtbot,
):
    add_key(window, sample)
    rig.respond = lambda *_: Reply(401, sample.encode())
    run_prompt(window, qtbot)
    assert window.status.text() == Failure.INVALID.value
    assert "INVALID" in caplog.text
    assert sample not in rendered_text(window)
    vault.fail = "load"
    run_prompt(window, qtbot)
    assert window.status.text() == Failure.STORAGE.value
    with pytest.raises(StoreError) as error:
        rig.store.load(rig.keys.keys()[0].id)
    trace = "".join(traceback.format_exception(error.value))
    assert sample not in trace + caplog.text + rendered_text(window)
    assert not rig.ledger.entries()
    assert len(rig.calls) == 1


def test_slow_transport_preserves_ui_heartbeat(window, rig, sample, qtbot):
    entered = Event()
    release = Event()
    heartbeat = Event()

    def delayed(url, authenticated):
        entered.set()
        if not release.wait(timeout=3):
            return Reply(503, b"")
        return canned(url, authenticated)

    rig.respond = delayed
    add_key(window, sample)
    window.prompt.setText("Slow demo")
    window.send.click()
    try:
        qtbot.waitUntil(entered.is_set, timeout=2000)
        QTimer.singleShot(20, heartbeat.set)
        qtbot.waitUntil(heartbeat.is_set, timeout=1000)
        assert not window.send.isEnabled()
        assert not rig.ledger.entries()
    finally:
        release.set()
    qtbot.waitUntil(window.send.isEnabled, timeout=5000)
    assert window.requests.text() == "1"
