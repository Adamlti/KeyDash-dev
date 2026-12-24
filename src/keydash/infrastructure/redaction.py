"""Log only closed, pre-approved failure categories. Never interpolate user data."""

import logging

from keydash.domain import Failure

_LOG = logging.getLogger("keydash")


def report(failure: Failure) -> None:
    _LOG.warning("Operation failed (%s)", failure.name)
