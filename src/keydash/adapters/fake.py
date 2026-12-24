"""Synthetic wire format for exercising the offline path."""

import json
from http import HTTPStatus

from keydash.adapters.base import ProviderAdapter
from keydash.domain import Failure, Prompt, PromptResult, Secret, Usage
from keydash.infrastructure.http import DEMO_URL, OfflineHTTP, Reply, mock_transport


def canned(url: str, authenticated: bool) -> Reply:
    if url != DEMO_URL or not authenticated:
        message = "Unexpected demo request"
        raise AssertionError(message)
    return Reply(HTTPStatus.OK, b'{"usage":{"inputs":128,"outputs":32}}')


def _parse(body: bytes) -> PromptResult:
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict):
            return PromptResult(failure=Failure.MALFORMED)
        if payload.get("error") is not None:
            return PromptResult(failure=Failure.UNAVAILABLE)
        usage = payload.get("usage")
        if usage is None:
            return PromptResult()
        counts = Usage(usage["inputs"], usage["outputs"])
    except (KeyError, TypeError, ValueError):
        return PromptResult(failure=Failure.MALFORMED)
    return PromptResult(usage=counts)


class FakeAdapter(ProviderAdapter):
    def __init__(self, http: OfflineHTTP | None = None) -> None:
        self._http = http or OfflineHTTP(mock_transport(canned))

    def test_prompt(self, request: Prompt, secret: Secret) -> PromptResult:
        reply = self._http.send(DEMO_URL, request, secret)
        if isinstance(reply, Failure):
            return PromptResult(failure=reply)
        if reply.status == HTTPStatus.OK:
            return _parse(reply.body)
        categories: dict[int, Failure] = {
            HTTPStatus.UNAUTHORIZED: Failure.INVALID,
            HTTPStatus.TOO_MANY_REQUESTS: Failure.LIMITED,
        }
        category = categories.get(reply.status, Failure.UNAVAILABLE)
        return PromptResult(failure=category)
