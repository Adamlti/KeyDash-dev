"""Account-wide USD reports. Never mix them with prompt estimates."""

import csv
import re
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from io import StringIO

from keydash.domain import (
    LIVE_MODELS,
    REPORT_DAYS,
    BillingHistory,
    BillingScope,
    CostReader,
    DailyCharge,
    Failure,
    InputError,
    Secret,
)
from keydash.infrastructure.redaction import contains_credential

API = "Provider"
CSV = "CSV"
MAX_LABEL = 40
MAX_IMPORT = 1_000_000
COLUMNS = ["date", "usd"]
FIELD_COUNT = len(COLUMNS)


def to_micros(amount: Decimal) -> int:
    with localcontext() as context:
        context.prec = 64
        return int((amount * 1_000_000).to_integral_value(rounding=ROUND_HALF_EVEN))


def parse_usd(value: str) -> Decimal:
    if not re.fullmatch(r"-?[0-9]{1,12}(?:\.[0-9]{1,12})?", value):
        raise ValueError
    return Decimal(value)


def parse_costs(text: str) -> dict[date, Decimal]:
    if len(text) > MAX_IMPORT:
        raise ValueError
    rows = csv.reader(StringIO(text.lstrip("\ufeff")), strict=True)
    if next(rows, None) != COLUMNS:
        raise ValueError
    parsed: dict[date, Decimal] = {}
    for row in rows:
        if not row:
            continue
        if len(row) != FIELD_COUNT:
            raise ValueError
        day = date.fromisoformat(row[0])
        if day.isoformat() != row[0] or day in parsed:
            raise ValueError
        parsed[day] = parse_usd(row[1])
    if not parsed:
        raise ValueError
    return parsed


class BillingService:
    def __init__(self, history: BillingHistory, reports: CostReader) -> None:
        self._history = history
        self._reports = reports

    def accounts(self, provider: str, source: str) -> list[str]:
        return self._history.accounts(provider, source)

    def charges(self, scope: BillingScope) -> list[DailyCharge]:
        if not scope.account or contains_credential(scope.account):
            return []
        return self._history.charges(scope)

    @staticmethod
    def validate(scope: BillingScope, source: str) -> None:
        if (
            scope.provider not in LIVE_MODELS
            or scope.source != source
            or not scope.account.strip()
            or len(scope.account) > MAX_LABEL
            or contains_credential(scope.account)
        ):
            message = "Choose a provider and a short account label without credentials."
            raise InputError(message)

    def _save(
        self,
        scope: BillingScope,
        amounts: dict[date, Decimal],
        now: datetime,
    ) -> int:
        rows = [DailyCharge(day, to_micros(cost), now) for day, cost in amounts.items()]
        window = None
        if scope.source == API:
            window = (now.date() - timedelta(days=REPORT_DAYS), now.date())
        self._history.save_charges(scope, rows, window)
        return len(rows)

    def import_csv(self, scope: BillingScope, text: str) -> int:
        self.validate(scope, CSV)
        try:
            amounts = parse_costs(text)
        except (ValueError, csv.Error):
            message = "Use date,usd and one USD total per date (YYYY-MM-DD)."
            raise InputError(message) from None
        return self._save(scope, amounts, datetime.now(UTC))

    def sync(self, scope: BillingScope, secret: Secret) -> int | Failure:
        self.validate(scope, API)
        if scope.provider not in ("OpenAI", "Anthropic"):
            return Failure.BLOCKED
        now = datetime.now(UTC)
        result = self._reports.fetch(scope.provider, secret, now.date())
        if isinstance(result, Failure):
            return result
        return self._save(scope, result, now)
