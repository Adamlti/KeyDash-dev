"""Log only closed, pre-approved failure categories. Never interpolate user data."""

import logging
import re

from keydash.domain import Failure

_LOG = logging.getLogger("keydash")


_CREDENTIAL = re.compile(r"test-key-not-real-|(?:\bsk-|AIza)[\w-]+|\bBearer\s+", re.I)


def contains_credential(text: str) -> bool:
    return _CREDENTIAL.search(text) is not None


def report(failure: Failure) -> None:
    _LOG.warning("Operation failed (%s)", failure.name)
