"""Offline provider exports. Validate complete rows before rounding daily USD."""

import csv
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, localcontext
from io import StringIO
from typing import cast

from keydash.application.accounting import PACIFIC
from keydash.application.billing import parse_usd, to_micros
from keydash.domain import InputError, Totals, Usage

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


def _reject() -> None:
    message = "Duplicate or ambiguous report. Check rows, columns and daily intervals."
    raise InputError(message)


def _stable(value: object) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _canonical(row: Record) -> Record:
    # Only descend into measurement fields. Labels and project IDs are opaque.
    result: Record = {}
    for name, value in row.items():
        if name == "credits":
            result[name] = sorted((_canonical(c) for c in items(value)), key=_stable)
        elif name == "amount" and isinstance(value, dict):
            amount = record(value)
            result[name] = {
                **amount,
                "value": _scalar("amount_value", amount["value"]),
                "currency": _scalar("currency", amount["currency"]),
            }
        elif name == "cache_creation" and isinstance(value, dict):
            result[name] = _canonical(record(value))
        else:
            result[name] = _scalar(name, value)
    return result


def _scalar(name: str, value: object) -> object:
    if _column(name) in ("currency", "amount currency"):
        return str(value).upper()
    if name in (
        "start_time",
        "start_time_iso",
        "end_time",
        "end_time_iso",
        "usage_date",
        "Date",
    ):
        return _daily(value).isoformat()
    if name in ("usage_start_time", "usage_end_time"):
        return instant(value).isoformat()
    counter = name.endswith("_tokens") or name in ("num_model_requests", "requests")
    money = name in (
        "amount",
        "amount_value",
        "cost",
        "cost_usd",
        "Subtotal (USD)",
    )
    if counter and isinstance(value, str) and value.isdecimal():
        return count(value)
    if money and (
        isinstance(value, Decimal)
        or re.fullmatch(r"-?[0-9]{1,12}(?:[.][0-9]{1,24})?", str(value))
    ):
        value = str(_usd("USD", value).normalize() or 0)
    return value


def _distinct(rows: Iterable[Record]) -> Iterator[Record]:
    seen: set[str] = set()
    for row in rows:
        key = _stable(_canonical(row))
        if key in seen:
            _reject()
        seen.add(key)
        yield row


def _check_amounts(row: Record, *allowed: str) -> None:
    # Reject a second known billing schema instead of silently choosing one.
    fields = {
        "amount",
        "amount value",
        "amount currency",
        "usd",
        "cost usd",
        "cost",
        "costs",
        "subtotal (usd)",
        "total usd",
        "total (usd)",
    }
    if any(_column(k) in fields and k not in allowed for k in row):
        _reject()


def _has_usage(row: Record) -> bool:
    return any(
        _column(k).endswith(("tokens", "requests"))
        or _column(k) in ("usage", "cache creation")
        for k in row
    )


def _openai_rows(rows: object) -> Iterator[Record]:
    entries = items(rows)
    formats = {("amount" in r, _has_usage(r)) for r in entries}
    if len(formats) > 1:
        _reject()
    yield from _distinct(entries)


def _openai(out: Report, day: date, row: Record, section: str = "") -> None:
    _check_amounts(row, "amount", "amount_value", "amount_currency")
    amounts = {"amount_value", "amount_currency"} & row.keys()
    usage = _has_usage(row)
    if "usage" in row:
        _reject()
    if sum((bool(amounts), "amount" in row, usage)) != 1:
        _reject()
    if section and section != ("usage" if usage else "costs"):
        _reject()
    if "currency" in row and str(row["currency"]).upper() != "USD":
        _reject()
    if "amount" in row:
        amount = record(row["amount"])
        _check_amounts(amount)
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


def _anthropic_usage(out: Report, day: date, row: Record) -> None:
    if "uncached_input_tokens" in row and "input_tokens" in row:
        _reject()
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


def _anthropic_json(out: Report, day: date, row: Record) -> None:
    # JSON costs are cents. Never also read a CSV dollar total from this row.
    _check_amounts(row, "amount")
    if "amount" in row:
        if _has_usage(row):
            _reject()
        out.charge(day, _usd(row["currency"], row["amount"]) / 100)
    else:
        _anthropic_usage(out, day, row)


def _anthropic_csv(out: Report, row: Record) -> None:
    _check_amounts(row, "cost_usd")
    day = _daily(row["usage_date"])
    if _has_usage(row):
        _anthropic_usage(out, day, row)
    elif "cost_usd" not in row:
        _reject()
    if "cost_usd" in row:
        out.charge(day, _usd("USD", row["cost_usd"]))


def _google(out: Report, row: Record) -> None:
    _check_amounts(row, "cost")
    service = record(row["service"])["description"]
    if service not in ("Gemini API", "Generative Language API"):
        raise ValueError
    day = instant(row["usage_start_time"]).astimezone(PACIFIC).date()
    cost = _usd(row["currency"], row["cost"])
    for credit in items(row["credits"]):
        _check_amounts(credit, "amount")
        cost += _usd(row["currency"], credit["amount"])
    out.charge(day, cost)


def _anthropic_bucket(out: Report, day: date, bucket: Record, kind: str) -> None:
    if kind == "results":
        for row in _distinct(items(bucket[kind])):
            _anthropic_json(out, day, row)
        return
    row = record(bucket[kind])
    if ("amount" in row) != (kind == "cost"):
        _reject()
    _anthropic_json(out, day, row)


def _page(obj: Record) -> list[Record]:
    _check_amounts(obj)
    if {"usage", "results"} & obj.keys():
        _reject()
    if obj.get("has_more") is not False or obj.get("next_page"):
        raise ValueError
    buckets = items(obj["data"])
    if len({"results" in bucket for bucket in buckets}) > 1:
        _reject()
    return buckets


def _buckets(out: Report, obj: Record, provider: str) -> None:
    groups: set[tuple[date, str, str]] = set()
    for bucket in _page(obj):
        _check_amounts(bucket, "cost")
        kinds = {"results", "usage", "cost"} & bucket.keys()
        if len(kinds) != 1:
            _reject()
        kind = kinds.pop()
        if provider == "OpenAI":
            day = _daily(bucket["start_time"])
            end = _daily(bucket["end_time"])
            group = ""
        else:
            day = _daily(bucket["starting_at"])
            end = _daily(bucket["ending_at"])
            group = _stable(bucket.get("group") or dict[str, object]())
        if end != day + timedelta(days=1):
            raise ValueError
        key = (day, kind, group)
        if key in groups:
            _reject()
        groups.add(key)
        if provider == "OpenAI":
            for row in _openai_rows(bucket["results"]):
                _openai(out, day, row)
        else:
            _anthropic_bucket(out, day, bucket, kind)


def _json(out: Report, text: str, provider: str) -> None:
    if provider == "Gemini":
        cloud_rows = (
            iter(items(decode(text)))
            if text.startswith("[")
            else (record(decode(line)) for line in text.splitlines() if line.strip())
        )
        for entry in _distinct(cloud_rows):
            _google(out, entry)
        return
    obj = record(decode(text))
    if provider == "OpenAI" and {"usage", "costs"} & obj.keys():
        _check_amounts(obj, "costs")
        if {"data", "results", "has_more", "next_page"} & obj.keys():
            _reject()
        for name in ("usage", "costs"):
            days: set[date] = set()
            for stamp, rows in record(obj[name]).items():
                day = _daily(stamp)
                if day in days:
                    _reject()
                days.add(day)
                for row in _openai_rows(rows):
                    _openai(out, day, row, name)
    else:
        _buckets(out, obj, provider)


def _openai_day(row: Record) -> date:
    starts = {_daily(row[k]) for k in ("start_time_iso", "start_time") if k in row}
    if len(starts) != 1:
        _reject()
    day = starts.pop()
    for key in ("end_time_iso", "end_time"):
        if key in row and _daily(row[key]) != day + timedelta(days=1):
            _reject()
    return day


def _column(name: str) -> str:
    return re.sub(r"[ _-]+", " ", name.strip().lower())


def _csv_rows(text: str) -> Iterator[Record]:
    reader = csv.reader(StringIO(text), strict=True)
    header = [key.strip() for key in next(reader, [])]
    if not header or "" in header or len({_column(k) for k in header}) != len(header):
        _reject()
    for values in reader:
        if values:
            row: Record = dict(zip(header, (v.strip() for v in values), strict=True))
            yield row


def _csv(out: Report, text: str, provider: str) -> None:
    for row in _distinct(_csv_rows(text)):
        if any(
            _column(k) == "currency" and str(v).upper() != "USD" for k, v in row.items()
        ):
            _reject()
        if provider == "OpenAI":
            _openai(out, _openai_day(row), row)
        elif provider == "Anthropic":
            _anthropic_csv(out, row)
        else:
            _check_amounts(row, "Subtotal (USD)")
            services = [
                v
                for k, v in row.items()
                if _column(k) in ("service", "service description")
            ]
            if (
                _has_usage(row)
                or not services
                or any(
                    v not in ("Gemini API", "Generative Language API") for v in services
                )
            ):
                _reject()
            out.charge(_daily(row["Date"]), _usd("USD", row["Subtotal (USD)"]))


def provider_report(text: str, provider: str) -> Report:
    out = Report()
    with localcontext() as context:
        context.prec = 64
        if text.lstrip().startswith(("{", "[")):
            _json(out, text.lstrip(), provider)
        else:
            _csv(out, text, provider)
    return out
