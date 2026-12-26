"""Read selected local session folders. Retain only daily usage and opaque IDs."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from keydash.application.accounting import PACIFIC
from keydash.application.billing import BillingService
from keydash.application.exports import Record, count, decode, instant, items, record
from keydash.domain import (
    AppFolder,
    BillingScope,
    InputError,
    Observation,
    TrackingHistory,
    Usage,
)
from keydash.infrastructure.local_files import is_local_file, is_local_folder
from keydash.infrastructure.redaction import contains_credential

CODEX = "Codex"
CLAUDE = "Claude Code"
GEMINI = "Gemini CLI"
CUSTOM = "App log"
APPS = {CODEX: "OpenAI", CLAUDE: "Anthropic", GEMINI: "Gemini", CUSTOM: ""}
MAX_LINE = 16 * 1024 * 1024
MAX_SESSION = 128 * 1024 * 1024
MAX_TOKENS = 10**12
DEPTH = {CODEX: 3, CLAUDE: 3, GEMINI: 2, CUSTOM: 0}
PATTERNS = {
    CODEX: ("rollout-*.jsonl",),
    CLAUDE: ("*.jsonl",),
    GEMINI: ("session-*.json", "session-*.jsonl"),
    CUSTOM: ("*.usage.jsonl",),
}


def _validate(scope: BillingScope) -> None:
    BillingService.validate(scope, scope.source)
    if scope.source not in APPS or APPS[scope.source] not in ("", scope.provider):
        message = "Choose the matching provider for this app."
        raise InputError(message)


def _files(folder: Path, app: str, depth: int) -> Iterator[Path]:
    if not is_local_folder(folder):
        raise ValueError
    for path in folder.iterdir():
        if any(path.match(pattern) for pattern in PATTERNS[app]):
            if is_local_file(path):
                yield path
        elif depth and not path.name.startswith(".") and is_local_folder(path):
            yield from _files(path, app, depth - 1)


def _id(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError
    return value


def _event(scope: BillingScope, row: Record, key: str, usage: Usage) -> Observation:
    zone = PACIFIC if scope.provider == "Gemini" else UTC
    stamp = instant(row["timestamp"]).astimezone(zone)
    if max(usage.inputs, usage.outputs) > MAX_TOKENS:
        raise ValueError
    return Observation(
        sha256(key.encode()).hexdigest(),
        stamp.date(),
        usage,
        stamp.astimezone(UTC),
    )


def _counts(row: Record) -> Usage:
    return Usage(count(row["input_tokens"]), count(row["output_tokens"]))


def _delta(
    info: Record, total: Usage, previous: Usage, warnings: set[str], *, same_day: bool,
) -> Usage:
    change = Usage(total.inputs - previous.inputs, total.outputs - previous.outputs)
    if info.get("last_token_usage") is None:
        return change
    last = _counts(record(info["last_token_usage"]))
    if last.inputs > total.inputs or last.outputs > total.outputs:
        raise ValueError
    if last != change:
        warnings.add("Token history has gaps. Event count may be incomplete.")
    return change if same_day else last


def _codex(
    scope: BillingScope,
    rows: Iterator[Record],
    warnings: set[str],
) -> Iterator[Observation]:
    prior: datetime | None = None
    session = ""
    previous = Usage(0, 0)
    for row in rows:
        if row.get("type") == "session_meta":
            prior = None
            session = _id(record(row["payload"])["id"])
            previous = Usage(0, 0)
        if row.get("type") != "event_msg":
            continue
        payload = record(row["payload"])
        if payload.get("type") != "token_count":
            continue
        if payload.get("info") is None:
            warnings.add("Missing token details.")
            continue
        info = record(payload["info"])
        total = _counts(record(info["total_token_usage"]))
        if total == previous:
            continue
        stamp = instant(row["timestamp"])
        delta = _delta(
            info,
            total,
            previous,
            warnings,
            same_day=prior is not None and prior.date() == stamp.date(),
        )
        prior = stamp
        previous = total
        identity = f"{_id(session)}:{total.inputs}:{total.outputs}"
        yield _event(scope, row, identity, delta)


def _message(scope: BillingScope, row: Record) -> Observation | None:
    if scope.source == CLAUDE:
        if row.get("type") != "assistant":
            return None
        msg = record(row["message"])
        if not msg.get("usage") or msg.get("model") == "<synthetic>":
            return None
        data = record(msg["usage"])
        inputs = (
            count(data["input_tokens"])
            + count(data.get("cache_read_input_tokens", 0))
            + count(data.get("cache_creation_input_tokens", 0))
        )
        usage = Usage(inputs, count(data["output_tokens"]))
        return _event(scope, row, _id(msg["id"]), usage)
    if scope.source == GEMINI:
        if row.get("type") != "gemini" or row.get("tokens") is None:
            return None
        tokens = record(row["tokens"])
        usage = Usage(
            count(tokens["input"]) + count(tokens.get("tool", 0)),
            count(tokens["output"]) + count(tokens.get("thoughts", 0)),
        )
        return _event(scope, row, _id(row["id"]), usage)
    if row["provider"] != scope.provider:
        raise ValueError
    return _event(scope, row, _id(row["request_id"]), _counts(row))


def _rows(path: Path) -> Iterator[Record]:
    with path.open(encoding="utf-8-sig") as stream:
        if path.suffix.lower() == ".json":
            yield from items(record(decode(stream.read(MAX_SESSION + 1)))["messages"])
            return
        while line := stream.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                raise ValueError
            if not line.strip():
                continue
            row = record(decode(line))
            if "$set" in row and "messages" in record(row["$set"]):
                yield from items(record(row["$set"])["messages"])
            else:
                yield row


@dataclass(frozen=True, slots=True)
class _File:
    stamp: tuple[int, int]
    events: dict[str, Observation]
    warnings: set[str]


def _stamp(path: Path) -> tuple[int, int]:
    info = path.stat()
    if info.st_size > MAX_SESSION:
        raise ValueError
    return info.st_size, info.st_mtime_ns


def _read(path: Path, scope: BillingScope, cached: _File | None) -> _File:
    stamp = _stamp(path)
    if cached and cached.stamp == stamp:
        return cached
    if not is_local_file(path):
        raise ValueError
    warnings: set[str] = set()
    rows = _rows(path)
    if scope.source == CODEX:
        events = {e.identity: e for e in _codex(scope, rows, warnings)}
    else:
        events = {}
        for row in rows:
            event = _message(scope, row)
            if event:
                events[event.identity] = event
            elif row.get("type") in ("assistant", "gemini"):
                warnings.add("Some messages lack usage.")
    if _stamp(path) != stamp:
        raise ValueError
    if not events:
        warnings.add("No recognized usage in one or more files.")
    return _File(stamp, events, warnings)


@dataclass(frozen=True, slots=True)
class SourceHealth:
    scope: BillingScope
    latest: datetime | None
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Scan:
    updated: int
    failed: tuple[BillingScope, ...]
    details: tuple[SourceHealth, ...]


@dataclass(frozen=True, slots=True)
class _Snapshot:
    files: dict[Path, _File]
    accepted: dict[str, Observation]
    health: SourceHealth


def _merge(scope: BillingScope, files: dict[Path, _File]) -> _Snapshot:
    # Within a file the last revision wins. Across files no order is authoritative.
    accepted: dict[str, Observation] = {}
    conflicts: set[str] = set()
    warnings: set[str] = set()
    if not files:
        warnings.add("No matching log files.")
    for parsed in files.values():
        warnings.update(parsed.warnings)
        for key, event in parsed.events.items():
            old = accepted.setdefault(key, event)
            if old != event:
                conflicts.add(key)
    for key in conflicts:
        del accepted[key]
    if conflicts:
        warnings.add(
            f"Conflicting records ({len(conflicts)}). Keep one copy and refresh.",
        )
    latest = max((event.at for event in accepted.values()), default=None)
    return _Snapshot(
        files,
        accepted,
        SourceHealth(scope, latest, tuple(sorted(warnings))),
    )


class Collector:
    def __init__(self, history: TrackingHistory) -> None:
        self._history = history
        self._seen: dict[AppFolder, _Snapshot] = {}

    def folders(self) -> list[AppFolder]:
        return self._history.folders()

    def link(self, path: Path, app: str, provider: str, account: str) -> BillingScope:
        scope = BillingScope(provider, account.strip(), app)
        _validate(scope)
        path = path.absolute()
        if (
            contains_credential(str(path))
            or path == path.parent
            or not is_local_folder(path)
        ):
            message = "Select a local app folder without credentials in its path."
            raise InputError(message)
        self._history.set_folder(AppFolder(scope, str(path)))
        return scope

    def unlink(self, scope: BillingScope) -> None:
        _validate(scope)
        self._history.set_folder(AppFolder(scope, None))

    def _scan_folder(self, folder: AppFolder) -> tuple[int, SourceHealth]:
        scope = folder.scope
        _validate(scope)
        root = Path(folder.path or "")
        if not root.is_absolute() or root == root.parent:
            raise ValueError
        previous = self._seen.get(folder)
        cached = previous.files if previous else {}
        files = {
            path: _read(path, scope, cached.get(path))
            for path in _files(root, scope.source, DEPTH[scope.source])
        }
        if (
            previous
            and files.keys() == cached.keys()
            and all(parsed is cached[path] for path, parsed in files.items())
        ):
            return 0, previous.health
        snapshot = _merge(scope, files)
        changes = [
            event
            for key, event in snapshot.accepted.items()
            if not previous or previous.accepted.get(key) != event
        ]
        if changes:
            self._history.collect(folder, changes)
        self._seen[folder] = snapshot
        return int(bool(changes)), snapshot.health

    def scan(self) -> Scan:
        failed: list[BillingScope] = []
        details: list[SourceHealth] = []
        updated = 0
        active = [f for f in self.folders() if f.path]
        for removed in set(self._seen).difference(active):
            del self._seen[removed]
        for folder in active:
            try:
                changed, health = self._scan_folder(folder)
            except Exception:
                failed.append(folder.scope)
                previous = self._seen.get(folder)
                last = previous.health.latest if previous else None
                warning = "Read failed. Saved data kept. Retrying in 30s."
                health = SourceHealth(folder.scope, last, (warning,))
            else:
                updated += changed
            details.append(health)
        return Scan(updated, tuple(failed), tuple(details))
