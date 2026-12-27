"""Isolated prompt simulations and a separate GET-only reporting transport."""

import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass

import httpx

from keydash.domain import LIVE_MODELS, Failure, Prompt, Secret
from keydash.infrastructure.key_store import permits_reports

DEMO_ORIGIN = "https://demo.invalid"
DEMO_URL = DEMO_ORIGIN + "/v1/test"


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    body: bytes
    location: str | None = None


type Responder = Callable[[str, bool], Reply]


def mock_transport(respond: Responder) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        reply = respond(str(request.url), bool(request.headers.get("X-API-Key")))
        headers = {"location": reply.location} if reply.location else {}
        return httpx.Response(reply.status, content=reply.body, headers=headers)

    return httpx.MockTransport(handle)


def _inject_auth(request: httpx.Request, secret: Secret) -> None:
    value = secret.reveal()
    if secret.provider in ("OpenAI", "OpenRouter"):
        request.headers["Authorization"] = " ".join(("Bearer", value))
    elif secret.provider == "Gemini":
        request.headers["x-goog-api-key"] = value
    else:
        request.headers["X-API-Key"] = value


_REPORT_URLS = {"OpenRouter": "https://openrouter.ai/api/v1/key"}
_MAX_BODY = 1_000_000


class ReportHTTP:
    """One HTTPS report exchange. Never accept caller URLs, bodies or redirects."""

    def __init__(self, transport: httpx.MockTransport | None = None) -> None:
        self._mock = transport

    def read(self, provider: str, secret: Secret) -> Reply | Failure:
        url = _REPORT_URLS.get(provider)
        if not url or not permits_reports(secret, provider):
            return Failure.BLOCKED
        try:
            request = httpx.Request(
                "GET",
                url,
                headers={"Accept": "application/json", "Accept-Encoding": "identity"},
                extensions={"timeout": httpx.Timeout(12, connect=5).as_dict()},
            )
            _inject_auth(request, secret)
            transport = self._mock or httpx.HTTPTransport(trust_env=False, retries=0)
            with transport, closing(transport.handle_request(request)) as response:
                return self._reply(response)
        except (httpx.HTTPError, OSError, ValueError):
            return Failure.UNAVAILABLE

    @staticmethod
    def _reply(response: httpx.Response) -> Reply | Failure:
        if response.is_redirect:
            return Failure.BLOCKED
        if response.status_code != httpx.codes.OK:
            return Reply(response.status_code, b"")
        if response.headers.get("content-encoding", "identity") != "identity":
            return Failure.MALFORMED
        body = bytearray()
        for chunk in response.iter_bytes():
            if len(body) + len(chunk) > _MAX_BODY:
                return Failure.MALFORMED
            body.extend(chunk)
        return Reply(response.status_code, bytes(body))


# Frozen editions cannot construct either prompt simulator.
if not getattr(sys, "frozen", False):

    def _approved(url: httpx.URL, confirmed: frozenset[str]) -> bool:
        if not url.host or url.userinfo or url.fragment:
            return False
        if url.scheme != "https" and (url.scheme, url.host) != ("http", "localhost"):
            return False
        origin = f"{url.scheme}://{url.netloc.decode('ascii')}"
        return origin == DEMO_ORIGIN or origin in confirmed

    class OfflineHTTP:
        def __init__(
            self,
            transport: httpx.MockTransport,
            confirmed: frozenset[str] = frozenset(),
        ) -> None:
            if not isinstance(transport, httpx.MockTransport):
                message = "Only in-memory transports are supported."
                raise TypeError(message)
            self._transport = transport
            self._confirmed = confirmed

        def send(self, url: str, prompt: Prompt, secret: Secret) -> Reply | Failure:
            try:
                endpoint = httpx.URL(url)
                if secret.provider != "Fake" or not _approved(
                    endpoint,
                    self._confirmed,
                ):
                    return Failure.BLOCKED
                request = httpx.Request(
                    "POST",
                    endpoint,
                    json={"model": prompt.model, "prompt": prompt.text},
                )
                _inject_auth(request, secret)
                # A single transport exchange cannot automatically follow a redirect.
                with closing(self._transport.handle_request(request)) as response:
                    if response.is_redirect:
                        return Failure.BLOCKED
                    return Reply(response.status_code, response.read())
            except (httpx.InvalidURL, httpx.HTTPError, OSError):
                return Failure.UNAVAILABLE

    _PROMPTS = {
        "OpenAI": "https://api.openai.com/v1/responses",
        "Anthropic": "https://api.anthropic.com/v1/messages",
        "Gemini": "https://generativelanguage.googleapis.com/v1beta/models/"
        + LIVE_MODELS["Gemini"]
        + ":generateContent",
    }
    _COSTS = {
        "OpenAI": "https://api.openai.com/v1/organization/costs",
        "Anthropic": "https://api.anthropic.com/v1/organizations/analytics/cost",
    }

    class LiveHTTP:
        """Compatibility simulator. Every request needs an injected mock."""

        def __init__(self, transport: httpx.MockTransport | None = None) -> None:
            self._transport = transport

        def exchange(
            self,
            provider: str,
            secret: Secret,
            *,
            payload: dict[str, object] | None = None,
            query: dict[str, str] | None = None,
        ) -> Reply | Failure:
            if not isinstance(self._transport, httpx.MockTransport):
                return Failure.BLOCKED
            billing = query is not None
            catalog = _COSTS if billing else _PROMPTS
            if (
                provider not in catalog
                or secret.provider != provider
                or billing == (payload is not None)
            ):
                return Failure.BLOCKED
            headers = {"User-Agent": "Keydash/0.1.0"}
            if provider == "Anthropic":
                headers["anthropic-version"] = "2026-10-21" if billing else "2023-06-01"
                if billing:
                    headers["anthropic-beta"] = "analytics-usage-cost-2026-08-24"
            try:
                request = httpx.Request(
                    "GET" if billing else "POST",
                    catalog[provider],
                    params=query,
                    json=payload,
                    headers=headers,
                    extensions={"timeout": httpx.Timeout(30, connect=8).as_dict()},
                )
                _inject_auth(request, secret)
                with closing(self._transport.handle_request(request)) as response:
                    if response.is_redirect:
                        return Failure.BLOCKED
                    return Reply(response.status_code, response.read())
            except (httpx.HTTPError, httpx.InvalidURL, ValueError, OSError):
                return Failure.UNAVAILABLE
