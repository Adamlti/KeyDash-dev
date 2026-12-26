"""Read local records and validate complete daily reports before writing."""

import csv
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from io import StringIO
from pathlib import Path

from keydash.application.accounting import PACIFIC, by_day
from keydash.application.billing import (
    API,
    CSV,
    MAX_IMPORT,
    BillingService,
    parse_costs,
    parse_usd,
    to_micros,
)
from keydash.application.collection import APPS, Collector
from keydash.application.exports import provider_report
from keydash.domain import (
    LIVE_MODELS,
    BillingScope,
    DailyCharge,
    InputError,
    KeyId,
    ReportLink,
    Totals,
    TrackingHistory,
    Usage,
)
from keydash.infrastructure.local_files import is_local_file
from keydash.infrastructure.redaction import contains_credential

USAGE_HEADER = ["date", "requests", "input_tokens", "output_tokens"]
COMBINED = [*USAGE_HEADER, "usd"]
LOCAL = "Local history"
MAX_FIELD = 15


@dataclass(frozen=True, slots=True)
class Source:
    scope: BillingScope
    identity: KeyId | None = None


@dataclass(frozen=True, slots=True)
class Series:
    usage: dict[date, Totals]
    charges: dict[date, int]


@dataclass(frozen=True, slots=True)
class RefreshResult:
    checked: int
    failed: tuple[ReportLink, ...]


def _count(text: str) -> int:
    if len(text) > MAX_FIELD or not re.fullmatch("[0-9]+", text):
        raise ValueError
    return int(text)


def _parse(text: str, provider: str) -> Series:
    if len(text) > MAX_IMPORT:
        raise ValueError
    rows = csv.reader(StringIO(text.lstrip("\ufeff")), strict=True)
    header = None if text.lstrip().startswith(("{", "[")) else next(rows, None)
    if header == ["date", "usd"]:
        return Series({}, {d: to_micros(v) for d, v in parse_costs(text).items()})
    if header not in (USAGE_HEADER, COMBINED):
        report = provider_report(text, provider)
        return Series(report.usage, report.amounts())
    usage: dict[date, Totals] = {}
    costs: dict[date, int] = {}
    for row in rows:
        if not row:
            continue
        if len(row) != len(header):
            raise ValueError
        day = date.fromisoformat(row[0])
        if day.isoformat() != row[0] or day in usage:
            raise ValueError
        inputs, outputs = _count(row[2]), _count(row[3])
        usage[day] = Totals(_count(row[1]), Usage(inputs, outputs), None)
        if header == COMBINED:
            costs[day] = to_micros(parse_usd(row[4]))
    if not usage:
        raise ValueError
    return Series(usage, costs)


class Tracker:
    def __init__(self, history: TrackingHistory) -> None:
        self._history = history
        self.collector = Collector(history)

    def sources(self) -> list[Source]:
        sources = []
        for provider in LIVE_MODELS:
            accounts = set(self._history.usage_accounts(provider))
            accounts.update(self._history.accounts(provider, CSV))
            for account in sorted(accounts):
                sources.append(Source(BillingScope(provider, account, CSV)))
            for account in self._history.accounts(provider, API):
                sources.append(Source(BillingScope(provider, account, API)))
        saved = self._history.keys()
        for key in saved:
            scope = BillingScope(key.provider, f"{key.name}  {key.mask}", LOCAL)
            sources.append(Source(scope, key.id))
        sources.extend(Source(folder.scope) for folder in self._history.folders())
        return sources

    def read(self, source: Source) -> Series:
        scope = source.scope
        if scope.source in APPS:
            return Series(self._history.collected(scope), {})
        if source.identity is not None:
            zone = PACIFIC if scope.provider == "Gemini" else UTC
            rows = [r for r in self._history.entries() if r.key.id == source.identity]
            daily = by_day(rows, zone)
            return Series(
                daily,
                {d: v.cost for d, v in daily.items() if v.cost is not None},
            )
        usage = self._history.imported_usage(scope) if scope.source == CSV else {}
        costs = {r.day: r.micros for r in self._history.charges(scope)}
        return Series(usage, costs)

    @staticmethod
    def _load(path: Path, provider: str) -> Series:
        if contains_credential(str(path)):
            message = "Choose a local file with no credentials in its path."
            raise InputError(message)
        try:
            local = is_local_file(path)
        except OSError:
            local = False
        if not local:
            message = "Choose a file saved directly on this device."
            raise InputError(message)
        try:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                return _parse(stream.read(MAX_IMPORT + 1), provider)
        except InputError:
            raise
        except (
            ValueError,
            csv.Error,
            OSError,
            TypeError,
            KeyError,
            ArithmeticError,
            RecursionError,
        ):
            message = (
                "Check the provider, format, dates and values. Nothing was imported."
            )
            raise InputError(message) from None

    def _save(self, link: ReportLink, parsed: Series, *, automatic: bool) -> None:
        if (link.usage and not parsed.usage) or (link.billing and not parsed.charges):
            message = "The file no longer contains the linked columns."
            raise InputError(message)
        now = datetime.now(UTC)
        costs = [DailyCharge(d, v, now) for d, v in parsed.charges.items()]
        self._history.save_report(
            link,
            parsed.usage if link.usage else {},
            costs if link.billing else [],
            automatic=automatic,
        )

    def import_file(self, path: Path, provider: str, account: str) -> Source:
        scope = BillingScope(provider, account.strip(), CSV)
        BillingService.validate(scope, CSV)
        path = path.absolute()
        parsed = self._load(path, provider)
        link = ReportLink(scope, str(path), bool(parsed.usage), bool(parsed.charges))
        self._save(link, parsed, automatic=False)
        return Source(scope)

    def links(self) -> list[ReportLink]:
        return self._history.report_links()

    def unlink(self, scope: BillingScope) -> None:
        BillingService.validate(scope, CSV)
        self._history.unlink(scope)

    def refresh(self) -> RefreshResult:
        links = self.links()
        failed: list[ReportLink] = []
        for link in links:
            try:
                BillingService.validate(link.scope, CSV)
                path = Path(link.path)
                if not path.is_absolute():
                    failed.append(link)
                    continue
                self._save(link, self._load(path, link.scope.provider), automatic=True)
            except Exception:
                # Each file has its own transaction. Keep refreshing other accounts.
                failed.append(link)
        return RefreshResult(len(links), tuple(failed))
