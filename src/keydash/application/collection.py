"""Read selected local session folders. Retain only daily usage and opaque IDs."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path

from keydash.application.accounting import PACIFIC
from keydash.application.billing import BillingService
from keydash.application.exports import Record, count, decode, instant, items, record
from keydash.domain import (
    AppFolder,
    AppVersionConflictError,
    BillingScope,
    Conflict,
    InputError,
    Observation,
    StaleChoiceError,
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
    info: Record,
    total: Usage,
    previous: Usage,
    warnings: set[str],
    *,
    same_day: bool,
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
        message = "Local file changed during the scan."
        raise AppVersionConflictError(message)
    if not events:
        warnings.add("No recognized usage in one or more files.")
    return _File(stamp, events, warnings)


@dataclass(frozen=True, slots=True)
class SourceHealth:
    scope: BillingScope
    latest: datetime | None
    warnings: tuple[str, ...]
    conflicts: tuple[Conflict, ...] = ()


@dataclass(frozen=True, slots=True)
class Scan:
    updated: int
    failed: tuple[BillingScope, ...]
    details: tuple[SourceHealth, ...]


@dataclass(frozen=True, slots=True)
class _Snapshot:
    folder: AppFolder
    files: dict[Path, _File]
    accepted: dict[str, Observation]
    health: SourceHealth


def _selection(event: Observation) -> str:
    value = (
        f"{event.day.isoformat()}|{event.at.isoformat()}|"
        f"{event.usage.inputs}|{event.usage.outputs}"
    )
    return sha256(value.encode()).hexdigest()


def _order(event: Observation) -> tuple[datetime, date, int, int]:
    return event.at, event.day, event.usage.inputs, event.usage.outputs


def _conflict(folder: AppFolder, options: set[Observation]) -> Conflict:
    ordered = tuple(sorted(options, key=_order))
    version = sha256("|".join(_selection(e) for e in ordered).encode()).hexdigest()
    return Conflict(folder, ordered[0].identity, version, ordered)


def _merge(
    folder: AppFolder,
    files: dict[Path, _File],
    choices: dict[str, str],
) -> _Snapshot:
    # Within a file the last revision wins. Across files no order is authoritative.
    accepted: dict[str, Observation] = {}
    candidates: dict[str, set[Observation]] = {}
    conflicts: list[Conflict] = []
    warnings: set[str] = set()
    if not files:
        warnings.add("No matching log files.")
    for parsed in files.values():
        warnings.update(parsed.warnings)
        for key, event in parsed.events.items():
            first = accepted.setdefault(key, event)
            if first != event:
                candidates.setdefault(key, {first}).add(event)
    for key, options in sorted(candidates.items()):
        del accepted[key]
        dispute = _conflict(folder, options)
        selected = next(
            (e for e in dispute.options if choices.get(key) == _selection(e)),
            None,
        )
        conflicts.append(
            Conflict(
                folder,
                key,
                dispute.version,
                dispute.options,
                selected,
            ),
        )
        if selected is not None:
            accepted[key] = selected
    unresolved = sum(dispute.selected is None for dispute in conflicts)
    if unresolved:
        warnings.add(f"Conflicting records ({unresolved}).")
    latest = max((event.at for event in accepted.values()), default=None)
    return _Snapshot(
        folder,
        files,
        accepted,
        SourceHealth(folder.scope, latest, tuple(sorted(warnings)), tuple(conflicts)),
    )


def _read_folder(folder: AppFolder, cached: dict[Path, _File]) -> dict[Path, _File]:
    root = Path(folder.path or "")
    if not root.is_absolute() or root == root.parent:
        raise ValueError
    return {
        path: _read(path, folder.scope, cached.get(path))
        for path in _files(root, folder.scope.source, DEPTH[folder.scope.source])
    }


def _unchanged(folder: AppFolder, files: dict[Path, _File]) -> bool:
    paths = set(
        _files(
            Path(folder.path or ""),
            folder.scope.source,
            DEPTH[folder.scope.source],
        ),
    )
    return paths == files.keys() and all(
        _stamp(path) == parsed.stamp for path, parsed in files.items()
    )


class Collector:
    def __init__(self, history: TrackingHistory) -> None:
        self._history = history
        self._seen: dict[BillingScope, _Snapshot] = {}
        self._known: dict[BillingScope, AppFolder] = {}

    def folders(self) -> list[AppFolder]:
        return self._history.folders()

    def _expected(
        self,
        scope: BillingScope,
        expected: tuple[AppFolder, ...] | None,
    ) -> AppFolder:
        folders = self.folders() if expected is None else expected
        return next(
            (folder for folder in folders if folder.scope == scope),
            AppFolder(scope, None, -1),
        )

    def link(
        self,
        path: Path,
        app: str,
        provider: str,
        account: str,
        *,
        expected: tuple[AppFolder, ...] | None = None,
    ) -> BillingScope:
        scope = BillingScope(provider, account.strip(), app)
        _validate(scope)
        prior = self._expected(scope, expected)
        path = path.absolute()
        if (
            contains_credential(str(path))
            or path == path.parent
            or not is_local_folder(path)
        ):
            message = "Select a local app folder without credentials in its path."
            raise InputError(message)
        self._history.set_folder(replace(prior, path=str(path)))
        return scope

    def unlink(
        self,
        scope: BillingScope,
        *,
        expected: tuple[AppFolder, ...] | None = None,
    ) -> None:
        _validate(scope)
        self._history.set_folder(replace(self._expected(scope, expected), path=None))

    def resolve(self, conflict: Conflict, choice: Observation) -> None:
        try:
            self._resolve(conflict, choice)
        except StaleChoiceError:
            self._seen.pop(conflict.folder.scope, None)
            raise
        except Exception:
            message = "Could not save your choice. Check local storage and retry."
            raise InputError(message) from None

    def _resolve(self, conflict: Conflict, choice: Observation) -> None:
        folder = conflict.folder
        _validate(folder.scope)
        previous = self._seen.get(folder.scope)
        if (
            folder not in self.folders()
            or not previous
            or conflict not in previous.health.conflicts
            or choice not in conflict.options
        ):
            message = "Conflicting records changed. Refresh and choose again."
            raise StaleChoiceError(message)
        self._check_choice_files(conflict)
        expected = _selection(conflict.selected) if conflict.selected else None
        self._history.save_choice(conflict, choice, _selection(choice), expected)

    @staticmethod
    def _check_choice_files(conflict: Conflict) -> None:
        try:
            files = _read_folder(conflict.folder, {})
            current = _merge(conflict.folder, files, {}).health.conflicts
            matching = any(
                live.identity == conflict.identity
                and live.version == conflict.version
                and live.options == conflict.options
                for live in current
            )
            if matching and _unchanged(conflict.folder, files):
                return
        except (ValueError, TypeError, KeyError, OSError, ArithmeticError):
            message = "The log could not be read. Review the latest data."
            raise StaleChoiceError(message) from None
        message = "Local records changed or are unavailable. Refresh and choose again."
        raise StaleChoiceError(message) from None

    def _scan_folder(
        self,
        folder: AppFolder,
        *,
        fresh: bool = False,
    ) -> tuple[int, SourceHealth]:
        scope = folder.scope
        _validate(scope)
        previous = self._seen.get(scope)
        cached = (
            previous.files
            if previous and previous.folder == folder and not fresh
            else {}
        )
        files = _read_folder(folder, cached)
        if (
            previous
            and previous.folder == folder
            and not fresh
            and files.keys() == cached.keys()
            and all(parsed is cached[path] for path, parsed in files.items())
        ):
            return 0, previous.health
        if not _unchanged(folder, files):
            message = "Local files changed during the scan."
            raise AppVersionConflictError(message)
        snapshot = _merge(folder, files, {})
        versions = {c.identity: c.version for c in snapshot.health.conflicts}
        saved = self._history.collect(
            folder,
            list(snapshot.accepted.values()),
            versions,
        )
        snapshot = _merge(saved.folder, files, saved.choices)
        self._seen[scope] = snapshot
        self._known[scope] = saved.folder
        return int(saved.changed), snapshot.health

    def scan(self) -> Scan:
        return self._scan(retry=False)

    def scan_with_retry(self) -> Scan:
        return self._scan(retry=True)

    def _attempt(
        self,
        folder: AppFolder,
        versions: dict[BillingScope, AppFolder],
        *,
        retry: bool,
    ) -> tuple[int, SourceHealth | None]:
        try:
            return self._scan_folder(folder)
        except AppVersionConflictError:
            if not retry:
                raise
        # Reuse the latest revisions for folders we have not started reading.
        # Otherwise another window's batch can force a second read of each one.
        versions.update((f.scope, f) for f in self.folders())
        current = versions[folder.scope]
        if not current.path:
            self._seen.pop(folder.scope, None)
            self._known[folder.scope] = current
            return 1, None
        self._known[folder.scope] = current
        _, health = self._scan_folder(current, fresh=True)
        return 1, health

    def _scan(self, *, retry: bool) -> Scan:
        failed: list[BillingScope] = []
        details: list[SourceHealth] = []
        versions = {f.scope: f for f in self.folders()}
        updated = set()
        for scope in tuple(versions):
            folder = versions[scope]
            if scope in self._known and self._known[scope] != folder:
                updated.add(scope)
            self._known[scope] = folder
            if not folder.path:
                self._seen.pop(scope, None)
                continue
            try:
                changed, health = self._attempt(folder, versions, retry=retry)
            except Exception:
                failed.append(scope)
                previous = self._seen.get(scope)
                last = previous.health.latest if previous else None
                warning = "Read failed. Saved data kept. Retrying in 30s."
                health = SourceHealth(scope, last, (warning,))
            else:
                if changed:
                    updated.add(scope)
            if health:
                details.append(health)
        return Scan(len(updated), tuple(failed), tuple(details))
