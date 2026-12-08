"""Daily factor returns and market regime series (spec 3.1).

The Kenneth French data library publishes the Fama-French five factors and momentum as daily
returns in percent, rebuilt each month from CRSP and so revised over time; they enter only the
Drift outcome, which is computed after the Pre-registration freeze. FRED publishes VIX and Treasury
rates as daily closes, known only after each session, so features lag them by one session.
Both are downloaded as dated snapshots, with the raw files in the raw store.
"""

import io
import re
import zipfile
from datetime import UTC, datetime

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step

FRENCH_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{name}"
FRENCH_FILES = {
    "five_factors": "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip",
    "momentum": "F-F_Momentum_Factor_daily_CSV.zip",
}
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
# VIX for the regime; 10-year and 3-month Treasury yields for the rate level and term spread.
FRED_SERIES = ("VIXCLS", "DGS10", "DTB3")

FACTORS_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date(),
    "mkt_rf": pl.Float64(),
    "smb": pl.Float64(),
    "hml": pl.Float64(),
    "rmw": pl.Float64(),
    "cma": pl.Float64(),
    "rf": pl.Float64(),
    "mom": pl.Float64(),
}

FRED_SCHEMA: dict[str, pl.DataType] = {
    "series": pl.String(),
    "date": pl.Date(),
    "value": pl.Float64(),
}

_DATA_ROW = re.compile(r"^\s*(\d{8})\s*,(.*)$")


def parse_french(archive: bytes) -> pl.DataFrame:
    """The daily table of a French library CSV, with its header columns, as decimal returns."""
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        text = bundle.read(bundle.namelist()[0]).decode("latin-1")
    lines = text.splitlines()
    header = next(line for line in lines if line.startswith(","))
    columns = [name.strip().lower().replace("-", "_") for name in header.split(",")[1:]]
    rows = [
        [match.group(1), *(float(value) / 100 for value in match.group(2).split(","))]
        for line in lines
        if (match := _DATA_ROW.match(line))
    ]
    frame = pl.DataFrame(rows, schema=["date", *columns], orient="row")
    return frame.with_columns(pl.col("date").str.to_date("%Y%m%d"))


def _fetch(context: Context, url: str, key: str) -> bytes:
    content = context.http.get(url).content
    context.raw.put_bytes(source="factors", key=key, url=url, content=content)
    return content


def _french_factors(context: Context, partition: str) -> pl.DataFrame:
    tables = {
        name: parse_french(
            _fetch(context, FRENCH_URL.format(name=file), f"french/{partition}/{file}")
        )
        for name, file in FRENCH_FILES.items()
    }
    return (
        tables["five_factors"]
        .join(tables["momentum"], on="date", how="left")
        .select(FACTORS_SCHEMA.keys())
        .cast(pl.Schema(FACTORS_SCHEMA))
        .sort("date")
    )


def _fred_series(context: Context, partition: str) -> pl.DataFrame:
    frames = []
    for series in FRED_SERIES:
        url = FRED_URL.format(series=series)
        content = _fetch(context, url, f"fred/{partition}/{series}.csv")
        frame = pl.read_csv(content, infer_schema=False)
        date_column, value_column = frame.columns
        frames.append(
            frame.select(
                pl.lit(series).alias("series"),
                pl.col(date_column).str.to_date("%Y-%m-%d").alias("date"),
                # FRED marks days without a value with "." or an empty field.
                pl.col(value_column).cast(pl.Float64, strict=False).alias("value"),
            ).drop_nulls("value")
        )
    return pl.concat(frames).cast(pl.Schema(FRED_SCHEMA)).sort("series", "date")


def _today(_: Context) -> list[str]:
    return [datetime.now(UTC).date().isoformat()]


FRENCH_FACTORS = Step(
    name="french_factors",
    version="1",
    compute=_french_factors,
    partitions=_today,
    volatile=True,
    checks=(
        checks.schema(FACTORS_SCHEMA),
        checks.not_null("date", "mkt_rf", "smb", "hml", "rmw", "cma", "rf"),
        checks.unique("date"),
    ),
)

FRED_SERIES_STEP = Step(
    name="fred_series",
    version="1",
    compute=_fred_series,
    partitions=_today,
    volatile=True,
    checks=(
        checks.schema(FRED_SCHEMA),
        checks.not_null("series", "date", "value"),
        checks.unique("series", "date"),
    ),
)

STEPS = (FRENCH_FACTORS, FRED_SERIES_STEP)
