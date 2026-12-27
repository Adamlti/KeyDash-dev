"""Opt-in, standard-key reports. Do not probe a provider to discover support."""

import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path
from uuid import uuid4

from keydash.application.billing import MAX_LABEL, to_micros
from keydash.application.exports import decode, record
from keydash.application.tracking import Series, Source, Tracker
from keydash.domain import (
    BillingScope,
    Failure,
    InputError,
    KeyId,
    ReportKey,
    Snapshot,
    StoreError,
)
from keydash.infrastructure.http import ReportHTTP
from keydash.infrastructure.key_store import KeyStore, capture
from keydash.infrastructure.ledger import ReportLedger
from keydash.infrastructure.redaction import contains_credential

ROUTER = "OpenRouter"
GUIDE = {
    "Gemini": (
        "Google doesn't provide usage history, spending or remaining quota "
        "through a regular Gemini key. Check usage in Google AI Studio. "
        "Quotas apply to the whole project."
    ),
    "OpenAI": (
        "OpenAI requires organization reporting access for usage and costs. "
        "A regular API key can't read those reports."
    ),
    "Anthropic": (
        "Anthropic requires reporting access for usage and costs. "
        "A regular Claude API key can't read those reports."
    ),
    ROUTER: (
        "Read spending and the remaining key limit from openrouter.ai. "
        "This report excludes token and request counts. "
        "Keydash stores the key in Windows Credential Manager and checks it "
        "when you connect, at startup and on Refresh. No prompts are sent."
    ),
    "Other provider": (
        "Keydash has no verified reporting connection for this provider yet. "
        "No key is needed. Imports are available only for reports issued by "
        "Gemini, OpenAI or Anthropic."
    ),
}
MISSING = "The provider didn't return daily spending. Previous figures kept."
ERRORS = {
    401: "The provider rejected the key. Check it or disconnect.",
    403: "This key lacks permission to read the report.",
    404: "The provider didn't make this report available.",
    429: "Provider rate limit reached. Try Refresh later.",
}
_LIMIT = Decimal("1000000000000")
_SCALE = 24


def _credits(value: object) -> int | None:
    if value is None:
        return None
    if type(value) not in (int, Decimal):
        raise ValueError
    amount = Decimal(str(value))
    exponent = amount.as_tuple().exponent
    if (
        not isinstance(exponent, int)
        or abs(exponent) > _SCALE
        or not 0 <= amount < _LIMIT
    ):
        raise ValueError
    return to_micros(amount)


class ManagementKeyError(Exception):
    """Management credentials cannot be used for tracking."""


def _parse(body: bytes, day: date) -> Snapshot:
    payload = record(decode(body.decode("utf-8")))
    if "error" in payload:
        raise ValueError
    data = record(payload["data"])
    if data.get("is_management_key") or data.get("is_provisioning_key"):
        raise ManagementKeyError
    daily = _credits(data.get("usage_daily"))
    if daily is None:
        raise InputError(MISSING)
    return Snapshot(
        day,
        daily,
        _credits(data.get("usage_weekly")),
        _credits(data.get("usage_monthly")),
        _credits(data.get("usage")),
        _credits(data.get("limit_remaining")),
    )


def _validate_key(key: ReportKey) -> None:
    if key.provider != ROUTER or not re.fullmatch(r"report-[0-9a-f]{32}", key.id):
        message = "Unsupported connection. No key was sent."
        raise InputError(message)


def source_for(key: ReportKey) -> Source:
    name = f"{key.name}  {key.mask}"
    return Source(BillingScope(key.provider, name, "Key spending"), connection=key.id)


class ConnectedTracker(Tracker):
    def __init__(self, history: ReportLedger, client: ReportHTTP) -> None:
        super().__init__(history)
        self.reports = history
        self._client = client

    def sources(self) -> list[Source]:
        return super().sources() + [source_for(k) for k in self.reports.report_keys()]

    def read(self, source: Source) -> Series:
        if source.connection is None:
            return super().read(source)
        rows = self.reports.snapshots(source.connection)
        return Series({}, {r.day: r.daily for r in rows}, rows[-1] if rows else None)

    def connections(self) -> list[ReportKey]:
        return self.reports.report_keys()

    def add_connection(
        self,
        provider: str,
        label: str,
        read: Callable[[], str],
        clear: Callable[[], None],
    ) -> ReportKey:
        name = label.strip()
        if provider != ROUTER:
            clear()
            raise InputError(GUIDE.get(provider, GUIDE["Other provider"]))
        if not name or len(name) > MAX_LABEL or contains_credential(name):
            clear()
            message = "Enter a short label without credentials."
            raise InputError(message)
        secret = capture(read, clear, provider)
        key = ReportKey(KeyId("report-" + uuid4().hex), provider, name, repr(secret))
        vault = KeyStore()
        # A crash or failed rollback must leave a discoverable, inactive entry.
        self.reports.reserve_report_key(key)
        try:
            with self.reports.reserved_key(key):
                vault.save(key.id, secret)
            self.reports.activate_report_key(key)
        except Exception:
            try:
                vault.remove_if_present(key.id)
            except StoreError:
                message = "Setup failed. Reopen Provider reports and retry key removal."
                raise InputError(message) from None
            self.reports.cancel_reservation(key)
            raise
        return key

    def disconnect(self, key: ReportKey) -> None:
        _validate_key(key)
        self.reports.stop_reports(key)
        KeyStore().remove_if_present(key.id)
        self.reports.confirm_key_removal(key)

    def check(self, key: ReportKey) -> str:
        try:
            return self._check(key)
        except StoreError:
            return "Cannot read Windows Credential Manager. No request sent."
        except ManagementKeyError:
            return self._refuse_management(key)
        except InputError as error:
            return str(error)
        except (ValueError, KeyError, ArithmeticError, TypeError, RecursionError):
            return "Invalid provider report. Previous figures kept."
        except Exception:
            return "Could not refresh this connection. Previous figures kept."

    def _refuse_management(self, key: ReportKey) -> str:
        try:
            self.disconnect(key)
        except Exception:
            return "Management key refused. Check Windows Credential Manager."
        return "Management key disconnected. Use a standard OpenRouter key."

    def _require_active(self, key: ReportKey) -> None:
        if not key.active or key not in self.reports.report_keys():
            message = "Connection changed. Refresh to review."
            raise InputError(message)

    def _check(self, key: ReportKey) -> str:
        _validate_key(key)
        self._require_active(key)
        secret = KeyStore().load(key.id)
        self._require_active(key)
        if repr(secret) != key.mask:
            return "Saved key changed. No request sent."
        before = datetime.now(UTC)
        response = self._client.read(key.provider, secret)
        now = datetime.now(UTC)
        if isinstance(response, Failure):
            return response.value
        if response.status != HTTPStatus.OK:
            return ERRORS.get(response.status, "Report unavailable. Try Refresh later.")
        if before.date() != now.date():
            return "The UTC day changed. Refresh to check today's figures."
        data = _parse(response.body, now.date())
        self.reports.save_snapshot(key, data, now)
        return ""


def connected_tracker(path: Path) -> ConnectedTracker:
    return ConnectedTracker(ReportLedger(path), ReportHTTP())
