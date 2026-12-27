"""Standard-key reporting. All exchanges use simulated data and a memory vault."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from keydash.application.connections import ROUTER, ConnectedTracker, source_for
from keydash.domain import Failure, InputError, StoreError
from keydash.infrastructure import key_store
from keydash.infrastructure.http import Reply, ReportHTTP, mock_transport
from keydash.infrastructure.ledger import ReportLedger
from keydash.main import tracker
from keydash.presentation.reports import ReportsWindow
from scripts.verify_archive import validate_offline
from scripts.verify_reports import validate_reports

DAY = datetime.now(UTC).date()
ENDPOINT = "https://openrouter.ai/api/v1/key"
OK = Reply(200, b'{"data":{"usage_daily":0.123456,"usage_weekly":2,"usage":10}}')


@pytest.fixture
def reports(tmp_path, monkeypatch):
    responses: list[Reply] = []
    calls = []

    def answer(url, _auth):
        assert url == "https://openrouter.ai/api/v1/key"
        if not responses:
            pytest.fail("Unexpected request")
        return responses.pop(0)

    transport = mock_transport(answer)
    original = transport.handle_request

    def intercept(request):
        assert request.method == "GET" and not request.content
        assert not request.url.query and request.url.scheme == "https"
        assert len(request.headers.get_list("Authorization")) == 1
        assert request.headers["Authorization"].endswith("test-key-not-real-0001")
        calls.append(str(request.url))
        return original(request)

    monkeypatch.setattr(transport, "handle_request", intercept)
    existing = key_store.identify
    monkeypatch.setattr(
        key_store,
        "identify",
        lambda value: ROUTER if key_store.DEMO.fullmatch(value) else existing(value),
    )
    db = tmp_path / "demo.db"
    return ConnectedTracker(ReportLedger(db), ReportHTTP(transport)), responses, calls


def _add(service, sample, name="Example"):
    field = [sample]
    key = service.add_connection(ROUTER, name, lambda: field[0], field.clear)
    assert not field
    return key


@pytest.mark.parametrize(
    "provider",
    ["Gemini", "OpenAI", "Anthropic", "Other provider"],
)
def test_no_access_shows_explanation_without_asking_for_a_key(
    reports,
    qtbot,
    vault,
    provider,
):
    service, _, calls = reports
    window = ReportsWindow(service)
    qtbot.addWidget(window)
    window.show()
    window.providers.click()
    dialog = window.provider_dialog
    dialog.provider.setCurrentText(provider)
    assert dialog.info.text() and not dialog.secret.isVisible()
    assert dialog.file.isVisible() and dialog.logs.isVisible()
    with pytest.raises(InputError):
        service.add_connection(
            provider,
            "Example",
            lambda: pytest.fail("Read secret"),
            lambda: None,
        )
    if provider == "Gemini":
        assert "Google AI Studio" in dialog.info.text()
        dialog.logs.click()
        assert window.apps.dialog.app.currentText() == "Gemini CLI"
    else:
        dialog.file.click()
        assert window.dialog.isVisible()
        if provider == "Other provider":
            assert not window.dialog.provider.currentText()
            assert not window.dialog.choose.isEnabled()
            window.dialog.provider.setCurrentText("Anthropic")
            assert window.dialog.choose.isEnabled()
        else:
            assert window.dialog.provider.currentText() == provider
    assert not calls and not service.connections() and not vault.values


def test_read_only_spending_startup_refresh_disconnect_and_offline_isolation(
    reports,
    sample,
    vault,
    qtbot,
    tmp_path,
):
    service, responses, calls = reports
    responses.append(OK)
    window = ReportsWindow(service)
    qtbot.addWidget(window)
    window.show()
    window.providers.click()
    dialog = window.provider_dialog
    dialog.provider.setCurrentText(ROUTER)
    dialog.name.setText("Example")
    dialog.secret.setText(sample)
    dialog.save.click()
    qtbot.waitUntil(lambda: window.job is None)
    (key,) = service.connections()
    assert key.mask == "•••0001"
    assert len(calls) == 1 and len(vault.values) == 1
    assert window.spend.bars.points[-1] == (123456, 0)
    assert "Unknown" in window.spend.legend.text()
    assert not window.requests.isVisible() and not window.tokens.isVisible()
    assert sample.encode() not in (tmp_path / "demo.db").read_bytes()
    assert not tracker(tmp_path / "demo.db").sources()
    responses.append(Reply(200, b'{"data":{"usage_daily":1.25}}'))
    reopened = ReportsWindow(service)
    qtbot.addWidget(reopened)
    reopened.show()
    qtbot.waitUntil(lambda: reopened.job is None)
    assert service.read(source_for(key)).charges == {DAY: 1_250_000}
    responses.append(Reply(200, b'{"data":{"usage_daily":0}}'))
    reopened.refresh.click()
    qtbot.waitUntil(lambda: reopened.job is None)
    assert reopened.spend.bars.points[-1] == (0, 0)
    assert calls == [ENDPOINT] * 3
    reopened.providers.click()
    reopened.provider_dialog.stop.click()
    assert not vault.values
    assert not service.connections()[0].active
    reopened.refresh.click()
    assert reopened.job is None and calls == [ENDPOINT] * 3
    assert service.read(source_for(key)).charges == {DAY: 0}


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (Reply(302, b"", "https://wrong.invalid"), "blocked"),
        (Reply(401, b"test-key-not-real-0001"), "rejected"),
        (Reply(403, b"{}"), "permission"),
        (Reply(404, b""), "available"),
        (Reply(429, b""), "limit"),
        (Reply(503, b"{}"), "unavailable"),
        (Reply(200, b'{"data":{}}'), "daily spending"),
        (Reply(200, b'{"data":{"usage_daily":null}}'), "daily spending"),
        (Reply(200, b'{"data":{"usage_daily":true}}'), "Invalid"),
        (Reply(200, b'{"data":{"usage_daily":1,"usage_daily":2}}'), "Invalid"),
        (Reply(200, b'{"data":{"usage_daily":-1}}'), "Invalid"),
        (Reply(200, b'{"data":{"usage_daily":1e60}}'), "Invalid"),
        (Reply(200, b"?" * 1_000_001), "unreadable"),
    ],
)
def test_failed_read_keeps_last_snapshot_and_never_follows_redirects(
    reports,
    sample,
    caplog,
    reply,
    message,
):
    service, responses, calls = reports
    key = _add(service, sample)
    responses.extend([OK, reply])
    assert not service.check(key)
    current = service.connections()[0]
    result = service.check(current)
    assert message in result
    assert calls == [ENDPOINT] * 2
    assert service.connections() == [current]
    assert sample not in result + caplog.text
    assert service.read(source_for(key)).charges == {DAY: 123456}


def test_no_permission_to_save_or_load_means_no_dispatch(reports, sample, vault):
    service, _, calls = reports
    vault.fail = "save"
    with pytest.raises(StoreError):
        _add(service, sample)
    assert not service.connections() and not vault.values
    vault.fail = None
    key = _add(service, sample)
    with pytest.raises(InputError):
        _add(service, sample)
    assert len(vault.values) == 1
    vault.fail = "load"
    assert "No request sent" in service.check(key)
    vault.fail = "delete"
    with pytest.raises(StoreError):
        service.disconnect(key)
    pending = service.connections()[0]
    assert not pending.active and pending.removal_pending
    assert service.check(key) and not calls
    vault.fail = None
    service.disconnect(pending)
    assert not service.connections()[0].removal_pending and not vault.values


def test_storage_failure_does_not_look_like_empty_history(
    reports,
    sample,
    qtbot,
    monkeypatch,
):
    service, _, calls = reports
    service.disconnect(_add(service, sample))
    window = ReportsWindow(service)
    qtbot.addWidget(window)
    assert window.message.text() == "No spending report saved yet."

    def fail(_identity):
        raise OSError

    monkeypatch.setattr(service.reports, "snapshots", fail)
    window.select()
    assert "Cannot read this history" in window.message.text()
    assert not calls


def test_duplicate_is_rejected_before_vault_write_even_if_delete_fails(
    reports,
    sample,
    vault,
):
    service, _, calls = reports
    key = _add(service, sample)
    original = dict(vault.values)
    vault.fail = "delete"
    with pytest.raises(InputError, match="already in use"):
        _add(service, sample, "example")
    assert vault.values == original
    assert service.connections() == [key]
    assert not calls


def test_activation_and_cleanup_failure_leave_recoverable_inactive_key(
    reports,
    sample,
    vault,
    monkeypatch,
    tmp_path,
    qtbot,
):
    service, _, calls = reports

    def fail(_key):
        raise OSError

    monkeypatch.setattr(service.reports, "activate_report_key", fail)
    vault.fail = "delete"
    with pytest.raises(InputError, match="retry key removal"):
        _add(service, sample)
    reopened = ConnectedTracker(ReportLedger(tmp_path / "demo.db"), service._client)
    (pending,) = reopened.connections()
    assert not pending.active and pending.removal_pending and vault.values
    window = ReportsWindow(reopened)
    qtbot.addWidget(window)
    assert window.job is None
    window.providers.click()
    assert "Retry removal" in window.provider_dialog.saved.currentText()
    vault.fail = None
    window.provider_dialog.stop.click()
    assert not vault.values and not calls
    assert not reopened.connections()[0].removal_pending


def test_cancelled_reservation_cannot_write_a_hidden_credential(
    reports,
    sample,
    monkeypatch,
    tmp_path,
    vault,
):
    service, _, calls = reports
    other = ConnectedTracker(ReportLedger(tmp_path / "demo.db"), service._client)
    reserve = service.reports.reserve_report_key

    def cancel_before_save(key):
        reserve(key)
        other.disconnect(other.connections()[0])
        vault.fail = "delete"

    monkeypatch.setattr(service.reports, "reserve_report_key", cancel_before_save)
    with pytest.raises(InputError, match="cancelled"):
        _add(service, sample)
    assert not calls and not vault.values and not other.connections()


def test_unsupported_or_mismatched_keys_cannot_be_sent(reports, sample, monkeypatch):
    secret = key_store.capture(lambda: sample, lambda: None, ROUTER)
    monkeypatch.setattr(secret, "provider", "Fake")
    service, _, calls = reports
    key = _add(service, sample)
    assert service.check(replace(key, provider="Gemini"))
    assert service._client.read("OpenAI", secret) is Failure.BLOCKED
    assert service._client.read(ROUTER, secret) is Failure.BLOCKED
    assert not calls


def test_management_key_refused_and_disconnected(reports, sample, vault):
    service, responses, calls = reports
    key = _add(service, sample)
    responses.append(Reply(200, b'{"data":{"is_management_key":true,"usage_daily":1}}'))
    assert "disconnected" in service.check(key)
    assert service.check(key) != ""
    assert not service.connections()[0].active and not vault.values
    assert not service.read(source_for(key)).charges
    assert len(calls) == 1


def test_delayed_response_cannot_restore_disconnected_key(
    reports,
    sample,
    monkeypatch,
):
    service, responses, _ = reports
    key = _add(service, sample)
    responses.append(OK)
    read = service._client.read

    def delayed(*args):
        result = read(*args)
        service.disconnect(key)
        return result

    monkeypatch.setattr(service._client, "read", delayed)
    assert "changed" in service.check(key)
    assert not service.read(source_for(key)).charges


@pytest.mark.parametrize(
    "name",
    ["keydash.application.connections", "keydash.presentation.reports"],
)
def test_offline_archive_rejects_report_components(name):
    with pytest.raises(SystemExit):
        validate_offline([name])


def test_report_archive_still_rejects_model_adapters():
    modules = [
        "httpx",
        "httpcore",
        "keydash.application.connections",
        "keydash.presentation.reports",
        "keydash.infrastructure.http",
    ]
    validate_reports(modules)
    for module in ["keydash.adapters.live", "keydash.presentation.simulator"]:
        with pytest.raises(SystemExit):
            validate_reports([*modules, module])
