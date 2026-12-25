from datetime import UTC, date, datetime, timedelta

import pytest
from PySide6.QtCore import QDate

from keydash.domain import LedgerEntry, RequestId, Usage
from keydash.infrastructure import key_store
from keydash.infrastructure.http import LiveHTTP, Reply, mock_transport
from keydash.infrastructure.ledger import Ledger
from keydash.main import services
from keydash.presentation.window import Dashboard


@pytest.fixture
def desktop(tmp_path, qtbot):
    def unexpected(*_args):
        pytest.fail("Unexpected live call")

    view = Dashboard(
        *services(tmp_path / "local.db", LiveHTTP(mock_transport(unexpected))),
    )
    qtbot.addWidget(view)
    view.show()
    return view


def test_dashboard_reopens_history_and_changes_key(desktop, secret, tmp_path, qtbot):
    a = desktop.keys.add("A", "Fake", secret)
    desktop.keys.add("B", "Fake", secret)
    path = tmp_path / "local.db"
    store = Ledger(path)
    at = datetime(2026, 4, 10, 12, tzinfo=UTC)
    store.record(LedgerEntry(RequestId("one"), a, "demo", at, Usage(8, 9), 13))
    view = Dashboard(*services(path))
    qtbot.addWidget(view)
    view.show()
    view.nav.button(1).click()
    panel = view.activity
    panel.key.setCurrentIndex(0)
    panel.period.end.setDate(QDate(at.date()))
    panel.period.days.setCurrentIndex(0)
    assert panel.tokens.bars.points[-1] == (8, 9)
    assert panel.tokens.amount.text() == "17"
    assert panel.requests.amount.text() == "1"
    assert not view.grab().isNull()
    store.record(LedgerEntry(RequestId("two"), a, "demo", at, None, None))
    panel.reload()
    assert panel.tokens.amount.text() == "Unknown"
    assert panel.requests.amount.text() == "2"
    panel.key.setCurrentIndex(1)
    panel.period.end.setDate(QDate(at.date()))
    assert panel.requests.amount.text() == "0"


def test_import_chart_shows_credits_and_unknown_days(desktop, tmp_path, monkeypatch):
    desktop.nav.button(2).click()
    panel = desktop.billing
    panel.provider.setCurrentText("Gemini")
    assert panel.credential.isHidden()
    panel.account.setEditText("Studio")
    path = tmp_path / "daily.csv"
    path.write_text("date,usd\n2026-03-01,5.99\n2026-03-03,-0.25", encoding="utf8")
    monkeypatch.setattr(
        "keydash.presentation.billing.QFileDialog.getOpenFileName",
        lambda *_: (str(path), ""),
    )
    panel.fetch.click()
    assert panel.chart.amount.text() == "$5.74"
    assert panel.chart.bars.points[-3:] == [(5_990_000, 0), None, (-250_000, 0)]
    assert "2 of 14" in panel.coverage.text()
    assert not desktop.grab().isNull()
    panel.period.end.setDate(QDate(date(2026, 2, 1)))
    assert panel.chart.amount.text() == "—"
    assert "unknown" in panel.coverage.text()
    panel.provider.setCurrentText("OpenAI")
    assert not panel.account.currentText() and panel.credential.isVisible()


def test_live_prompt_cancellation_is_free(desktop, monkeypatch, sample):
    desktop.add.click()
    dialog = desktop.dialog
    dialog.provider.setCurrentText("Gemini")
    monkeypatch.setattr(key_store, "identify", lambda _: "Gemini")
    dialog.name.setText("Lab")
    dialog.credential.setText(sample)
    dialog.save.click()
    assert dialog.isVisible() and not dialog.credential.text()
    dialog.project.setText("Alpha")
    dialog.credential.setText(sample)
    dialog.save.click()
    assert "Gemini" in desktop.subtitle.text()
    assert desktop.spend.text() == "Unknown"
    monkeypatch.setattr(desktop, "_confirm_live", lambda: False)
    desktop.prompt.setText("hello")
    desktop.send.click()
    assert desktop.send.isEnabled() and desktop.requests.text() == "0"


def test_read_only_billing_refresh(tmp_path, monkeypatch, sample, vault, qtbot):
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    stamp = int(datetime.combine(yesterday, datetime.min.time(), UTC).timestamp())

    def reply(url, _authenticated):
        assert url.startswith("https://api.openai.com/v1/organization/costs?")
        return Reply(
            200,
            b'{"data":[{"start_time":%d,"results":['
            b'{"amount":{"value":2.75,"currency":"usd"}}]}],"has_more":false}' % stamp,
        )

    http = LiveHTTP(mock_transport(reply))
    monkeypatch.setattr(key_store, "identify", lambda _: "OpenAI")
    view = Dashboard(*services(tmp_path / "local.db", http))
    qtbot.addWidget(view)
    view.show()
    view.nav.button(2).click()
    panel = view.billing
    assert panel is not None
    panel.account.setEditText("Main")
    panel.credential.setText(sample)
    panel.fetch.click()
    assert not panel.credential.text()
    qtbot.waitUntil(panel.fetch.isEnabled, timeout=5000)
    assert panel.chart.amount.text() == "$2.75"
    assert not vault.values and not view.keys.keys()
    panel.credential.setText(sample)
    view.nav.button(0).click()
    assert not panel.credential.text()
