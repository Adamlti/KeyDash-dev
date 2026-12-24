from collections.abc import Iterable, Mapping
from datetime import UTC, date, tzinfo
from zoneinfo import ZoneInfo

from keydash.domain import Anchor, Estimate, History, LedgerEntry, Price, Totals, Usage

PACIFIC = ZoneInfo("America/Los_Angeles")


def totals(entries: Iterable[LedgerEntry]) -> Totals:
    count = inputs = outputs = 0
    spend: int | None = 0
    complete = True
    for entry in entries:
        count += 1
        if entry.usage is None:
            complete = False
        else:
            inputs += entry.usage.inputs
            outputs += entry.usage.outputs
        if entry.cost is None:
            spend = None
        elif spend is not None:
            spend += entry.cost
    return Totals(count, Usage(inputs, outputs) if complete else None, spend)


def by_day(entries: Iterable[LedgerEntry], zone: tzinfo) -> dict[date, Totals]:
    groups: dict[date, list[LedgerEntry]] = {}
    for entry in entries:
        groups.setdefault(entry.at.astimezone(zone).date(), []).append(entry)
    return {day: totals(rows) for day, rows in groups.items()}


class PricingService:
    def __init__(self, rates: Mapping[str, Price]) -> None:
        self._rates = dict(rates)

    def cost(self, model: str, usage: Usage | None) -> int | None:
        rate = self._rates.get(model)
        if rate is None or usage is None:
            return None
        # Dollars per million tokens also gives micro-dollars per token.
        # Work in exact integer ratios to avoid rounding either term before
        # the final half-even conversion, even at low Decimal precision.
        incoming, scale_in = rate.inputs.as_integer_ratio()
        outgoing, scale_out = rate.outputs.as_integer_ratio()
        amount = (
            incoming * usage.inputs * scale_out + outgoing * usage.outputs * scale_in
        )
        scale = scale_in * scale_out
        whole, remainder = divmod(amount, scale)
        double = remainder * 2
        return whole + int(double > scale or (double == scale and whole % 2 == 1))

    @staticmethod
    def estimate(anchor: Anchor, entries: Iterable[LedgerEntry]) -> Estimate:
        start = anchor.at.astimezone(UTC)
        cost = totals(row for row in entries if row.at.astimezone(UTC) >= start).cost
        return Estimate(anchor, None if cost is None else anchor.amount - cost)


class QuotaService:
    def __init__(self, history: History) -> None:
        self._history = history

    def count(self, project: str, day: date) -> int:
        return len(
            {
                row.id
                for row in self._history.entries()
                if row.key.provider == "Gemini"
                and row.key.project == project
                and row.at.astimezone(PACIFIC).date() == day
            },
        )
