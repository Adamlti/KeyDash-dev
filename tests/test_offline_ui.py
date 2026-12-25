from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QDate

from keydash.application.billing import API
from keydash.application.tracking import Tracker
from keydash.domain import (
    BillingScope,
    DailyCharge,
    InputError,
    KeyId,
    KeyRef,
    LedgerEntry,
    RequestId,
    Usage,
)
from keydash.main import tracker
from keydash.presentation.window import TrackerWindow
from scripts.verify_archive import validate_offline


def test_tracker_imports_without_credentials_or_provider_controls(
    tmp_path,
    qtbot,
    monkeypatch,
    vault,
):
    def no_vault():
        pytest.fail("Unexpected vault access")

    monkeypatch.setattr(
        "keydash.infrastructure.key_store.Windows.WinVaultKeyring", no_vault,
    )
    db = tmp_path / "daily.db"
    view = TrackerWindow(tracker(db))
    qtbot.addWidget(view)
    view.show()
    assert view.empty.isVisible()
    buttons = view.findChildren(type(view.import_button))
    assert {b.text() for b in buttons if b.isVisible()} == {
        "Reload local data",
        "Import CSV",
    }
    report = tmp_path / "daily.csv"
    report.write_text(
        "date,requests,input_tokens,output_tokens,usd\n"
        "2026-03-01,0,0,0,-0.25\n2026-03-03,4,80,60,2.50",
    )
    monkeypatch.setattr(
        "keydash.presentation.window.QFileDialog.getOpenFileName",
        lambda *_: (str(report), ""),
    )
    view.import_button.click()
    dialog = view.dialog
    dialog.provider.setCurrentText("Anthropic")
    dialog.account.setEditText("Sample")
    dialog.choose.click()
    assert view.tokens.amount.text() == "140"
    assert view.requests.amount.text() == "4"
    assert view.spend.amount.text() == "$2.25"
    assert view.tokens.bars.points[-3:] == [(0, 0), None, (80, 60)]
    assert view.spend.bars.points[-3:] == [(-250000, 0), None, (2500000, 0)]
    assert "2 of 14" in view.spend.legend.text()
    view.period.end.setDate(QDate(2026, 2, 28))
    assert view.spend.amount.text() == "Unknown"
    reopened = TrackerWindow(tracker(db))
    qtbot.addWidget(reopened)
    reopened.refresh.click()
    assert reopened.spend.amount.text() == "$2.25"
    assert not vault.values


def test_old_estimates_never_mix_with_saved_or_imported_bills(rig, qtbot, tmp_path):
    key = KeyRef(KeyId("first"), "Sample", "Gemini", "project", "•••0001")
    at = datetime(2026, 3, 9, 1, tzinfo=UTC)
    rig.ledger.register(key)
    rig.ledger.record(LedgerEntry(RequestId("one"), key, "demo", at, Usage(8, 3), 80))
    scope = BillingScope("Gemini", "Sample", API)
    rig.ledger.save_charges(scope, [DailyCharge(at.date(), 9000000, at)])
    service = Tracker(rig.ledger)
    path = tmp_path / "report.csv"
    path.write_text("date,usd\n2026-03-09,3")
    service.import_file(path, "Gemini", "Sample")
    view = TrackerWindow(service)
    qtbot.addWidget(view)
    assert view.spend.amount.text() == "$3.00"
    assert view.tokens.amount.text() == "Unknown"
    view.source.setCurrentIndex(1)
    assert view.spend.amount.text() == "$9.00"
    view.source.setCurrentIndex(2)
    assert view.spend.title.text() == "Estimate"
    assert view.spend.amount.text() == "$0.00008"
    assert view.tokens.bars.dates[-1] == date(2026, 3, 8)
    rig.ledger.record(LedgerEntry(RequestId("two"), key, "demo", at, None, None))
    view.refresh.click()
    assert view.spend.amount.text() == "Unknown"
    assert view.tokens.amount.text() == "Unknown"
    assert view.requests.amount.text() == "2"


def test_tracker_rejects_remote_files_before_open(rig, monkeypatch, tmp_path, sample):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Unexpected file read")

    service = Tracker(rig.ledger)
    monkeypatch.setattr(Path, "open", forbidden)
    with pytest.raises(InputError):
        service.import_file(Path("//example.invalid/reports/bill.csv"), "Gemini", "A")
    with pytest.raises(InputError):
        service.import_file(tmp_path / "sample.csv", "Gemini", sample)


@pytest.mark.parametrize(
    "component",
    [
        "httpx",
        "httpcore._api",
        "keydash.infrastructure.http",
        "keydash.adapters.live",
        "keydash.adapters.costs",
        "keydash.presentation.simulator",
        "keydash.presentation.dialog",
        "keydash.presentation.billing",
        "keydash.application.services",
        "keydash.application.simulation",
    ],
)
def test_package_rejects_network_or_simulation_modules(component):
    with pytest.raises(SystemExit):
        validate_offline(["keydash.application.tracking", component])
