"""The Explanatory track's tests and RQ1's measures as Markdown reports."""

import json

import numpy as np
import polars as pl

from disprop.forecast.report import p_value, table
from disprop.fundamentals import H1_PREDICTED, h1_fit
from disprop.hypotheses import headline
from disprop.manifest import run_manifest
from disprop.sign_matrix import ROLES, SIGN_MATRIX
from disprop.steps.hypotheses import PSEUDO, REWIRED_SEEDS
from disprop.tables import Tables

BASIS_POINTS = 10_000
_VERDICTS = {
    "supported": "supported",
    "contradicted": "contradicted",
    "not_supported": "not supported",
    "not_estimated": "too few Events",
}
_OUTCOMES = {
    "transfer": "Transfer",
    "transfer_01": "Transfer over Day 0 and +1",
    "drift_5": "Drift over 5 sessions",
    "drift_20": "Drift over 20 sessions",
    "source_reaction": "Source reaction",
    "source_reaction_size": "Size of the Source reaction",
}


def _number(value: float | None, scale: float = 1.0, digits: int = 2) -> str:
    return "" if value is None else f"{value * scale:.{digits}f}"


def _line(row: dict) -> list[str]:
    joint = row["test"] == "joint"
    # A reaction's coefficient is a share of the Source's move, not a return.
    scale, digits = (1.0, 3) if row["term"] == "source_reaction" else (BASIS_POINTS, 2)
    return [
        " ".join(part for part in (row["role"], row["term"]) if part),
        _OUTCOMES[row["outcome"]],
        "" if joint else _number(row["estimate"], scale, digits),
        "" if joint else _number(row["se"], scale, digits),
        _number(row["statistic"]),
        "" if row["p_value"] is None else p_value(row["p_value"]),
        _VERDICTS[row["verdict"]],
    ]


_HEADER = ["Term", "Outcome", "Estimate (bp)", "Error (bp)", "t or F", "p", "Verdict"]


def _tests(tests: pl.DataFrame, *hypotheses: str) -> str:
    rows = tests.filter(pl.col("hypothesis").is_in(list(hypotheses)), pl.col("run") == "main")
    return table(_HEADER, [_line(row) for row in rows.iter_rows(named=True)])


def _matrix(tests: pl.DataFrame) -> str:
    """Every cell of the Sign matrix: the prediction, the estimate and whether it holds."""
    cells = {
        (row["term"], row["role"]): row
        for row in tests.filter(
            pl.col("hypothesis").str.starts_with("H3b"), pl.col("run") == "main"
        ).iter_rows(named=True)
    }

    def cell(row, role: str) -> str:
        predicted = row.predictions[ROLES.index(role)]
        found = cells.get((row.name, role))
        if found is None or found["estimate"] is None:
            return f"{predicted} (too few)"
        # Shown in the direction the row is stated in, as the prediction is.
        estimate = found["estimate"] * (1 if row.up else -1) * BASIS_POINTS
        mark = {"supported": " ✓", "contradicted": " ✗"}.get(found["verdict"], "")
        return f"{predicted}: {estimate:+.1f}{mark if predicted != '?' else ''}"

    return table(
        ["Shock", *(role.capitalize() for role in ROLES)],
        [[row.title, *(cell(row, role) for role in ROLES)] for row in SIGN_MATRIX],
    )


def _h1(tables: Tables) -> list[str]:
    if not tables.partitions("h1_panel"):
        return []
    panel = tables.read("h1_panel")
    if panel.filter(pl.col("role") == "supplier").height < 100:
        return []
    fit, p_values = h1_fit(panel)
    rows = [
        [
            row["term"].replace("_", " ").replace(" x ", " x "),
            f"{row['estimate']:.4f}",
            f"{row['se']:.4f}",
            f"{row['t']:.2f}",
            p_value(p_values[row["term"]]) + ", one-sided"
            if row["term"] in H1_PREDICTED
            else p_value(row["p_two_sided"]),
        ]
        for row in fit.table().iter_rows(named=True)
    ]
    return [
        "## H1: do Suppliers' sales follow their Customers'?",
        f"{fit.observations:,} supplier-side firms by quarter, linked pairs against Control pairs.",
        table(["Term", "Estimate", "Error", "t", "p"], rows),
    ]


def _aligned(row: dict) -> str:
    if row["estimate"] is None:
        return _VERDICTS[row["verdict"]]
    return f"{row['estimate'] * BASIS_POINTS:.2f} (t {row['statistic']:.1f})"


def _robustness(tests: pl.DataFrame) -> str:
    rows = []
    kept = tests.filter(pl.col("outcome").is_in(["transfer", "transfer_01"]))
    for (run,), group in kept.group_by("run", maintain_order=True):
        if run in ("holdout", "reidentified"):
            continue
        joint = group.filter(pl.col("hypothesis") == "H3c")
        if joint.is_empty() or joint.item(0, "statistic") is None:
            continue
        aligned = {
            row["role"]: row
            for row in group.filter(pl.col("hypothesis") == "H3 aligned").iter_rows(named=True)
        }
        rows.append(
            [
                str(run).replace("_", " "),
                f"{joint.item(0, 'observations'):,}",
                f"{joint.item(0, 'statistic'):.2f} ({p_value(joint.item(0, 'p_value'))})",
                *(_aligned(aligned[role]) if role in aligned else "" for role in ROLES),
            ]
        )
    header = ["Run", "Rows", "Content by role, F", *(f"{role.capitalize()} (bp)" for role in ROLES)]
    return table(header, rows)


def _placebos(tables: Tables, corpus: str, tests: pl.DataFrame) -> list[str]:
    """Where the real network's content effect lies among the placebos'."""
    main = tests.filter(
        pl.col("run") == "main", pl.col("outcome") == "transfer", pl.col("hypothesis") == "H3c"
    )
    if main.is_empty() or main.item(0, "statistic") is None:
        return []
    actual = float(main.item(0, "statistic"))
    lines = []
    done = [
        f"{corpus}-rewired_{seed}"
        for seed in REWIRED_SEEDS
        if tables.exists("placebo_tests", f"{corpus}-rewired_{seed}")
    ]
    if done:
        found = (
            tables.read("placebo_tests", done)
            .filter(pl.col("hypothesis") == "H3c")
            .get_column("statistic")
            .drop_nulls()
            .to_numpy()
        )
        if len(found):
            share = (1 + np.sum(found >= actual)) / (1 + len(found))
            lines.append(
                f"Rewired placebos: the content terms' F is {actual:.2f} on the real Links and "
                f"{np.median(found):.2f} in the median of {len(found)} rewired networks, "
                f"{share:.3f} of which, the real one among them, reach it."
            )
    pseudo = f"{corpus}-{PSEUDO}"
    if tables.exists("placebo_tests", pseudo):
        found = tables.read("placebo_tests", [pseudo]).filter(pl.col("hypothesis") == "H3c")
        if found.height and found.item(0, "statistic") is not None:
            lines.append(
                f"Pseudo-Events: moved to days without an Event, F is "
                f"{found.item(0, 'statistic'):.2f} ({p_value(found.item(0, 'p_value'))})."
            )
    alone = tests.filter(
        pl.col("hypothesis") == "Control pairs",
        pl.col("run") == "main",
        pl.col("outcome") == "transfer",
    )
    if alone.height and alone.item(0, "statistic") is not None:
        lines.append(
            f"Control pairs: the shocks alone, which the unlinked firms feel too, have an F of "
            f"{alone.item(0, 'statistic'):.2f} ({p_value(alone.item(0, 'p_value'))})."
        )
    return lines


def _portfolios(tables: Tables, partition: str) -> list[str]:
    found = tables.read("drift_portfolios", [partition])
    if found.is_empty():
        return []
    rows = [
        [
            f"{row['horizon']} sessions, {row['costs']}",
            f"{row['sessions']:,}",
            f"{row['positions']:.0f}",
            f"{row['mean'] * BASIS_POINTS:.2f}",
            f"{row['alpha'] * BASIS_POINTS:.2f}",
            f"{row['t']:.2f}",
        ]
        for row in found.iter_rows(named=True)
    ]
    header = ["Held", "Sessions", "Positions", "Mean a day (bp)", "Alpha a day (bp)", "t"]
    return ["### Calendar-time portfolios", table(header, rows)]


def explanatory_report(tables: Tables, partition: str) -> str:
    """Every pre-registered test of one span, whatever its result."""
    corpus = partition.split("-")[0]
    tests = tables.read("hypothesis_tests", [partition])
    bar = headline(tests.filter(pl.col("run") == "main"))
    sections = [
        "# The Explanatory track",
        "Every pre-registered hypothesis, whatever its result. Estimates are in basis points of "
        "return for each unit of signed intensity, a minor new statement, and for the Source "
        "reaction as a share of it; errors are clustered by "
        "Day 0 and by firm.",
        *_h1(tables),
        "## H2: does content explain the Source's own reaction?",
        _tests(tests, "H2a", "H2b"),
        "## H3a, H3c, H3d: does it reach the linked firms?",
        _tests(tests, "H3a", "H3c", "H3 aligned", "H3d"),
        "## H3b: the Sign matrix",
        "Each cell gives the prediction and the estimate in the stated direction; ✓ marks a cell "
        "that holds after false-discovery control, or is equivalent to no effect, and ✗ one that "
        "is significantly the other way.",
        _matrix(tests),
        f"{bar.filter(pl.col('hypothesis') == 'H3b').height} cells pass the bar for a headline "
        "claim (t above 3).",
        "## Placebos",
        *_placebos(tables, corpus, tests),
        "## Robustness",
        _robustness(tests),
        "## H3e: Drift",
        _tests(tests, "H3e"),
        *(_portfolios(tables, partition) if tables.exists("drift_portfolios", partition) else []),
    ]
    lookahead = tests.filter(pl.col("hypothesis") == "HL")
    if lookahead.height:
        sections += [
            "## HL: Lookahead",
            table(_HEADER, [_line(row) for row in lookahead.iter_rows(named=True)]),
        ]
    manifest = run_manifest(
        tables,
        {
            **{dataset: [corpus] for dataset in ("events", "event_pairs", "outcomes")},
            "hypothesis_tests": [partition],
        },
        corpus=corpus,
    )
    sections += ["## Run manifest", f"```json\n{json.dumps(manifest, indent=2)}\n```"]
    return "\n\n".join(section for section in sections if section) + "\n"


def network_report(tables: Tables) -> str:
    """RQ1's comparisons with XBRL's tagged customers and the baseline networks."""
    found = tables.read("network_quality")
    if found.is_empty():
        return "# The extracted network\n\nNo Link has been extracted yet.\n"
    overall = found.filter(pl.col("year").is_null())
    names = {
        ("tagged_customers", "found"): "Customers tagged in XBRL that the report's Links name",
        ("revenue_share", "within 1 point"): "Revenue shares within a point of the tagged one",
        ("similarity", "peers"): "Competitors that are product-similarity peers",
        ("similarity", "lift"): "How many times likelier than any two firms",
    }
    rows = [
        [
            names[row["measure"], row["part"]],
            f"{row['value']:.1f}" if row["part"] == "lift" else f"{row['value']:.1%}",
            f"{row['count']:,}",
        ]
        for row in overall.iter_rows(named=True)
    ]
    parts = {
        "same_sic3": "Industry code",
        "correlation_partner": "Return correlation",
        "product_peer": "Product similarity",
        "none": "None of them",
    }
    wide = found.filter(pl.col("measure") == "coverage").pivot(
        on="part", index=["link_type", "year", "count"], values="value"
    )
    held = [
        [
            f"{row['link_type'].capitalize()}, {row['year']}",
            f"{row['count']:,}",
            *(f"{row[part]:.1%}" for part in parts),
        ]
        for row in wide.sort("link_type", "year").iter_rows(named=True)
    ]
    return (
        "\n\n".join(
            [
                "# The extracted network",
                "## Against outside evidence",
                table(["Measure", "Value", "Pairs"], rows),
                "## Links that the baseline networks hold, at each year's end",
                table(["Links", "Number", *parts.values()], held),
            ]
        )
        + "\n"
    )
