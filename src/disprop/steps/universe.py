"""The Universe: the Listed firms eligible as Sources and Targets on each session (spec 3.2).

Each equity security's trading is attributed, session by session, to one of the companies whose
symbols found it (`disprop.ownership`). Funds and notes that a company's symbols found belong to no
company. Two securities can also carry the same trades, when Alpaca's history of a ticker runs on
into its next holder's, and each such trade belongs to one company. While a company holds a security
that its cover pages name as its shares, the others that they never do, preferred shares and notes
that only SEC's ticker file gave it, are none of its classes. Its primary class is the one with the
highest trailing dollar volume. A company is in the
Universe on a session when its primary class traded and, as of that session, it has a SIC code
that is not a blank check (6770), a commodity pool (6221) or a closed-end fund or unit trust
(6726), it is not an investment company, and it has filed with the SEC within 400 days, because a
security still trading long after its company stopped filing carries a reused ticker (SunGard's
SDS is now a ProShares fund, Blue Buffalo's BUFF an Innovator fund).

Market capitalization multiplies the latest share count reported before the session (the cover
page's, then the balance sheet's, then the weighted average for earnings per share) by the highest
price per ordinary share among the company's traded classes. That values a company with several
classes, whose share count is often a total in units of its most valuable class (Berkshire's in
Class A shares), and an ADS, whose price covers several ordinary shares, at the right scale.

Ordinary shares per traded share come from the cover page's title when it states a ratio, else
from the company's depositary program (Form F-6) known by then. A company without a program trades
its ordinary shares, unless its title calls the security a depositary share, which leaves the
ratio unknown.
"""

from datetime import date

import polars as pl

from disprop import checks
from disprop.depositary import ordinary_shares_per_ads
from disprop.ownership import stretches
from disprop.pipeline import Context, Step
from disprop.steps.listings import (
    REPORT_FORMS,
    cover_symbols,
    named_shares,
    normalize_symbol,
)

EXCLUDED_SIC = {"6770": "blank_check", "6221": "commodity_pool", "6726": "closed_end_fund"}
# Trailing sessions over which dollar volume picks a company's primary class.
PRIMARY_CLASS_WINDOW = 60
# A listed company files at least an annual report a year; a longer silence means it stopped.
MAX_FILING_GAP_DAYS = 400
NOT_FILING = "not_filing"
# Trades two companies' securities must share before one of them gives the shared sessions up;
# shells trading 100 shares at $10 can coincide on a session or two.
MIN_SHARED_TRADES = 3
# Share counts by preference when several are reported in one filing.
SHARE_CONCEPTS = {
    "EntityCommonStockSharesOutstanding": 0,
    "CommonStockSharesOutstanding": 1,
    "WeightedAverageNumberOfSharesOutstandingBasic": 2,
}

UNIVERSE_SCHEMA: dict[str, pl.DataType] = {
    "session": pl.Date(),
    "cik": pl.Int64(),
    "security": pl.String(),
    "symbol": pl.String(),
    "close": pl.Float64(),
    "volume": pl.Int64(),
    "ret": pl.Float64(),
    "dollar_volume": pl.Float64(),
    "shares": pl.Float64(),
    "ads_ratio": pl.Float64(),
    "market_cap": pl.Float64(),
    "sic": pl.String(),
    "sic_backfilled": pl.Boolean(),
    "in_universe": pl.Boolean(),
    "exclusion": pl.String(),
}


def session_owners(traded: pl.DataFrame, held: pl.DataFrame) -> pl.DataFrame:
    """The company each security's session belongs to, from its holders (security, cik, since)."""
    return (
        traded.select("security", "session")
        .sort("session")
        .join_asof(
            held.sort("since"),
            left_on="session",
            right_on="since",
            by="security",
            check_sortedness=False,
        )
        .select("security", "session", "cik")
        .drop_nulls("cik")
    )


def one_company_per_trade(
    owned: pl.DataFrame, traded: pl.DataFrame, evidence: pl.DataFrame
) -> pl.DataFrame:
    """Session owners without a company whose security only repeats another's trades then.

    Alpaca's history of a ticker can run on into the trades of the company that took it over or
    succeeded it under the same symbol, so two securities carry identical bars: the AA that Alcoa
    found in 2016 goes on as Alcoa Corporation's after the separation, while the old Alcoa became
    Arconic and later Howmet. Where securities of different companies share at least
    MIN_SHARED_TRADES trades, each shared session belongs to the company with the latest evidence
    of holding its security by then, and where that is a joint report's, to the one whose evidence
    goes on for longer. `owned` holds (security, session, cik), `traded` (security,
    session, close, volume) and `evidence` (security, cik, date).
    """
    trade = ["session", "close", "volume"]
    known = evidence.select("security", "cik", pl.col("date").alias("evidenced")).unique()
    latest = (
        owned.sort("session")
        .join_asof(
            known.sort("evidenced"),
            left_on="session",
            right_on="evidenced",
            by=["security", "cik"],
            check_sortedness=False,
        )
        .join(traded.select("security", *trade), on=["security", "session"])
    )
    shared = latest.filter(pl.col("cik").n_unique().over(trade) > 1)
    others = shared.select(*trade, pl.col("security").alias("other"), pl.col("cik").alias("by"))
    repeated = (
        shared.join(others, on=trade)
        .filter(pl.col("cik") != pl.col("by"))
        .filter(pl.len().over("security", "other") >= MIN_SHARED_TRADES)
        .select("security", "session")
        .unique()
    )
    contested = shared.join(repeated, on=["security", "session"]).join(
        known.group_by("security", "cik").agg(pl.col("evidenced").max().alias("last_evidenced")),
        on=["security", "cik"],
        how="left",
    )
    winners = (
        contested.sort("evidenced", "last_evidenced", "cik", descending=True, nulls_last=True)
        .unique(trade, keep="first", maintain_order=True)
        .select(*trade, pl.col("cik").alias("winner"))
    )
    losers = (
        contested.join(winners, on=trade)
        .filter(pl.col("cik") != pl.col("winner"))
        .select("security", "session", "cik")
    )
    return owned.join(losers, on=["security", "session", "cik"], how="anti")


def company_shares(owned: pl.DataFrame, traded: pl.DataFrame, named: pl.DataFrame) -> pl.DataFrame:
    """Session owners without the securities a company never names as its shares, on the sessions
    on which it holds one that it does.

    `owned` holds (security, session, cik), `traded` (security, symbol) and `named` the symbols
    that a company's cover pages name as shares (cik, symbol).
    """
    shares = (
        traded.select("security", "symbol")
        .unique()
        .join(named, on="symbol")
        .select("cik", "security", pl.lit(True).alias("named"))
        .unique()
    )
    return (
        owned.join(shares, on=["cik", "security"], how="left")
        .with_columns(pl.col("named").fill_null(False))
        .filter(pl.col("named") | ~pl.col("named").any().over("cik", "session"))
        .drop("named")
    )


def primary_classes(traded: pl.DataFrame, owned: pl.DataFrame) -> pl.DataFrame:
    """Each company's security with the highest dollar volume over the trailing sessions."""
    volume = (
        traded.sort("security", "session")
        .with_columns((pl.col("close") * pl.col("volume")).alias("dollar_volume"))
        .with_columns(
            pl.col("dollar_volume")
            .shift(1)
            .rolling_mean(PRIMARY_CLASS_WINDOW, min_samples=1)
            .over("security")
            .fill_null(pl.col("dollar_volume"))
            .alias("trailing_dollar_volume")
        )
    )
    return (
        volume.join(owned, on=["security", "session"])
        .sort(
            "cik",
            "session",
            "trailing_dollar_volume",
            "security",
            descending=[False, False, True, False],
        )
        .unique(["cik", "session"], keep="first")
        .drop("trailing_dollar_volume")
    )


def as_of(
    frame: pl.DataFrame,
    history: pl.DataFrame,
    on: str,
    by: str | list[str],
    value_columns: list[str],
) -> pl.DataFrame:
    """Join each row to the latest history row known strictly before its session's date.

    History rows carry `on` as the instant they became known; rows before any history take the
    first one and are flagged `<first value column>_backfilled`.
    """
    keys = [by] if isinstance(by, str) else by
    history = history.select(*keys, on, *value_columns).sort(on)
    left = frame.with_columns(
        pl.col("session").cast(pl.Datetime("us")).dt.replace_time_zone("UTC").alias("_at")
    ).sort("_at")
    known = left.join_asof(
        history,
        left_on="_at",
        right_on=on,
        by=keys,
        allow_exact_matches=False,
        check_sortedness=False,
    )
    first = history.unique(keys, keep="first").select(
        *keys, *[pl.col(column).alias(f"_first_{column}") for column in value_columns]
    )
    flag = f"{value_columns[0]}_backfilled"
    return (
        known.join(first, on=keys, how="left")
        .with_columns(pl.col(value_columns[0]).is_null().alias(flag))
        .with_columns(
            [pl.coalesce(column, f"_first_{column}").alias(column) for column in value_columns]
        )
        .drop("_at", on, *[f"_first_{column}" for column in value_columns])
    )


_DEPOSITARY_TITLE = r"(?i)depositary|\bADSs?\b|\bADRs?\b"


def _stated_ratio(title: str) -> float:
    """The ratio a cover-page title states, or NaN when it states none."""
    ratio = ordinary_shares_per_ads(title)
    return float("nan") if ratio is None else ratio


def ads_ratio_history(cover_pages: pl.DataFrame) -> pl.DataFrame:
    """Each cover page's title by company and symbol: its stated ratio and whether it names ADSs.

    The ratio is NaN where the title states none, which a depositary program may then supply.
    """
    return cover_pages.filter(pl.col("security_title").is_not_null()).select(
        "cik",
        pl.col("trading_symbol").map_elements(normalize_symbol, pl.String).alias("symbol"),
        pl.col("accepted_at").alias("known_at"),
        pl.col("security_title").map_elements(_stated_ratio, pl.Float64).alias("ads_ratio"),
        pl.col("security_title").str.contains(_DEPOSITARY_TITLE).alias("depositary_title"),
    )


def program_history(depositary_ratios: pl.DataFrame) -> pl.DataFrame:
    """Each company's depositary ratio from its F-6 filings; NaN where one states none readably.

    A filing without a readable ratio still shows that a program exists, so it leaves the ratio
    unknown rather than falling back to one ordinary share.
    """
    return depositary_ratios.select(
        "cik",
        pl.col("accepted_at").alias("known_at"),
        pl.col("ratio").fill_null(float("nan")).alias("program_ratio"),
    )


def share_history(facts: pl.DataFrame, filings: pl.DataFrame) -> pl.DataFrame:
    """Each company's reported share counts, timed by the acceptance of the reporting filing."""
    accepted = filings.select("accession", "accepted_at")
    return (
        facts.filter(
            pl.col("concept").is_in(list(SHARE_CONCEPTS)),
            pl.col("unit") == "shares",
            pl.col("value") > 0,
        )
        .join(accepted, on="accession", how="left")
        .with_columns(
            pl.coalesce(
                "accepted_at",
                # Filings outside the filings table are known by the end of their filing date.
                (
                    pl.col("filed").cast(pl.Datetime("us")) + pl.duration(days=1)
                ).dt.replace_time_zone("UTC"),
            ).alias("known_at"),
            pl.col("concept").replace_strict(SHARE_CONCEPTS).alias("preference"),
        )
        .sort(
            "cik",
            "known_at",
            "preference",
            pl.col("period_end"),
            descending=[False, False, False, True],
        )
        .unique(["cik", "known_at"], keep="first")
        .select("cik", "known_at", pl.col("value").alias("shares"))
    )


def build_universe(
    traded: pl.DataFrame,
    owned: pl.DataFrame,
    sic_history: pl.DataFrame,
    shares: pl.DataFrame,
    ads_ratios: pl.DataFrame,
    programs: pl.DataFrame,
    filed: pl.DataFrame,
    investment_companies: set[int],
) -> pl.DataFrame:
    """One row per company and session for its primary class, with membership and size.

    `traded` holds every traded session of every security (security, session, symbol, close,
    volume, ret); `owned` the company of each security's session (security, session, cik);
    `shares` dated share counts (cik, known_at, shares); `ads_ratios` dated cover-page titles
    (cik, symbol, known_at, ads_ratio, depositary_title); `programs` dated depositary ratios
    (cik, known_at, program_ratio); `filed` the acceptance of each filing (cik, known_at).
    """
    titled = as_of(
        traded.join(owned, on=["security", "session"]),
        ads_ratios,
        on="known_at",
        by=["cik", "symbol"],
        value_columns=["ads_ratio", "depositary_title"],
    )
    stated = pl.col("ads_ratio").is_not_null() & pl.col("ads_ratio").is_not_nan()
    has_program = pl.col("program_ratio").is_not_null()
    holdings = as_of(
        titled, programs, on="known_at", by="cik", value_columns=["program_ratio"]
    ).with_columns(
        pl.when(stated)
        .then(pl.col("ads_ratio"))
        .when(has_program & pl.col("program_ratio").is_not_nan())
        .then(pl.col("program_ratio"))
        # A program whose ratio cannot be read, or a depositary title without one: unknown.
        .when(has_program | pl.col("depositary_title").fill_null(False))
        .then(None)
        .otherwise(1.0)
        .alias("ads_ratio")
    )
    per_share = holdings.group_by("cik", "session").agg(
        (pl.col("close") / pl.col("ads_ratio")).max().alias("price_per_share"),
        pl.col("ads_ratio").is_null().any().alias("unknown_ratio"),
    )
    primary = primary_classes(traded, owned).join(
        holdings.select("security", "session", "ads_ratio"), on=["security", "session"], how="left"
    )
    with_shares = as_of(primary, shares, on="known_at", by="cik", value_columns=["shares"])
    with_sic = as_of(with_shares, sic_history, on="known_at", by="cik", value_columns=["sic"])
    with_filing = as_of(
        with_sic,
        filed.select("cik", "known_at", pl.col("known_at").alias("filed_at")),
        on="known_at",
        by="cik",
        value_columns=["filed_at"],
    )
    silence = pl.col("session").cast(pl.Datetime("us", "UTC")) - pl.col("filed_at")
    exclusion = (
        pl.when(pl.col("cik").is_in(sorted(investment_companies)))
        .then(pl.lit("investment_company"))
        .when(silence.dt.total_days() > MAX_FILING_GAP_DAYS)
        .then(pl.lit(NOT_FILING))
        .when(pl.col("sic").is_null())
        .then(pl.lit("no_sic"))
        .otherwise(pl.col("sic").replace_strict(EXCLUDED_SIC, default=None))
    )
    return (
        with_filing.join(per_share, on=["cik", "session"], how="left")
        .with_columns(
            pl.when(~pl.col("unknown_ratio") & ~pl.col("shares_backfilled"))
            .then(pl.col("shares") * pl.col("price_per_share"))
            .alias("market_cap"),
            exclusion.alias("exclusion"),
        )
        .with_columns(pl.col("exclusion").is_null().alias("in_universe"))
        .select(UNIVERSE_SCHEMA.keys())
        .cast(pl.Schema(UNIVERSE_SCHEMA))
        .sort("session", "cik")
    )


def _universe(context: Context, _: str) -> pl.DataFrame:
    snapshot = context.tables.read("sec_submissions").get_column("snapshot").max()
    if not isinstance(snapshot, date):
        raise RuntimeError("no submissions snapshot yet: run the sec_submissions step first")
    companies = context.tables.read("companies")
    symbol = pl.col("symbol").map_elements(normalize_symbol, pl.String)
    captures = pl.concat(
        [
            context.tables.read("archived_tickers").select(
                "cik",
                pl.col("ticker").alias("symbol"),
                pl.col("captured_at").dt.date().alias("date"),
            ),
            companies.select("cik", pl.col("tickers").alias("symbol"))
            .explode("symbol")
            .drop_nulls("symbol")
            .with_columns(pl.lit(snapshot).alias("date")),
        ]
    ).with_columns(symbol)
    filings = context.tables.read("filings").select("cik", "accession", "form", "accepted_at")
    reports = filings.filter(pl.col("form").is_in(REPORT_FORMS)).select(
        "cik", "accession", pl.col("accepted_at").dt.date().alias("date")
    )
    cover_pages = context.tables.read("cover_pages")
    securities = context.tables.read("securities").filter(pl.col("kind") == "equity")
    # Funds and notes found by a company's symbols are not its shares.
    matched = (
        context.tables.read("security_owners")
        .filter(pl.col("status") == "matched")
        .join(securities.select("security").unique(), on="security")
    )
    traded = context.tables.read("daily_returns").select(
        "security",
        "session",
        "symbol",
        "close",
        "volume",
        # A likely bad print keeps its session but not its return.
        pl.when(pl.col("suspect")).then(None).otherwise(pl.col("ret")).alias("ret"),
    )
    held, evidence = stretches(
        matched,
        securities,
        traded.join(securities, on="security", how="semi"),
        context.tables.read("sessions"),
        cover_symbols(cover_pages),
        captures,
        reports,
    )
    owned = one_company_per_trade(session_owners(traded, held), traded, evidence)
    owned = company_shares(owned, traded, named_shares(cover_pages))
    investment = set(
        companies.filter(pl.col("entity_type") == "investment").get_column("cik").to_list()
    )
    return build_universe(
        traded,
        owned,
        context.tables.read("sic_history").select("cik", "known_at", "sic"),
        share_history(context.tables.read("xbrl_facts"), filings),
        ads_ratio_history(cover_pages),
        program_history(context.tables.read("depositary_ratios")),
        filings.select("cik", pl.col("accepted_at").alias("known_at")),
        investment,
    )


UNIVERSE = Step(
    name="universe",
    version="10",
    compute=_universe,
    partitions=lambda _: ["all"],
    inputs=(
        "daily_returns",
        "security_owners",
        "securities",
        "sessions",
        "cover_pages",
        "depositary_ratios",
        "archived_tickers",
        "companies",
        "filings",
        "sec_submissions",
        "sic_history",
        "xbrl_facts",
    ),
    checks=(
        checks.schema(UNIVERSE_SCHEMA),
        checks.not_null("session", "cik", "security", "close", "in_universe"),
        checks.unique("cik", "session"),
    ),
)

STEPS = (UNIVERSE,)
