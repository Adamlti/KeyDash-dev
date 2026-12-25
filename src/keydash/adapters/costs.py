"""Read organization cost reports independently of local prompt history."""

import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, localcontext

from keydash.adapters.live import failure_for
from keydash.domain import REPORT_DAYS, Failure, Secret
from keydash.infrastructure.http import LiveHTTP

MAX_PAGES = 12
MAX_USD = Decimal("1000000000000")
MAX_SCALE = 24


def _query(provider: str, end: date) -> dict[str, str]:
    stop = datetime.combine(end, time.min, tzinfo=UTC)
    start = stop - timedelta(days=REPORT_DAYS)
    if provider == "OpenAI":
        return {
            "start_time": str(int(start.timestamp())),
            "end_time": str(int(stop.timestamp())),
            "bucket_width": "1d",
            "limit": str(REPORT_DAYS),
        }
    return {
        "starting_at": start.isoformat(),
        "ending_at": stop.isoformat(),
        "time_bucket_width": "1d",
    }


def _usd(currency: str, amount: object) -> Decimal:
    if currency.upper() != "USD" or type(amount) not in (Decimal, str, int):
        raise ValueError
    value = Decimal(str(amount))
    exponent = value.as_tuple().exponent
    if (
        not isinstance(exponent, int)
        or abs(exponent) > MAX_SCALE
        or abs(value) > MAX_USD
    ):
        raise ValueError
    return value


def _bucket(provider: str, row: dict) -> tuple[date, Decimal | None]:
    if provider == "Anthropic":
        stamp = datetime.fromisoformat(row["starting_at"])
        if stamp.utcoffset() != timedelta(0) or stamp.time() != time.min:
            raise ValueError
        cost = row["cost"]
        # The analytics API reports USD cents as decimal strings.
        return stamp.date(), _usd(cost["currency"], cost["amount"]) / 100
    stamp = datetime.fromtimestamp(row["start_time"], UTC)
    results = row["results"]
    if stamp.time() != time.min or not isinstance(results, list):
        raise ValueError
    if not results:
        return stamp.date(), None
    amounts = [item["amount"] for item in results]
    return stamp.date(), sum(
        (_usd(item["currency"], item["value"]) for item in amounts),
        Decimal(0),
    )


def _page(body: bytes, provider: str, end: date) -> tuple[dict[date, Decimal], str]:
    payload = json.loads(body, parse_float=Decimal)
    if not isinstance(payload["data"], list) or type(payload["has_more"]) is not bool:
        raise ValueError
    days: dict[date, Decimal] = {}
    for row in payload["data"]:
        day, value = _bucket(provider, row)
        if not end - timedelta(days=REPORT_DAYS) <= day < end or day in days:
            raise ValueError
        if value is not None:
            days[day] = value
    cursor = payload.get("next_page") if payload["has_more"] else ""
    if not isinstance(cursor, str) or (payload["has_more"] and not cursor):
        raise ValueError
    return days, cursor


class CostReports:
    def __init__(self, http: LiveHTTP) -> None:
        self.http = http

    def fetch(
        self,
        provider: str,
        secret: Secret,
        end: date,
    ) -> dict[date, Decimal] | Failure:
        query = _query(provider, end)
        seen: set[str] = set()
        days: dict[date, Decimal] = {}
        for _ in range(MAX_PAGES):
            reply = self.http.exchange(provider, secret, query=query)
            if isinstance(reply, Failure):
                return reply
            failure = failure_for(reply.status)
            if failure:
                return failure
            try:
                with localcontext() as context:
                    context.prec = 64
                    page, cursor = _page(reply.body, provider, end)
            except (
                KeyError,
                TypeError,
                ValueError,
                AttributeError,
                InvalidOperation,
                OverflowError,
                OSError,
                RecursionError,
            ):
                return Failure.MALFORMED
            if cursor in seen or days.keys() & page.keys():
                return Failure.MALFORMED
            days.update(page)
            if not cursor:
                return days
            seen.add(cursor)
            query["page"] = cursor
        return Failure.MALFORMED
