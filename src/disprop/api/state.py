"""The user's holdings and watchlist: the only state the API writes, kept in SQLite apart from the
published serving database, which every publish replaces."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from disprop.api.models import Holdings, Position


class HoldingsStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def read(self) -> Holdings:
        with self._connect() as connection:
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
        with self._connect() as connection:
            connection.execute("DELETE FROM holdings")
            connection.executemany(
                "INSERT INTO holdings (position, cik, shares) VALUES (?, ?, ?)",
                [(index, cik, shares) for index, (cik, shares) in enumerate(rows)],
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A connection whose block commits as one transaction."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path)) as connection, connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS holdings (
                    position INTEGER NOT NULL,
                    cik INTEGER PRIMARY KEY,
                    -- Null for a watched company.
                    shares REAL CHECK (shares IS NULL OR shares > 0)
                )
                """
            )
            yield connection
