"""Every trade of each security, put together from Alpaca's answers (spec 3.2).

A price query, a symbol as of a date, returns the history of the security that held the symbol
then, across its renames, and queries that return the same history found the same security (FB and
META). Three things keep an answer from being just that security's trades:

- Under a symbol that a second company took, the first one's trades come before the second's
  (`series_keys`).
- Where a share's identifier changed, as at a reverse split or a move to another country, the
  history is often cut, while the symbol traded on: Rite Aid's begins in April 2019, ArcelorMittal's
  in May 2017 and Neogen's ends in September 2022 (`completed`).
- A history can pause for months, when a company was delisted and listed again (Super Micro, Core
  Scientific), and run on after its end: under SHLD, Sears Holdings' carries zero-volume placeholder
  bars for two years and then the trades of an unrelated fund. So each spell of trading without
  such a pause is a security of its own (`spells`).

What the symbols of the ticker map traded in spells that no answer holds, such as Aspen Insurance's
AHL before it was bought in 2019 and listed again in 2025, completes them (`unfound`). Answers can
also end alike: those under DD hold the old DuPont's trades and then those of the DD that
DowDuPont became, which its own history carries as well (`repeats`).
"""

import hashlib
from collections.abc import Sequence
from datetime import date
from itertools import combinations

import polars as pl

from disprop.sessions import with_ordinals

# A spell of trading ends when more sessions than this pass without a trade.
MAX_IDLE_SESSIONS = 10
# A history is identified by its first bars, which stay fixed as the history grows daily.
KEY_BARS = 5
# How many of a history's last KEY_BARS trades another carries if it is the same one's: a vendor
# corrects single bars between fetches.
SAME_TAIL = 3
# The trades that a history must share with a symbol's own to have traded under it: shells trading
# 100 shares at $10 coincide on a session or two.
MIN_SHARED = 3
# The shortest spell that counts though no query found it.
MIN_SPELL = 20
# The share of a security's trades that a longer one must carry for the two to be the same.
CARRIED = 0.9
BAR = ["session", "close", "volume"]
PRICES = ["open", "high", "low", "close", "volume"]

type Query = tuple[str, date]


def _key(first: date, closes: list[int], volumes: list[int]) -> str:
    text = f"{first}|{closes}|{volumes}"
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _first_bars(bars: pl.LazyFrame) -> pl.DataFrame:
    """Each query's `start`, its number of `bars` with trades, and the `key` of its first ones.

    Closes enter the key as integers of a ten-thousandth, because floating-point values can format
    differently.
    """
    return (
        bars.sort("session")
        .group_by("symbol", "asof")
        .agg(
            pl.col("session").first().alias("start"),
            (pl.col("close") * 10_000).round().cast(pl.Int64).head(KEY_BARS).alias("closes"),
            pl.col("volume").head(KEY_BARS).alias("volumes"),
            # A delisted symbol's placeholder bars without trades go on for years.
            (pl.col("volume") > 0).sum().alias("bars"),
        )
        .collect()
        .with_columns(
            pl.struct("start", "closes", "volumes")
            .map_elements(
                lambda row: _key(row["start"], list(row["closes"]), list(row["volumes"])),
                return_dtype=pl.String,
            )
            .alias("key")
        )
        .select("symbol", "asof", "key", "start", "bars")
    )


def _carried(trades: pl.DataFrame) -> dict[Query, dict[Query, int]]:
    """How many of each query's last KEY_BARS trades every other query of its key carries."""
    query = ["key", "symbol", "asof"]
    tails = trades.sort("session").group_by(query, maintain_order=True).tail(KEY_BARS)
    found: dict[Query, dict[Query, int]] = {}
    for symbol, asof, by, by_asof, count in (
        tails.join(trades, on=["key", *BAR], suffix="_by")
        .group_by("symbol", "asof", "symbol_by", "asof_by")
        .len()
        .iter_rows()
    ):
        found.setdefault((symbol, asof), {})[by, by_asof] = count
    return found


def _partings(
    pairs: Sequence[tuple[Query, Query]], trades: pl.DataFrame
) -> dict[tuple[Query, Query], tuple[date, date]]:
    """For each pair of queries, the first trade of either after the last trade both carry."""
    listed = pl.DataFrame(
        [(*one, *other) for one, other in pairs],
        schema={"symbol": pl.String, "asof": pl.Date, "other": pl.String, "other_asof": pl.Date},
        orient="row",
    )
    pair = listed.columns
    bars = trades.select("symbol", "asof", *BAR)
    others = bars.rename({"symbol": "other", "asof": "other_asof"})
    parted = (
        listed.join(bars, on=["symbol", "asof"])
        .join(others, on=["other", "other_asof", *BAR])
        .group_by(pair)
        .agg(pl.col("session").max().alias("parted"))
    )

    def onward(side: pl.DataFrame, keys: list[str], name: str) -> pl.DataFrame:
        return (
            parted.join(side.select(*keys, "session"), on=keys)
            .filter(pl.col("session") > pl.col("parted"))
            .group_by(pair)
            .agg(pl.col("session").min().alias(name))
        )

    going_on = parted.join(onward(bars, ["symbol", "asof"], "goes_on"), on=pair, how="left").join(
        onward(others, ["other", "other_asof"], "other_goes_on"), on=pair, how="left"
    )
    return {
        ((symbol, asof), (other, other_asof)): (goes_on or date.max, other_goes_on or date.max)
        for symbol, asof, other, other_asof, goes_on, other_goes_on in going_on.select(
            *pair, "goes_on", "other_goes_on"
        ).iter_rows()
    }


def _branch_starts(alike: pl.DataFrame, trades: pl.DataFrame) -> dict[Query, date]:
    """Where the histories begin that leave another with the same first bars.

    `alike` holds queries that share their key with others and `trades` their traded bars. The
    shared beginning belongs to the history whose trading goes on first after they part, the
    longer of two that go on alike.
    """
    carried = _carried(trades)

    def carries(lead: Query, query: Query, count: int) -> bool:
        return carried.get(query, {}).get(lead, 0) >= min(SAME_TAIL, count)

    groups: list[tuple[list[tuple[Query, int]], list[Query]]] = []
    longest_first = alike.sort(
        "key", "bars", "asof", "symbol", descending=[False, True, True, True]
    )
    for _, group in longest_first.group_by("key", maintain_order=True):
        members = [
            ((symbol, asof), count)
            for symbol, asof, count in group.select("symbol", "asof", "bars").iter_rows()
        ]
        leads: list[Query] = []
        for query, count in members:
            if not any(carries(lead, query, count) for lead in leads):
                leads.append(query)
        if len(leads) > 1:
            groups.append((members, leads))
    pairs = [pair for _, leads in groups for pair in combinations(leads, 2)]
    partings = _partings(pairs, trades) if pairs else {}
    starts: dict[Query, date] = {}
    for members, leads in groups:
        main = leads[0]
        for lead in leads[1:]:
            goes_on, other_goes_on = partings.get((main, lead), (date.min, date.max))
            if other_goes_on < goes_on:
                main = lead
        for query, count in members:
            if carries(main, query, count):
                continue
            lead = next(one for one in leads if one != main and carries(one, query, count))
            if (main, lead) in partings:
                start = partings[main, lead][1]
            else:
                start = partings.get((lead, main), (date.max, date.max))[0]
            if start < date.max:
                starts[query] = start
    return starts


def series_keys(bars: pl.LazyFrame) -> pl.DataFrame:
    """Identify each query's history by its first bars, identical for one security.

    The start of a history does not change when later bars arrive or when partitions are fetched
    on different days, unlike its end. For some renames Alpaca returns the old ticker's history
    only up to the rename (WISH, renamed LOGC in 2024), so a key can hold histories of different
    lengths, and its longest is its representative.

    Under a symbol that a second company took, Alpaca strings the first one's trades before the
    second's, so two securities can start alike: DOW begins with the shares of Dow Chemical, which
    went on as DuPont's DD, and continues with those of Dow Inc. The history that breaks off then
    begins, `start`, with its first trade that the other does not carry.
    """
    query = ["symbol", "asof"]
    keys = _first_bars(bars)
    cut = keys
    while True:
        shared = keys.filter(pl.len().over("key") > 1)
        alike = shared.join(cut.select("key").unique(), on="key", how="semi")
        trades = (
            bars.filter(pl.col("volume") > 0)
            .join(alike.lazy().select(*query, "key", "start"), on=query)
            .filter(pl.col("session") >= pl.col("start"))
            .select("key", *query, *BAR)
            .collect()
        )
        starts = _branch_starts(alike, trades)
        if not starts:
            return keys.sort("key", "asof", "symbol")
        begun = pl.DataFrame(
            [(*one, start) for one, start in starts.items()],
            schema={"symbol": pl.String, "asof": pl.Date, "begun": pl.Date},
            orient="row",
        )
        cut = _first_bars(
            trades.lazy().join(begun.lazy(), on=query).filter(pl.col("session") >= pl.col("begun"))
        )
        keys = pl.concat([keys.join(cut, on=query, how="anti"), cut])


def _pauses(by: str | list[str]) -> pl.Expr:
    """Numbers the spells of sessions within `by`, over a frame sorted by `session_ordinal`."""
    pause = pl.col("session_ordinal").diff().over(by) > MAX_IDLE_SESSIONS + 1
    return pause.fill_null(False).cum_sum().over(by)


def symbol_runs(trades: pl.DataFrame, own: pl.DataFrame, by: str) -> pl.DataFrame:
    """The spells in which each history (`by`) traded under a symbol, the one whose own trades
    equal its own, with their `first` and `last` ordinals and sessions and how many trades are
    `shared`. `trades` holds bars with their `session_ordinal`."""
    return (
        trades.select(by, "session_ordinal", *BAR)
        .join(own.select("symbol", *BAR), on=BAR)
        .sort(by, "symbol", "session_ordinal")
        .with_columns(_pauses([by, "symbol"]).alias("run"))
        .group_by(by, "symbol", "run")
        .agg(
            pl.col("session_ordinal").min().alias("first"),
            pl.col("session_ordinal").max().alias("last"),
            pl.col("session").min().alias("first_session"),
            pl.col("session").max().alias("last_session"),
            pl.len().alias("shared"),
        )
        .filter(pl.col("shared") >= MIN_SHARED)
        .drop("run")
    )


def _loose(own: pl.DataFrame, runs: pl.DataFrame) -> pl.DataFrame:
    """The symbols' own trades in none of the spells in which a history traded under them."""
    covered = runs.sort("first").select(
        "symbol",
        pl.col("first").alias("session_ordinal"),
        pl.col("last").cum_max().over("symbol").alias("covered"),
    )
    return (
        own.sort("session_ordinal")
        .join_asof(covered, on="session_ordinal", by="symbol", check_sortedness=False)
        .filter(pl.col("covered").is_null() | (pl.col("session_ordinal") > pl.col("covered")))
        .drop("covered")
    )


def _continuation(
    runs: pl.DataFrame, ends: pl.DataFrame, loose: pl.DataFrame, *, backward: bool
) -> pl.DataFrame:
    """Each history's symbol's own trades that lead up to its first trade, or on from its last,
    without a pause. `ends` holds each history's first and last trades (`begins`, `ends`)."""
    # An answer can end with some days of leftover trades beside the symbol's own (Neogen's).
    near = (
        pl.col("first") <= pl.col("begins") + MAX_IDLE_SESSIONS
        if backward
        else pl.col("last") >= pl.col("ends") - MAX_IDLE_SESSIONS
    )
    edge = pl.col("begins" if backward else "ends")
    at_edge = (
        runs.join(ends, on="key")
        .filter(near)
        .sort("shared", "symbol", descending=[True, False])
        .unique("key", keep="first", maintain_order=True)
        .select("key", "symbol", edge.alias("edge"))
    )
    beyond = pl.col("session_ordinal") - pl.col("edge")
    distance = (-beyond if backward else beyond).alias("distance")
    step = pl.col("distance") - pl.col("distance").shift(1).over("key").fill_null(0)
    return (
        at_edge.join(loose, on="symbol")
        .with_columns(distance)
        .filter(pl.col("distance") > 0)
        .sort("key", "distance")
        .filter((step > MAX_IDLE_SESSIONS + 1).cum_sum().over("key") == 0)
        .drop("edge", "distance")
    )


def completed(
    trades: pl.DataFrame, own: pl.DataFrame, sessions: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Histories with the trades their symbols made right before and after them, and the symbols'
    own trades that belong to none.

    `trades` holds each history's bars with trades (key, session and PRICES) and `own` those made
    under each symbol itself (symbol instead of key).
    """
    trades = with_ordinals(trades, sessions, "session")
    own = with_ordinals(own, sessions, "session")
    runs = symbol_runs(trades, own, "key")
    loose = _loose(own, runs)
    ends = trades.group_by("key").agg(
        pl.col("session_ordinal").min().alias("begins"),
        pl.col("session_ordinal").max().alias("ends"),
    )
    added = pl.concat(
        [_continuation(runs, ends, loose, backward=backward) for backward in (True, False)]
    ).unique(["symbol", "session"], keep="first", maintain_order=True)
    columns = ["key", "session", "session_ordinal", *PRICES]
    return (
        pl.concat([trades.select(columns), added.select(columns)]),
        loose.join(added, on=["symbol", "session"], how="anti"),
    )


def unfound(loose: pl.DataFrame, listed: pl.Series) -> pl.DataFrame:
    """The spells that the ticker map's symbols (`listed`) traded in no history, each a history of
    its own, from the trades that `completed` leaves."""
    spell = ["symbol", "run"]
    runs = (
        loose.filter(pl.col("symbol").is_in(listed.unique().implode()))
        .sort("symbol", "session_ordinal")
        .with_columns(_pauses("symbol").alias("run"))
        .filter(pl.len().over(spell) >= MIN_SPELL)
    )
    if runs.is_empty():
        return pl.DataFrame(schema={"key": pl.String, **loose.drop("symbol").schema})
    asof = pl.col("session").min().over(spell).alias("asof")
    named = pl.format("{}/{}", "symbol", "run").alias("symbol")
    keys = _first_bars(runs.lazy().with_columns(asof).with_columns(named)).select(
        pl.col("symbol").alias("spell"), "key"
    )
    return (
        runs.with_columns(pl.format("{}/{}", "symbol", "run").alias("spell"))
        .join(keys, on="spell")
        .select("key", pl.exclude("key", "symbol", "run", "spell"))
    )


def spells(trades: pl.DataFrame) -> pl.DataFrame:
    """Each history's trades with the `security` they belong to: a new one after every pause."""
    return (
        trades.sort("key", "session_ordinal")
        .with_columns(pl.format("{}.{}", "key", _pauses("key")).alias("security"))
        .select("security", "session", *PRICES)
    )


def repeats(trades: pl.DataFrame) -> pl.DataFrame:
    """The securities whose trades a longer one carries, each with that one (security, carried_by).

    `trades` holds each security's bars with trades (security and BAR).
    """
    lengths = trades.group_by("security").agg(pl.len().alias("trades"))
    same = trades.select("security", *BAR).filter(pl.len().over(BAR) > 1)
    longer = pl.col("trades") < pl.col("trades_other")
    tied = pl.col("trades") == pl.col("trades_other")
    carried = (
        same.join(same, on=BAR, suffix="_other")
        .filter(pl.col("security") != pl.col("security_other"))
        .group_by("security", "security_other")
        .agg(pl.len().alias("shared"))
        .filter(pl.col("shared") >= MIN_SHARED)
        .join(lengths, on="security")
        .join(lengths, left_on="security_other", right_on="security", suffix="_other")
        .filter(
            pl.col("shared") >= CARRIED * pl.col("trades"),
            longer | (tied & (pl.col("security") > pl.col("security_other"))),
        )
        .sort("trades_other", "security_other", descending=[True, False])
        .unique("security", keep="first", maintain_order=True)
        .select("security", pl.col("security_other").alias("carried_by"))
    )
    while True:
        onward = carried.rename({"security": "carried_by", "carried_by": "further"})
        followed = carried.join(onward, on="carried_by", how="left")
        if followed.get_column("further").is_null().all():
            return carried.sort("security")
        carried = followed.select(
            "security", pl.coalesce("further", "carried_by").alias("carried_by")
        )
