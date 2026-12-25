"""Provider-specific wire formats for single-turn, text-only tests."""

import json
from http import HTTPStatus

from keydash.adapters.base import ProviderAdapter
from keydash.domain import LIVE_MODELS, Failure, Prompt, PromptResult, Secret, Usage
from keydash.infrastructure.http import LiveHTTP, Reply

OUTPUT_LIMIT = 256


def failure_for(status: int) -> Failure | None:
    if status == HTTPStatus.OK:
        return None
    failures: dict[int, Failure] = {
        HTTPStatus.UNAUTHORIZED: Failure.INVALID,
        HTTPStatus.FORBIDDEN: Failure.DENIED,
        HTTPStatus.TOO_MANY_REQUESTS: Failure.LIMITED,
    }
    return failures.get(status, Failure.UNAVAILABLE)


def _body(provider: str, prompt: Prompt) -> dict[str, object]:
    if provider == "OpenAI":
        return {
            "model": prompt.model, "input": prompt.text, "store": False,
            "max_output_tokens": OUTPUT_LIMIT,
        }
    if provider == "Gemini":
        return {
            "contents": [{"parts": [{"text": prompt.text}]}],
            "generationConfig": {"maxOutputTokens": OUTPUT_LIMIT},
        }
    return {
        "model": prompt.model,
        "messages": [{"role": "user", "content": prompt.text}],
        "max_tokens": OUTPUT_LIMIT,
    }


def _number(value: object) -> int:
    if type(value) is not int or value < 0:
        message = "Malformed token count"
        raise ValueError(message)
    return value


def _usage(provider: str, data: dict) -> Usage | None:
    counts = data.get("usageMetadata" if provider == "Gemini" else "usage")
    if counts is None:
        return None
    if provider == "Gemini":
        inputs = _number(counts["promptTokenCount"])
        return Usage(inputs, _number(counts["totalTokenCount"]) - inputs)
    inputs = _number(counts["input_tokens"])
    if provider == "Anthropic":
        inputs += _number(counts.get("cache_read_input_tokens", 0))
        inputs += _number(counts.get("cache_creation_input_tokens", 0))
    return Usage(inputs, _number(counts["output_tokens"]))


def _parse(provider: str, reply: Reply) -> PromptResult:
    failure = failure_for(reply.status)
    if failure:
        return PromptResult(failure=failure)
    try:
        data = json.loads(reply.body)
        if not isinstance(data, dict):
            return PromptResult(failure=Failure.MALFORMED)
        if data.get("error") is not None or data.get("status") == "failed":
            return PromptResult(failure=Failure.UNAVAILABLE)
        return PromptResult(usage=_usage(provider, data))
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return PromptResult(failure=Failure.MALFORMED)


class LiveAdapter(ProviderAdapter):
    def __init__(self, provider: str, http: LiveHTTP) -> None:
        self.provider = provider
        self.http = http

    def test_prompt(self, request: Prompt, secret: Secret) -> PromptResult:
        if LIVE_MODELS.get(self.provider) != request.model:
            return PromptResult(failure=Failure.BLOCKED)
        result = self.http.exchange(
            self.provider, secret, payload=_body(self.provider, request),
        )
        if isinstance(result, Failure):
            return PromptResult(failure=result)
        return _parse(self.provider, result)
