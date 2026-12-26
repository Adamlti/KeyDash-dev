"""Offline provider exports. Validate complete rows before rounding daily USD."""

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, localcontext
from io import StringIO
from typing import cast

from keydash.application.accounting import PACIFIC
from keydash.application.billing import parse_usd, to_micros
from keydash.domain import Totals, Usage

type Record = dict[str, object]
MAX_SCALE = 24
LIMIT = 2**63 - 1


def record(value: object) -> Record:
    if not isinstance(value, dict):
        raise TypeError
    return cast("Record", value)


def items(value: object) -> list[Record]:
    if not isinstance(value, list):
        raise TypeError
    return [record(x) for x in cast("list[object]", value)]


def _unique(pairs: list[tuple[str, object]]) -> Record:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def decode(text: str) -> object:
    value: object = json.loads(text, parse_float=Decimal, object_pairs_hook=_unique)
    return value


def count(value: object) -> int:
    if type(value) is int and 0 <= value <= LIMIT:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,15}", value):
        return int(value)
    raise ValueError


def instant(value: object) -> datetime:
    if isinstance(value, int):
        return datetime.fromtimestamp(count(value), UTC)
    if not isinstance(value, str):
        raise TypeError
    stamp = datetime.fromisoformat(
        value.removesuffix(" UTC") + ("Z" if value.endswith(" UTC") else ""),
    )
    if stamp.utcoffset() is None:
        raise ValueError
    return stamp.astimezone(UTC)


def _daily(value: object) -> date:
    if isinstance(value, str):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
        if value.isdecimal():
            value = count(value)
    stamp = instant(value)
    if stamp.time() != time.min:
        raise ValueError
    return stamp.date()


def _usd(currency: object, value: object) -> Decimal:
    if str(currency).upper() != "USD":
        raise ValueError
    if isinstance(value, Decimal):
        exponent = value.as_tuple().exponent
        if not isinstance(exponent, int) or abs(exponent) > MAX_SCALE:
            raise ValueError
        if abs(value) >= Decimal("1e12"):
            raise ValueError
        return value
    return parse_usd(str(value))


@dataclass
class Report:
    usage: dict[date, Totals] = field(default_factory=dict)
    costs: dict[date, Decimal] = field(default_factory=dict)

    def add(self, day: date, requests: object, inputs: object, outputs: object) -> None:
        old = self.usage.get(day, Totals(0, Usage(0, 0), None))
        previous = old.usage or Usage(0, 0)
        self.usage[day] = Totals(
            count(old.requests + (count(requests) if requests is not None else 0)),
            Usage(
                count(previous.inputs + count(inputs)),
                count(previous.outputs + count(outputs)),
            ),
            None,
            old.requests_known and requests is not None,
        )

    def charge(self, day: date, value: Decimal) -> None:
        self.costs[day] = self.costs.get(day, Decimal(0)) + value

    def amounts(self) -> dict[date, int]:
        result = {day: to_micros(v) for day, v in self.costs.items()}
        if not (result or self.usage) or any(abs(v) > LIMIT for v in result.values()):
            raise ValueError
        return result


def _openai(out: Report, day: date, row: Record) -> None:
    if "amount" in row:
        amount = record(row["amount"])
        out.charge(day, _usd(amount["currency"], amount["value"]))
    elif "amount_value" in row:
        out.charge(day, _usd(row["amount_currency"], row["amount_value"]))
    else:
        out.add(
            day,
            count(row["num_model_requests"]),
            row["input_tokens"],
            row["output_tokens"],
        )


def _anthropic(out: Report, day: date, row: Record) -> None:
    if "amount" in row:
        out.charge(day, _usd(row["currency"], row["amount"]) / 100)
        return
    if "uncached_input_tokens" in row:
        cache = record(row["cache_creation"])
        created = count(cache["ephemeral_5m_input_tokens"]) + count(
            cache["ephemeral_1h_input_tokens"],
        )
        inputs = count(row["uncached_input_tokens"]) + created
    else:
        inputs = count(row["input_tokens"]) + count(row["cache_creation_input_tokens"])
    out.add(
        day,
        row.get("requests"),
        inputs + count(row["cache_read_input_tokens"]),
        row["output_tokens"],
    )
    if "cost_usd" in row:
        out.charge(day, _usd("USD", row["cost_usd"]))


def _google(out: Report, row: Record) -> None:
    service = record(row["service"])["description"]
    if service not in ("Gemini API", "Generative Language API"):
        raise ValueError
    day = instant(row["usage_start_time"]).astimezone(PACIFIC).date()
    cost = _usd(row["currency"], row["cost"])
    for credit in items(row["credits"]):
        cost += _usd(row["currency"], credit["amount"])
    out.charge(day, cost)


def _buckets(out: Report, obj: Record, provider: str) -> None:
    if obj.get("has_more") is not False or obj.get("next_page"):
        raise ValueError
    for bucket in items(obj["data"]):
        if provider == "OpenAI":
            day = _daily(bucket["start_time"])
            end = _daily(bucket["end_time"])
            for row in items(bucket["results"]):
                _openai(out, day, row)
        else:
            day = _daily(bucket["starting_at"])
            end = _daily(bucket["ending_at"])
            if "results" in bucket:
                for row in items(bucket["results"]):
                    _anthropic(out, day, row)
            else:
                _anthropic(out, day, record(bucket.get("usage", bucket.get("cost"))))
        if end != day + timedelta(days=1):
            raise ValueError


def _json(out: Report, text: str, provider: str) -> None:
    if provider == "Gemini":
        if text.startswith("["):
            for row in items(decode(text)):
                _google(out, row)
        else:
            for line in text.splitlines():
                if line.strip():
                    _google(out, record(decode(line)))
        return
    obj = record(decode(text))
    if provider == "OpenAI" and "usage" in obj:
        for name in ("usage", "costs"):
            for stamp, rows in record(obj[name]).items():
                for row in items(rows):
                    _openai(out, _daily(stamp), row)
    else:
        _buckets(out, obj, provider)


def _csv(out: Report, text: str, provider: str) -> None:
    reader = csv.reader(StringIO(text), strict=True)
    header = next(reader, [])
    if not header or len(set(header)) != len(header):
        raise ValueError
    for values in reader:
        if not values:
            continue
        row: Record = dict(zip(header, values, strict=True))
        if provider == "OpenAI":
            day = _daily(row.get("start_time_iso") or row.get("start_time"))
            end = row.get("end_time_iso") or row.get("end_time")
            if end is not None and _daily(end) != day + timedelta(days=1):
                raise ValueError
            _openai(out, day, row)
        elif provider == "Anthropic":
            day = _daily(row["usage_date"])
            if "input_tokens" in row:
                _anthropic(out, day, row)
            else:
                out.charge(day, _usd("USD", row["cost_usd"]))
        else:
            if "Service" in row and row["Service"] not in (
                "Gemini API",
                "Generative Language API",
            ):
                raise ValueError
            day = _daily(row["Date"])
            out.charge(day, _usd("USD", row["Subtotal (USD)"]))


def provider_report(text: str, provider: str) -> Report:
    out = Report()
    with localcontext() as context:
        context.prec = 64
        if text.lstrip().startswith(("{", "[")):
            _json(out, text.lstrip(), provider)
        else:
            _csv(out, text, provider)
    return out
