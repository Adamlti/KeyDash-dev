"""Build requests only for approved origins. The slice has no live transport."""

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass

import httpx

from keydash.domain import Failure, Prompt, Secret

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
    request.headers["X-API-Key"] = secret.reveal()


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
        self._transport = transport
        self._confirmed = confirmed

    def send(self, url: str, prompt: Prompt, secret: Secret) -> Reply | Failure:
        try:
            endpoint = httpx.URL(url)
            if not _approved(endpoint, self._confirmed):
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
