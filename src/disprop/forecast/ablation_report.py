"""The main forecaster against its ablations, the linear twin and the baselines (H4a to H4c), as a
Markdown report beside the autoencoder's (`report`)."""

from collections.abc import Sequence

import polars as pl

from disprop.forecast.attributions import GROUPS
from disprop.forecast.comparison import Span
from disprop.forecast.forecasters import CONTENT_ABLATIONS, FEATURES, NETWORK_ABLATIONS
from disprop.forecast.forecasts import Run
from disprop.forecast.portfolio_coverage import span_partition
from disprop.forecast.report import (
    SIGNIFICANCE,
    losses_table,
    manifest_block,
    p_value,
    periods_covered,
    rivals,
    table,
    task_title,
)
from disprop.forecast.tasks import PRIMARY
from disprop.tables import Tables

LARGEST_FEATURES = 15


def _worth(tests: pl.DataFrame, title: str, names: Sequence[str]) -> str | None:
    """What a part of the features is worth: the loss without it, in one sentence."""
    rows = tests.filter(
        pl.col("test") == "diebold_mariano",
        pl.col("loss") == "pinball",
        pl.col("against") == FEATURES.name,
        pl.col("forecaster").is_in(list(names)),
    )
    if rows.is_empty():
        return None
    beaten = [
        name
        for name, relative, p in rows.select("forecaster", "relative", "p_value").iter_rows()
        if relative > 0 and p < SIGNIFICANCE
    ]
    closest = rows.sort("relative").row(0, named=True)
    return (
        f"**{title}:** the main model has a significantly lower loss than {len(beaten)} of its "
        f"{rows.height} replacements; the closest one's loss is {closest['relative']:+.2%} away "
        f"({p_value(closest['p_value'])})."
    )


def _coverage(tests: pl.DataFrame) -> str:
    """The main model's coverage over all forecasts and the groups that miss it (H4a)."""
    own = tests.filter(pl.col("forecaster") == FEATURES.name)
    rows = []
    for (nominal,), level in own.group_by("nominal", maintain_order=True):
        overall = level.filter(pl.col("role").is_null()).row(0, named=True)
        groups = level.filter(pl.col("role").is_not_null())
        off = groups.filter(pl.col("coverage_p") < SIGNIFICANCE).height
        rows.append(
            [
                f"{nominal:.0%}",
                f"{overall['coverage']:.1%}",
                p_value(overall["coverage_p"]),
                p_value(overall["independence_p"]),
                f"{off} of {groups.height}",
                f"{groups.get_column('coverage').min():.1%} to "
                f"{groups.get_column('coverage').max():.1%}",
            ]
        )
    header = ["Range", "Coverage", "Test", "Independence", "Groups off at 5%", "Groups' coverage"]
    return table(header, rows)


def _importance(tables: Tables, span: Span) -> list[str]:
    """How much each feature group moves the median and the width, and the largest features."""
    runs = [Run(span.corpus, span.task, period, FEATURES).partition for period in span.periods]
    found = [run for run in runs if tables.exists("feature_importance", run)]
    if not found:
        return []
    importance = tables.read("feature_importance", found)
    if importance.is_empty():
        return []
    means = importance.group_by("feature", "group").agg(pl.col("median", "width").mean())
    totals = means.select(pl.col("median", "width").sum()).row(0)
    shares = {
        group: part.select(pl.col("median", "width").sum()).row(0)
        for (group,), part in means.group_by("group")
    }
    groups = [
        [
            group,
            *(f"{share / total:.0%}" for share, total in zip(shares[group], totals, strict=True)),
        ]
        for group in GROUPS
        if group in shares and all(totals)
    ]
    largest = means.sort("median", "feature", descending=[True, False]).head(LARGEST_FEATURES)
    return [
        "### What moves the forecasts",
        "Shares of the mean absolute TreeSHAP contribution to the median and to the 10-90% width.",
        table(["Feature group", "Median", "Width"], groups),
        table(
            ["Feature", "Group", "Median (bp)", "Width (bp)"],
            [
                [name, group, f"{median * 1e4:.2f}", f"{width * 1e4:.2f}"]
                for name, group, median, width in largest.select(
                    "feature", "group", "median", "width"
                ).iter_rows()
            ],
        ),
    ]


def _portfolios(tables: Tables, span: Span) -> list[str]:
    partition = span_partition(span.corpus, span.name)
    if not tables.exists("portfolio_coverage", partition):
        return []
    rows = [
        [
            f"{row['family'].capitalize()}, {row['nominal']:.0%}",
            f"{row['ranges']:,}",
            f"{row['coverage']:.1%}",
            f"{row['mean_width']:.2%}",
            p_value(row["coverage_p"]),
            "" if row["rejected"] is None else f"{row['rejected']:.0%} of {row['tested']}",
        ]
        for row in tables.read("portfolio_coverage", [partition]).iter_rows(named=True)
    ]
    if not rows:
        return []
    header = ["Portfolios", "Ranges", "Coverage", "Mean width", "Test", "Rejected alone"]
    return ["## Portfolio Impact ranges (H4c)", table(header, rows)]


def ablation_report(tables: Tables, spans: Sequence[Span]) -> str:
    """The report over some compared tasks of one corpus, over the same periods."""
    first = tables.read("forecast_scores", [spans[0].partition])
    years = first.filter(pl.col("split") == "year").get_column("part").sort()
    sections = [
        "# The main forecaster against its ablations and baselines",
        "Every forecaster forecasts the same outcomes of the same Events. "
        f"{periods_covered(spans[0].name, years[0], years[-1])} Losses are in basis points of "
        "return, averaged within each session first; lower is better.",
    ]
    for span in spans:
        scores, tests, coverage = (
            tables.read(name, [span.partition])
            for name in ("forecast_scores", "forecast_tests", "coverage_tests")
        )
        worths = [
            _worth(tests, "Content", [one.name for one in CONTENT_ABLATIONS]),
            _worth(tests, "Network", [one.name for one in NETWORK_ABLATIONS]),
        ]
        sections += [
            f"## {task_title(span.task)}{' (primary)' if span.task == PRIMARY else ''}",
            *(worth for worth in worths if worth),
            losses_table(scores, tests, rivals(span)),
            "### Coverage of the main model's ranges (H4a)",
            _coverage(coverage),
            *_importance(tables, span),
        ]
    sections += [
        *_portfolios(tables, spans[0]),
        "## Run manifest",
        manifest_block(tables, spans),
    ]
    return "\n\n".join(sections) + "\n"
