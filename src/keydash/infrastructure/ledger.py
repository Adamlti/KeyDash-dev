"""SQLite metadata and immutable request history. One connection per operation."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from keydash.domain import (
    AppFolder,
    BillingScope,
    Conflict,
    DailyCharge,
    InputError,
    KeyId,
    KeyRef,
    LedgerEntry,
    Observation,
    ReportLink,
    RequestId,
    Totals,
    Usage,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS keys (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, provider TEXT NOT NULL,
    project TEXT, mask TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS charges (
    provider TEXT NOT NULL, account TEXT NOT NULL, source TEXT NOT NULL,
    day TEXT NOT NULL, micros INTEGER NOT NULL, updated TEXT NOT NULL,
    PRIMARY KEY(provider, account, source, day)
) STRICT;
CREATE TABLE IF NOT EXISTS report_links (
    provider TEXT NOT NULL, account TEXT NOT NULL,
    metric TEXT NOT NULL CHECK (metric IN ('usage', 'billing')),
    path TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY(provider, account, metric)
) STRICT;
CREATE TABLE IF NOT EXISTS daily_usage (
    provider TEXT NOT NULL, account TEXT NOT NULL, day TEXT NOT NULL,
    requests INTEGER NOT NULL, inputs INTEGER NOT NULL, outputs INTEGER NOT NULL,
    PRIMARY KEY(provider, account, day)
) STRICT;
CREATE TABLE IF NOT EXISTS app_folders (
    id INTEGER PRIMARY KEY, provider TEXT NOT NULL, account TEXT NOT NULL,
    app TEXT NOT NULL, path TEXT COLLATE NOCASE UNIQUE,
    link_revision INTEGER NOT NULL DEFAULT 0,
    UNIQUE(provider, account, app)
) STRICT;
CREATE TABLE IF NOT EXISTS app_events (
    folder INTEGER NOT NULL REFERENCES app_folders(id), identity TEXT NOT NULL,
    day TEXT NOT NULL, inputs INTEGER NOT NULL, outputs INTEGER NOT NULL,
    PRIMARY KEY(folder, identity)
) STRICT;
CREATE TABLE IF NOT EXISTS app_choices (
    folder INTEGER NOT NULL REFERENCES app_folders(id), identity TEXT NOT NULL,
    version TEXT NOT NULL, selection TEXT NOT NULL,
    PRIMARY KEY(folder, identity)
) STRICT;
CREATE TABLE IF NOT EXISTS requests (
    id TEXT NOT NULL, key_id TEXT NOT NULL REFERENCES keys(id),
    model TEXT NOT NULL, instant TEXT NOT NULL,
    inputs INTEGER, outputs INTEGER, cost INTEGER,
    provider TEXT NOT NULL, project TEXT NOT NULL,
    PRIMARY KEY (provider, project, id)
) STRICT;
"""


class Ledger:
    def __init__(self, path: Path) -> None:
        self.path = path
        with self._connect() as db:
            db.executescript(_SCHEMA)
            columns = {row[1] for row in db.execute("PRAGMA table_info(daily_usage)")}
            if "requests_known" not in columns:
                db.execute(
                    "ALTER TABLE daily_usage ADD COLUMN requests_known "
                    "INTEGER NOT NULL DEFAULT 1",
                )
            columns = {row[1] for row in db.execute("PRAGMA table_info(app_folders)")}
            if "link_revision" not in columns:
                db.execute(
                    "ALTER TABLE app_folders ADD COLUMN link_revision "
                    "INTEGER NOT NULL DEFAULT 0",
                )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def accounts(self, provider: str, source: str) -> list[str]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT DISTINCT account FROM charges WHERE provider=? AND source=? "
                "ORDER BY account",
                (provider, source),
            )
            return [row[0] for row in rows]

    def charges(self, scope: BillingScope) -> list[DailyCharge]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT day, micros, updated FROM charges "
                "WHERE provider=? AND account=? AND source=? ORDER BY day",
                (scope.provider, scope.account, scope.source),
            )
            return [
                DailyCharge(date.fromisoformat(day), cost, datetime.fromisoformat(at))
                for day, cost, at in rows
            ]

    def save_charges(
        self,
        scope: BillingScope,
        rows: list[DailyCharge],
        window: tuple[date, date] | None = None,
    ) -> None:
        with self._connect() as db:
            if rows and window:
                start, end = window
                # Replace only the completed provider snapshot, in this transaction.
                db.execute(
                    "DELETE FROM charges WHERE provider=? AND account=? AND source=? "
                    "AND day>=? AND day<?",
                    (
                        scope.provider,
                        scope.account,
                        scope.source,
                        start.isoformat(),
                        end.isoformat(),
                    ),
                )
            self._write_costs(db, scope, rows)

    @staticmethod
    def _write_costs(
        db: sqlite3.Connection,
        scope: BillingScope,
        rows: list[DailyCharge],
    ) -> None:
        db.executemany(
            """INSERT INTO charges VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider, account, source, day) DO UPDATE SET
                micros=excluded.micros, updated=excluded.updated""",
            [
                (
                    scope.provider,
                    scope.account,
                    scope.source,
                    row.day.isoformat(),
                    row.micros,
                    row.updated.isoformat(),
                )
                for row in rows
            ],
        )

    def usage_accounts(self, provider: str) -> list[str]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT DISTINCT account FROM daily_usage WHERE provider=?",
                (provider,),
            )
            return [row[0] for row in rows]

    def imported_usage(self, scope: BillingScope) -> dict[date, Totals]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT day, requests, inputs, outputs, requests_known "
                "FROM daily_usage "
                "WHERE provider=? AND account=?",
                (scope.provider, scope.account),
            )
            return {
                date.fromisoformat(day): Totals(
                    count,
                    Usage(inputs, outputs),
                    None,
                    bool(known),
                )
                for day, count, inputs, outputs, known in rows
            }

    def report_links(self) -> list[ReportLink]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT provider, account, path,
                   MAX(metric='usage'), MAX(metric='billing')
                   FROM report_links GROUP BY provider, account, path
                   ORDER BY provider, account, path""",
            )
            return [
                ReportLink(
                    BillingScope(provider, account, "CSV"),
                    path,
                    bool(usage),
                    bool(billing),
                )
                for provider, account, path, usage, billing in rows
            ]

    def unlink(self, scope: BillingScope) -> None:
        with self._connect() as db:
            db.execute(
                "DELETE FROM report_links WHERE provider=? AND account=?",
                (scope.provider, scope.account),
            )

    @staticmethod
    def _link(db: sqlite3.Connection, link: ReportLink, *, automatic: bool) -> None:
        owner = link.scope.provider, link.scope.account
        metrics = set()
        if link.usage:
            metrics.add("usage")
        if link.billing:
            metrics.add("billing")
        linked = set()
        for provider, account, metric in db.execute(
            "SELECT provider, account, metric FROM report_links WHERE path=?",
            (link.path,),
        ):
            if (provider, account) != owner:
                message = "Already linked to another account. Unlink that file first."
                raise InputError(message)
            linked.add(metric)
        if automatic:
            if metrics != linked:
                message = "Linked reports changed. Refresh again."
                raise InputError(message)
            return
        db.execute("DELETE FROM report_links WHERE path=?", (link.path,))
        db.executemany(
            """INSERT INTO report_links VALUES (?, ?, ?, ?)
            ON CONFLICT(provider, account, metric) DO UPDATE SET path=excluded.path""",
            [(*owner, metric, link.path) for metric in metrics],
        )

    def save_report(
        self,
        link: ReportLink,
        counts: dict[date, Totals],
        costs: list[DailyCharge],
        *,
        automatic: bool,
    ) -> None:
        scope = link.scope
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._link(db, link, automatic=automatic)
            db.executemany(
                """INSERT INTO daily_usage VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider, account, day) DO UPDATE SET
                    requests=excluded.requests,
                    inputs=excluded.inputs, outputs=excluded.outputs,
                    requests_known=excluded.requests_known""",
                [
                    (
                        scope.provider,
                        scope.account,
                        day.isoformat(),
                        row.requests,
                        row.usage.inputs,
                        row.usage.outputs,
                        row.requests_known,
                    )
                    for day, row in counts.items()
                    if row.usage is not None
                ],
            )
            self._write_costs(db, scope, costs)

    def folders(self) -> list[AppFolder]:
        with self._connect() as db:
            return [
                AppFolder(BillingScope(provider, account, app), path, revision)
                for provider, account, app, path, revision in db.execute(
                    "SELECT provider, account, app, path, link_revision "
                    "FROM app_folders ORDER BY id",
                )
            ]

    def set_folder(self, folder: AppFolder) -> None:
        scope = folder.scope
        owner = (scope.provider, scope.account, scope.source)
        with self._connect() as db:
            db.execute(
                "DELETE FROM app_choices WHERE folder IN "
                "(SELECT id FROM app_folders WHERE provider=? AND account=? AND app=?)",
                owner,
            )
            if folder.path is None:
                db.execute(
                    "UPDATE app_folders SET path=NULL, link_revision=link_revision+1 "
                    "WHERE provider=? AND account=? AND app=?",
                    owner,
                )
                return
            try:
                db.execute(
                    """INSERT INTO app_folders(provider, account, app, path)
                    VALUES (?, ?, ?, ?) ON CONFLICT(provider, account, app)
                    DO UPDATE SET path=excluded.path, link_revision=link_revision+1""",
                    (*owner, folder.path),
                )
            except sqlite3.IntegrityError:
                message = "This folder is already linked to a different source."
                raise InputError(message) from None

    @staticmethod
    def _folder_id(db: sqlite3.Connection, folder: AppFolder) -> int | None:
        scope = folder.scope
        active = db.execute(
            "SELECT id FROM app_folders WHERE provider=? AND account=? "
            "AND app=? AND path=? AND link_revision=?",
            (
                scope.provider,
                scope.account,
                scope.source,
                folder.path,
                folder.revision,
            ),
        ).fetchone()
        return active[0] if active else None

    @staticmethod
    def _write_events(
        db: sqlite3.Connection,
        folder_id: int,
        rows: list[Observation],
    ) -> None:
        db.executemany(
            """INSERT INTO app_events VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(folder, identity) DO UPDATE SET
                day=excluded.day, inputs=excluded.inputs, outputs=excluded.outputs
            WHERE day!=excluded.day OR inputs!=excluded.inputs
                OR outputs!=excluded.outputs""",
            [
                (
                    folder_id,
                    entry.identity,
                    entry.day.isoformat(),
                    entry.usage.inputs,
                    entry.usage.outputs,
                )
                for entry in rows
            ],
        )

    def collect(
        self,
        folder: AppFolder,
        rows: list[Observation],
        versions: dict[str, str],
    ) -> dict[str, str]:
        # Check the revision from before file reads once, under the same write
        # lock that protects both pruning decisions and updating chart data.
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            folder_id = self._folder_id(db, folder)
            if folder_id is None:
                message = "Linked app folder changed. Refresh and try again."
                raise InputError(message)
            choices = {}
            saved = db.execute(
                "SELECT identity, version, selection FROM app_choices WHERE folder=?",
                (folder_id,),
            ).fetchall()
            for identity, version, selection in saved:
                if versions.get(identity) == version:
                    choices[identity] = selection
                else:
                    db.execute(
                        "DELETE FROM app_choices WHERE folder=? AND identity=?",
                        (folder_id, identity),
                    )
            self._write_events(db, folder_id, rows)
            return choices

    def save_choice(
        self,
        conflict: Conflict,
        choice: Observation,
        selection: str,
        expected: str | None,
    ) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            folder_id = self._folder_id(db, conflict.folder)
            if folder_id is None or choice not in conflict.options:
                message = "Conflicting records changed. Refresh and choose again."
                raise InputError(message)
            saved = db.execute(
                "SELECT version, selection FROM app_choices "
                "WHERE folder=? AND identity=?",
                (folder_id, conflict.identity),
            ).fetchone()
            prior = (conflict.version, expected) if expected is not None else None
            if saved != prior:
                message = "Saved choice changed. Refresh and choose again."
                raise InputError(message)
            db.execute(
                """INSERT INTO app_choices VALUES (?, ?, ?, ?)
                ON CONFLICT(folder, identity) DO UPDATE SET
                    version=excluded.version, selection=excluded.selection""",
                (folder_id, conflict.identity, conflict.version, selection),
            )
            self._write_events(db, folder_id, [choice])
            # Invalidate any concurrent scan that started before this decision.
            db.execute(
                "UPDATE app_folders SET link_revision=link_revision+1 WHERE id=?",
                (folder_id,),
            )

    def collected(self, scope: BillingScope) -> dict[date, Totals]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT day, COUNT(*), SUM(inputs), SUM(outputs)
                FROM app_events JOIN app_folders ON folder=app_folders.id
                WHERE provider=? AND account=? AND app=? GROUP BY day""",
                (scope.provider, scope.account, scope.source),
            )
            return {
                date.fromisoformat(day): Totals(n, Usage(inputs, outputs), None)
                for day, n, inputs, outputs in rows
            }

    def register(self, key: KeyRef) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO keys VALUES (?, ?, ?, ?, ?)",
                (key.id, key.name, key.provider, key.project, key.mask),
            )

    def keys(self) -> list[KeyRef]:
        with self._connect() as db:
            return [
                KeyRef(KeyId(row[0]), *row[1:])
                for row in db.execute("SELECT * FROM keys ORDER BY rowid")
            ]

    def record(self, entry: LedgerEntry) -> None:
        usage = entry.usage
        with self._connect() as db:
            db.execute(
                """INSERT INTO requests VALUES (
                    ?, ?, ?, ?, ?, ?, ?,
                    (SELECT provider FROM keys WHERE id = ?2),
                    (SELECT coalesce(project, '') FROM keys WHERE id = ?2)
                )
                ON CONFLICT(provider, project, id) DO NOTHING""",
                (
                    entry.id,
                    entry.key.id,
                    entry.model,
                    entry.at.astimezone(UTC).isoformat(),
                    usage.inputs if usage else None,
                    usage.outputs if usage else None,
                    entry.cost,
                ),
            )

    def entries(self) -> list[LedgerEntry]:
        with self._connect() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                """SELECT r.id, r.model, r.instant, r.inputs, r.outputs, r.cost,
                k.id AS key_id, k.name, k.provider, k.project, k.mask
                FROM requests r JOIN keys k ON k.id = r.key_id ORDER BY r.rowid""",
            )
            return [_entry(row) for row in rows]


def _entry(row: sqlite3.Row) -> LedgerEntry:
    key = KeyRef(
        KeyId(row["key_id"]),
        row["name"],
        row["provider"],
        row["project"],
        row["mask"],
    )
    usage = None
    if row["inputs"] is not None:
        usage = Usage(row["inputs"], row["outputs"])
    return LedgerEntry(
        RequestId(row["id"]),
        key,
        row["model"],
        datetime.fromisoformat(row["instant"]),
        usage,
        row["cost"],
    )
