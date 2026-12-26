"""Explain source age and missing days independently of successful file reads."""

from datetime import UTC, date, datetime, timedelta

from keydash.application.accounting import PACIFIC
from keydash.application.collection import APPS, SourceHealth
from keydash.application.tracking import Series, Source


def app_summary(health: SourceHealth) -> tuple[str, bool]:
    parts = list(health.warnings)
    stamp = health.latest
    if stamp is not None:
        now = datetime.now(UTC)
        if stamp > now:
            parts.append("Future timestamp.")
        elif now - stamp > timedelta(days=1):
            parts.append("Over 24 hours old.")
        parts.insert(0, f"Latest accepted event {stamp:%Y-%m-%d %H:%M UTC}")
    return "  ·  ".join(parts), bool(health.warnings or len(parts) > 1)


def _coverage(
    name: str, dates: set[date], days: list[date], today: date,
) -> tuple[str, bool]:
    if not dates:
        return f"No {name.lower()} data", True
    last = max(dates)
    age = (today - last).days
    status = f"{name} {last}"
    if age > 1:
        status += f" ({age} days old)"
    elif age < 0:
        status += " (future date)"
    missing = len(set(days) - dates)
    if missing:
        status += f"  /  {missing} of {len(days)} days missing"
    return status, bool(missing or age > 1 or age < 0)


def summary(
    source: Source, series: Series, days: list[date], health: SourceHealth | None,
) -> tuple[str, bool]:
    scope = source.scope
    zone = PACIFIC if scope.provider == "Gemini" else UTC
    today = datetime.now(zone).date()
    known = {d for d, entry in series.usage.items() if entry.usage is not None}
    if scope.source in APPS:
        text, warning = app_summary(health) if health else ("", False)
        if not health or health.latest is None:
            saved = f"Saved through {max(known)}" if known else "No saved usage"
            text = "  ·  ".join(filter(None, (text, saved)))
        missing = len(set(days) - known)
        if known and missing:
            text += f"  ·  {missing} of {len(days)} days without usage records"
        return text, warning or bool(missing)
    usage, partial = _coverage("Usage", known, days, today)
    kind = "Estimate" if source.identity is not None else "Billing"
    costs, incomplete = _coverage(kind, set(series.charges), days, today)
    return f"Latest saved  ·  {usage}     |     {costs}", partial or incomplete
