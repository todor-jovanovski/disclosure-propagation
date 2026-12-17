"""The state the server writes, in one SQLite file kept apart from the published serving database,
which every publish replaces: the user's holdings and watchlist, the devices that receive pushes,
the pushes sent, and the live pipeline's latest poll.

The API writes the holdings and the devices, and the live loop (`disprop live run`) the pushes
and its poll, each in short transactions, so the two processes share the file.
"""

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from disprop.api.models import Device, Holdings, LiveStatus, Position

_SCHEMA = """
    CREATE TABLE IF NOT EXISTS holdings (
        position INTEGER NOT NULL,
        cik INTEGER PRIMARY KEY,
        -- Null for a watched company.
        shares REAL CHECK (shares IS NULL OR shares > 0)
    );
    CREATE TABLE IF NOT EXISTS devices (
        push_token TEXT PRIMARY KEY,
        platform TEXT NOT NULL,
        registered_at TEXT NOT NULL,
        seen_at TEXT NOT NULL
    );
    -- One row for each message sent to a device; its ticket is checked for a receipt later.
    CREATE TABLE IF NOT EXISTS pushes (
        push_id INTEGER PRIMARY KEY AUTOINCREMENT,
        sent_at TEXT NOT NULL,
        push_token TEXT NOT NULL,
        ticket_id TEXT,
        -- 'sent' until its receipt says 'ok' or 'error'; 'error' at once when it was refused.
        status TEXT NOT NULL,
        error TEXT,
        checked_at TEXT
    );
    -- The updates a push has announced, so each one wakes the devices once.
    CREATE TABLE IF NOT EXISTS announced (
        update_id TEXT PRIMARY KEY,
        announced_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS live (
        name TEXT PRIMARY KEY,
        value TEXT
    );
"""


@contextmanager
def _connect(path: Path) -> Iterator[sqlite3.Connection]:
    """A connection whose block commits as one transaction."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as connection, connection:
        connection.executescript(_SCHEMA)
        yield connection


class HoldingsStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def read(self) -> Holdings:
        with _connect(self._path) as connection:
            rows = connection.execute(
                "SELECT cik, shares FROM holdings ORDER BY position"
            ).fetchall()
        return Holdings(
            holdings=[
                Position(cik=cik, shares=shares) for cik, shares in rows if shares is not None
            ],
            watchlist=[cik for cik, shares in rows if shares is None],
        )

    def replace(self, holdings: Holdings) -> None:
        """Replace the holdings and the watchlist, keeping their order."""
        rows = [(position.cik, position.shares) for position in holdings.holdings]
        rows += [(cik, None) for cik in holdings.watchlist]
        with _connect(self._path) as connection:
            connection.execute("DELETE FROM holdings")
            connection.executemany(
                "INSERT INTO holdings (position, cik, shares) VALUES (?, ?, ?)",
                [(index, cik, shares) for index, (cik, shares) in enumerate(rows)],
            )


class DeviceStore:
    """The devices whose app registered for pushes, by their push token."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def register(self, device: Device, now: datetime) -> None:
        """Add a device, or note that it is still there."""
        with _connect(self._path) as connection:
            connection.execute(
                """
                INSERT INTO devices (push_token, platform, registered_at, seen_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (push_token) DO UPDATE SET
                    platform = excluded.platform, seen_at = excluded.seen_at
                """,
                (device.push_token, device.platform, now.isoformat(), now.isoformat()),
            )

    def all(self) -> list[Device]:
        with _connect(self._path) as connection:
            rows = connection.execute(
                "SELECT push_token, platform FROM devices ORDER BY registered_at"
            ).fetchall()
        return [Device(push_token=token, platform=platform) for token, platform in rows]

    def remove(self, push_token: str) -> None:
        with _connect(self._path) as connection:
            connection.execute("DELETE FROM devices WHERE push_token = ?", (push_token,))


@dataclass(frozen=True)
class Push:
    push_id: int
    sent_at: datetime
    push_token: str
    ticket_id: str


class LiveState:
    """What the live loop records: the pushes it sent, the updates they announced, and its
    latest poll, which the API reports in its status."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def announced(self, update_ids: Sequence[str]) -> set[str]:
        """Those of the updates a push has announced already."""
        if not update_ids:
            return set()
        marks = ", ".join("?" * len(update_ids))
        with _connect(self._path) as connection:
            rows = connection.execute(
                f"SELECT update_id FROM announced WHERE update_id IN ({marks})", list(update_ids)
            ).fetchall()
        return {update_id for (update_id,) in rows}

    def last_push(self) -> datetime | None:
        with _connect(self._path) as connection:
            (sent_at,) = connection.execute("SELECT max(sent_at) FROM pushes").fetchone()
        return datetime.fromisoformat(sent_at) if sent_at else None

    def record_push(
        self,
        sent_at: datetime,
        update_ids: Sequence[str],
        tickets: Sequence[tuple[str, str | None, str | None]],
    ) -> None:
        """Record a push: each device's ticket, or why it was refused, and what it announced."""
        with _connect(self._path) as connection:
            connection.executemany(
                "INSERT INTO pushes (sent_at, push_token, ticket_id, status, error)"
                " VALUES (?, ?, ?, ?, ?)",
                [
                    (sent_at.isoformat(), token, ticket, "sent" if ticket else "error", error)
                    for token, ticket, error in tickets
                ],
            )
            connection.executemany(
                "INSERT OR IGNORE INTO announced (update_id, announced_at) VALUES (?, ?)",
                [(update_id, sent_at.isoformat()) for update_id in update_ids],
            )

    def awaiting_receipts(self, sent_before: datetime) -> list[Push]:
        """Pushes with a ticket but no receipt yet, sent before a moment."""
        with _connect(self._path) as connection:
            rows = connection.execute(
                "SELECT push_id, sent_at, push_token, ticket_id FROM pushes"
                " WHERE status = 'sent' AND sent_at < ? ORDER BY push_id",
                (sent_before.isoformat(),),
            ).fetchall()
        return [
            Push(push_id, datetime.fromisoformat(sent_at), token, ticket)
            for push_id, sent_at, token, ticket in rows
        ]

    def record_receipt(
        self, push_id: int, status: str, error: str | None, checked_at: datetime
    ) -> None:
        with _connect(self._path) as connection:
            connection.execute(
                "UPDATE pushes SET status = ?, error = ?, checked_at = ? WHERE push_id = ?",
                (status, error, checked_at.isoformat(), push_id),
            )

    def record_poll(self, polled_at: datetime, error: str | None) -> None:
        """Record a poll of EDGAR, and why it failed if it did."""
        with _connect(self._path) as connection:
            if error is None:
                connection.execute(
                    "INSERT OR REPLACE INTO live (name, value) VALUES ('polled_at', ?)",
                    (polled_at.isoformat(),),
                )
            connection.execute(
                "INSERT OR REPLACE INTO live (name, value) VALUES ('error', ?)", (error,)
            )

    def record_nightly(self, day: date) -> None:
        """Record the Eastern date whose nightly refresh is done, which a restart keeps."""
        with _connect(self._path) as connection:
            connection.execute(
                "INSERT OR REPLACE INTO live (name, value) VALUES ('nightly_on', ?)",
                (day.isoformat(),),
            )

    def nightly_on(self) -> date | None:
        with _connect(self._path) as connection:
            row = connection.execute("SELECT value FROM live WHERE name = 'nightly_on'").fetchone()
        return date.fromisoformat(row[0]) if row and row[0] else None

    def status(self) -> LiveStatus | None:
        """The latest poll and push, or None if the live loop has never run."""
        with _connect(self._path) as connection:
            values = dict(connection.execute("SELECT name, value FROM live").fetchall())
            latest = connection.execute(
                "SELECT sent_at, status, error FROM pushes"
                " WHERE sent_at = (SELECT max(sent_at) FROM pushes) ORDER BY push_id"
            ).fetchall()
        if not values.keys() - {"nightly_on"}:
            return None
        polled_at = values.get("polled_at")
        reached = any(status != "error" for _, status, _ in latest)
        return LiveStatus(
            polled_at=datetime.fromisoformat(polled_at) if polled_at else None,
            pushed_at=datetime.fromisoformat(latest[0][0]) if latest else None,
            error=values.get("error"),
            push_error=latest[0][2] if latest and not reached else None,
        )
