"""Log only closed, pre-approved failure categories. Never interpolate user data."""

import logging
import re

from keydash.domain import Failure

_LOG = logging.getLogger("keydash")


_CREDENTIAL = re.compile(
    r"test-key-not-real-|(?:sk-|AIza|AQ\.)[\w.-]+|\bBearer\s+", re.I,
)
ADMIN_KEY = re.compile(r"sk-(?:ant-)?admin")
KEY_FORMATS = {
    "Anthropic": re.compile(r"sk-ant-[\w-]{16,}", re.ASCII),
    "OpenAI": re.compile(r"sk-(?!ant-)[\w-]{16,}", re.ASCII),
    "Gemini": re.compile(r"(?:AIza|AQ\.)[\w.-]{16,}", re.ASCII),
}


def contains_credential(text: str) -> bool:
    return _CREDENTIAL.search(text) is not None


def report(failure: Failure) -> None:
    _LOG.warning("Operation failed (%s)", failure.name)
