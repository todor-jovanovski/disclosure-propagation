"""News headlines from Alpaca, a Context feed (spec 3.1, 16.1), one partition per month.

A month is fetched whole once; a forced run then fetches only what was published after its latest
headline, which is how the live loop keeps the current month fresh. Headlines never feed a model;
the app shows them, and one robustness run removes Targets with their own headline in the Source's
Announcement window, over the months that have headlines.
"""

from datetime import UTC, date, datetime, timedelta

import polars as pl

from disprop import checks
from disprop.headlines import COMPANY_HEADLINES_SCHEMA, NAME_KINDS, company_headlines
from disprop.pipeline import Context, Read, Step
from disprop.sources.alpaca import NEWS_SCHEMA
from disprop.steps.aliases import aliases_as_of
from disprop.steps.prices import alpaca_client

# The month of Alpaca's earliest article, from fiscal.ai.
FIRST_MONTH = date(2026, 4, 1)


def _month(partition: str) -> tuple[datetime, datetime]:
    """A month's first moment and the next month's, in UTC."""
    start = datetime.strptime(partition, "%Y-%m").replace(tzinfo=UTC)
    following = (start + timedelta(days=32)).replace(day=1)
    return start, following


def months(today: date) -> list[str]:
    """Every month with headlines, through the current one."""
    found, month = [], FIRST_MONTH
    while month <= today:
        found.append(month.strftime("%Y-%m"))
        month = (month + timedelta(days=32)).replace(day=1)
    return found


def _headlines(context: Context, partition: str) -> pl.DataFrame:
    start, following = _month(partition)
    previous = (
        context.tables.read("headlines", [partition])
        if context.tables.exists("headlines", partition)
        else pl.DataFrame(schema=NEWS_SCHEMA)
    )
    latest = previous.get_column("created_at").max()
    since = latest + timedelta(seconds=1) if isinstance(latest, datetime) else start
    until = min(following - timedelta(seconds=1), datetime.now(UTC))
    fetched = alpaca_client(context).news(since, until) if since <= until else previous.clear()
    return (
        pl.concat([previous, fetched])
        .unique("id", keep="last", maintain_order=True)
        .sort("created_at", "id")
    )


def _company_headlines_reads(_: Context, partition: str) -> dict[str, Read]:
    following = _month(partition)[1]
    return {
        "headlines": [partition],
        "aliases": aliases_as_of(following, kinds=NAME_KINDS, columns=["cik", "key"]),
    }


def _company_headlines(context: Context, partition: str) -> pl.DataFrame:
    following = _month(partition)[1]
    names = context.tables.select(
        "aliases", aliases_as_of(following, kinds=NAME_KINDS, columns=["cik", "key"])
    )
    return company_headlines(
        context.tables.read("headlines", [partition]), context.tables.read("listings"), names
    )


HEADLINES = Step(
    name="headlines",
    version="1",
    compute=_headlines,
    partitions=lambda _: months(datetime.now(UTC).date()),
    volatile=True,
    checks=(
        checks.schema(NEWS_SCHEMA),
        checks.not_null("id", "created_at", "headline"),
        checks.unique("id"),
    ),
)

COMPANY_HEADLINES = Step(
    name="company_headlines",
    version="1",
    compute=_company_headlines,
    partitions=lambda _: months(datetime.now(UTC).date()),
    inputs=("headlines", "listings", "aliases"),
    reads=_company_headlines_reads,
    checks=(
        checks.schema(COMPANY_HEADLINES_SCHEMA),
        checks.not_null("id", "cik", "symbol", "created_at"),
        checks.unique("id", "cik"),
    ),
)

STEPS = (HEADLINES, COMPANY_HEADLINES)
