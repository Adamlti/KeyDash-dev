"""Exercise live request shapes at the mock boundary with demo secrets only."""

import json

import pytest

from keydash.domain import LIVE_MODELS, Card, Failure, InputError, Usage
from keydash.infrastructure import key_store
from keydash.infrastructure.http import LiveHTTP, Reply, mock_transport
from keydash.infrastructure.ledger import Ledger
from keydash.main import services


def live_key(keys, provider, sample, monkeypatch):
    # Use the existing synthetic format in the fake vault for every provider.
    monkeypatch.setattr(key_store, "identify", lambda _value: provider)
    secret = keys.capture(lambda: sample, lambda: None, provider)
    return keys.add("Research", provider, secret, "alpha")


def stub(monkeypatch, expected, body, status=200):
    seen = []

    def reply(url, _authenticated):
        assert url == expected
        return Reply(status, json.dumps(body).encode())

    transport = mock_transport(reply)
    original = transport.handle_request

    def handle(request):
        seen.append(request)
        return original(request)

    monkeypatch.setattr(transport, "handle_request", handle)
    return LiveHTTP(transport), seen


@pytest.mark.parametrize(
    ("provider", "url", "header", "body"),
    [
        (
            "OpenAI", "https://api.openai.com/v1/responses", "Authorization",
            {"usage": {"input_tokens": 17, "output_tokens": 9}},
        ),
        (
            "Anthropic", "https://api.anthropic.com/v1/messages", "x-api-key",
            {"usage": {
                "input_tokens": 12, "cache_creation_input_tokens": 2,
                "cache_read_input_tokens": 3, "output_tokens": 9,
            }},
        ),
        (
            "Gemini", "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-3.1-flash-lite:generateContent", "x-goog-api-key",
            {"usageMetadata": {
                "promptTokenCount": 17, "candidatesTokenCount": 6,
                "thoughtsTokenCount": 3, "totalTokenCount": 26,
            }},
        ),
    ],
)
def test_provider_dispatch(tmp_path, monkeypatch, provider, url, header, body):
    sample = "test-key-not-real-0001"
    http, seen = stub(monkeypatch, url, body)
    path = tmp_path / "history.db"
    keys, usage = services(path, http)
    key = live_key(keys, provider, sample, monkeypatch)
    text = "private prompt"
    with pytest.raises(InputError):
        usage.test_prompt(key.id, text)
    with pytest.raises(InputError):
        usage.test_prompt(key.id, text, confirmed="Wrong")
    assert not seen
    result = usage.test_prompt(key.id, text, confirmed=provider)
    assert isinstance(result, Card)
    assert result.totals.usage == Usage(17, 9)
    assert result.totals.cost is None
    (request,) = seen
    assert request.method == "POST" and text.encode() in request.content
    assert request.headers[header].endswith(sample)
    expected = " ".join(("Bearer", sample)) if provider == "OpenAI" else sample
    matches = request.headers.get_list(header) == [expected]
    assert matches
    payload = json.loads(request.content)
    limit = 256
    if provider == "OpenAI":
        assert payload["store"] is False
        assert payload["max_output_tokens"] == limit
    elif provider == "Anthropic":
        assert payload["max_tokens"] == limit
    else:
        assert payload["generationConfig"]["maxOutputTokens"] == limit
    assert sample not in str(request.url) and sample.encode() not in request.content
    assert sample.encode() not in path.read_bytes()
    assert text.encode() not in path.read_bytes()
    (row,) = Ledger(path).entries()
    assert row.key == key and row.model == LIVE_MODELS[provider]


@pytest.mark.parametrize(
    ("code", "expected"),
    [(401, Failure.INVALID), (403, Failure.DENIED), (429, Failure.LIMITED),
     (307, Failure.BLOCKED), (503, Failure.UNAVAILABLE)],
)
def test_live_failures(tmp_path, monkeypatch, sample, caplog, code, expected):
    url = "https://api.openai.com/v1/responses"
    http, seen = stub(monkeypatch, url, {"error": sample}, code)
    path = tmp_path / "history.db"
    keys, usage = services(path, http)
    key = live_key(keys, "OpenAI", sample, monkeypatch)
    assert usage.test_prompt(key.id, "hi", confirmed="OpenAI") == expected
    assert len(seen) == 1
    assert sample not in caplog.text and not Ledger(path).entries()


def test_capture_clears_invalid_live_input(sample):
    field = [sample]
    with pytest.raises(InputError):
        key_store.capture(lambda: field[0], field.clear, "OpenAI")
    assert not field


def test_demo_never_leaves_offline_transport(secret):
    def unexpected(*_args):
        pytest.fail("dispatched demo key to a live endpoint")

    http = LiveHTTP(mock_transport(unexpected))
    assert http.exchange("OpenAI", secret, payload={}) == Failure.BLOCKED


def test_privileged_credentials_cannot_be_saved_as_prompt_keys(
    rig, vault, monkeypatch, secret,
):
    monkeypatch.setattr(key_store, "ADMIN_KEY", key_store.DEMO)
    with pytest.raises(InputError, match="Billing"):
        rig.keys.add("Test", "Fake", secret)
    assert not vault.values and not rig.keys.keys()


def test_provider_mismatch_is_blocked_before_dispatch(monkeypatch, sample):
    def unexpected(*_args):
        pytest.fail("Credential routed to a different provider")

    monkeypatch.setattr(key_store, "identify", lambda _: "Anthropic")
    key = key_store.capture(lambda: sample, lambda: None, "Anthropic")
    http = LiveHTTP(mock_transport(unexpected))
    assert http.exchange("OpenAI", key, query={}) == Failure.BLOCKED
    assert http.exchange("Gemini", key, payload={}) == Failure.BLOCKED
