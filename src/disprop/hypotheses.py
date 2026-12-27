"""The Explanatory track's tests of the hypotheses (spec 10; docs/preregistration.md).

The panel holds one row per Event and measured firm: every Target, with each role it has, and the
first three qualifying control firms of each Target. A firm linked to the Source in two roles
moved once, so it is one row with both.

H3's regression explains a firm's outcome by the Event's shocks and the Source reaction, each alone
and by role. The industry-by-Day-0 effect and the shocks alone, which reach the control firms too,
take up what a disclosure does to a Target's whole industry, so a role's terms measure what the Link
adds. H2's regressions explain the Source's own reaction, with its industry by quarter absorbed.

- H2a: do the shocks explain the Source reaction beyond SUE, the revenue surprise and guidance?
- H2b: does an Event of new statements move its Source more than one of as many reiterated ones?
- H3a: do Targets move with the Source reaction beyond their industry, by role?
- H3b: does each Sign matrix cell have its sign, or, where none is predicted, no effect?
- H3c: do the shocks by role explain Transfer, and Drift, beyond the Source reaction?
- H3d: does Transfer along the predicted sign grow with Dependency and Input specificity?
- H3e: does Drift follow the predicted sign?
- HL: is Transfer along the predicted sign weaker in the Final holdout?

`aligned` is the sum of a Target's shocks, each with the sign the matrix predicts for its role.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np
import polars as pl

from disprop.dependency import customer_dependency, supplier_dependency
from disprop.explanatory import (
    HEADLINE_T,
    Fit,
    benjamini_hochberg,
    equivalence_margin,
    fe_ols,
    one_sided_p,
    tost_p,
    wald_test,
)
from disprop.forecast.content import GUIDANCE_COLUMNS, SURPRISE_COLUMNS
from disprop.intensities import SHOCKS, TIMINGS, components, shock_components
from disprop.pairs import CONTROLS
from disprop.preregistration import FINAL_HOLDOUT_START
from disprop.sign_matrix import ACQUIRES_COMPETITOR, ROLES, SIGN_MATRIX, TERMS, UNPREDICTED

# A term is estimated only from at least this many Events that state its shock.
MIN_EVENTS = 30
FALSE_DISCOVERY_RATE = 0.05
FIRM_CONTROLS = ("log_market_cap", "beta", "amihud_60")
CONNECTIONS = ("same_sic3", "correlation_partner", "product_peer")

PANEL_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "source_cik": pl.Int64(),
    "cik": pl.Int64(),
    "day0": pl.Date(),
    **{role: pl.Boolean() for role in ROLES},
    # In percent of the Supplier's revenue, and from 0.25 to 1; zero where not stated.
    "supplier_dependency": pl.Float64(),
    "customer_dependency": pl.Float64(),
    "specific": pl.Boolean(),
    "own_event": pl.Boolean(),
    "own_filing": pl.Boolean(),
    "own_headline": pl.Boolean(),
    "qualified": pl.Boolean(),
    "traded_day0": pl.Boolean(),
    "sic3": pl.String(),
    "sic4": pl.String(),
    "size_group": pl.Int8(),
    **{name: pl.Float64() for name in FIRM_CONTROLS},
    **{name: pl.Boolean() for name in CONNECTIONS},
    "source_reaction": pl.Float64(),
    "transfer": pl.Float64(),
    "transfer_01": pl.Float64(),
    "drift_5": pl.Float64(),
    "drift_20": pl.Float64(),
}

TESTS_SCHEMA: dict[str, pl.DataType] = {
    "hypothesis": pl.String(),
    # The regression: `main` or a robustness run.
    "run": pl.String(),
    "outcome": pl.String(),
    "term": pl.String(),
    "role": pl.String(),
    # two_sided, positive, negative, equivalence or joint.
    "test": pl.String(),
    "estimate": pl.Float64(),
    "se": pl.Float64(),
    # The t statistic, or F for a joint test.
    "statistic": pl.Float64(),
    "p_value": pl.Float64(),
    # Benjamini and Hochberg's, across the cells with a predicted sign.
    "q_value": pl.Float64(),
    "margin": pl.Float64(),
    "terms": pl.Int32(),
    "observations": pl.Int64(),
    "events": pl.Int64(),
    "clusters": pl.Int64(),
    # supported, contradicted, not_supported or, for a term with too few Events, not_estimated.
    "verdict": pl.String(),
}


@dataclass(frozen=True)
class Run:
    """One specification of H3's regression."""

    name: str
    outcome: str = "transfer"
    # Rows it keeps besides those with an outcome.
    keep: pl.Expr = pl.col("qualified") & ~pl.col("own_event")
    industry: str = "sic3"
    # Shocks counted by both timings, or by one.
    timing: str | None = None
    # Each shock as its sign alone.
    signs: bool = False


def _more(name: str, condition: pl.Expr) -> Run:
    return replace(MAIN, name=name, keep=MAIN.keep & condition)


MAIN = Run("main")
ROBUSTNESS: tuple[Run, ...] = (
    Run("day_0_and_1", outcome="transfer_01"),
    *(_more(f"size_tercile_{tercile}", pl.col("size_group") == tercile) for tercile in (1, 2, 3)),
    Run("below_5_dollars", keep=pl.col("traded_day0") & ~pl.col("own_event")),
    _more("no_own_filing", ~pl.col("own_filing")),
    _more("no_own_headline", ~pl.col("own_headline").fill_null(True)),
    Run("sic4", industry="sic4"),
    *(Run(f"only_{timing}", timing=timing) for timing in TIMINGS),
    Run("shock_signs", signs=True),
)
# Drift keeps Targets with an Event of their own, flagged by a control.
DRIFT: tuple[Run, ...] = tuple(
    Run("main", outcome=outcome, keep=pl.col("qualified")) for outcome in ("drift_5", "drift_20")
)


def shock_table(content: pl.DataFrame, acquisitions: pl.DataFrame, run: Run = MAIN) -> pl.DataFrame:
    """Each Event's intensity in every term (`event_id` and `TERMS`).

    `content` holds the Events' content components, `acquisitions` the weight of each Event's
    statements that the Source acquires a Competitor (`event_id`, `acquires_competitor`), which
    then no longer count among its other acquisitions.
    """

    def weighted(shock: str) -> pl.Expr:
        timed = (
            run.timing is not None and f"net_{shock}_{run.timing}_minor_novel" in content.columns
        )
        weights = components(f"{shock}_{run.timing}") if timed else shock_components(shock)
        return pl.sum_horizontal(
            pl.col(column).cast(pl.Float64) * weight for column, weight in weights.items()
        )

    shocks = content.select("event_id", *(weighted(shock).alias(shock) for shock in SHOCKS)).join(
        acquisitions, on="event_id", how="left"
    )
    acquired = pl.col(ACQUIRES_COMPETITOR).fill_null(0.0)
    table = shocks.with_columns(
        acquired,
        (pl.col("corporate_control_acquirer") - acquired)
        .clip(0.0)
        .alias("corporate_control_acquirer"),
    ).select(
        "event_id",
        *(pl.sum_horizontal(*row.shocks).alias(row.name) for row in SIGN_MATRIX),
        *UNPREDICTED,
    )
    return table.with_columns(pl.col(TERMS).sign()) if run.signs else table


def aligned_columns() -> list[pl.Expr]:
    """For each role, the sum of the shocks with the sign the Sign matrix predicts for it."""
    return [
        pl.sum_horizontal(
            pl.lit(0.0),
            *(
                pl.col(row.name) * sign
                for row in SIGN_MATRIX
                if (sign := row.predicted(role)) not in (None, 0)
            ),
        ).alias(f"aligned_{role}")
        for role in ROLES
    ]


@dataclass(frozen=True)
class Design:
    """A regression ready to fit: its terms by name, and which are left out for too few Events."""

    y: np.ndarray
    x: np.ndarray
    names: list[str]
    fixed_effect: np.ndarray
    clusters: list[np.ndarray]
    events: int
    left_out: frozenset[str]

    @property
    def testable(self) -> bool:
        """Whether more rows share a fixed-effect group than there are terms to estimate."""
        _, counts = np.unique(self.fixed_effect, return_counts=True)
        shared = counts[counts > 1]
        return int(shared.sum()) > len(self.names) + len(shared)

    def fit(self, without: Iterable[str] = ()) -> Fit:
        dropped = set(without)
        kept = [index for index, name in enumerate(self.names) if name not in dropped]
        x = self.x if len(kept) == len(self.names) else self.x[:, kept]
        return fe_ols(
            self.y, x, [self.names[index] for index in kept], self.fixed_effect, self.clusters
        )


class _Columns:
    """A design's columns as they are added, and the terms left out of it."""

    def __init__(self, events: pl.Series) -> None:
        self.events = events
        self.names: list[str] = []
        self.values: list[np.ndarray] = []
        self.left_out: list[str] = []

    def add(self, name: str, values: np.ndarray) -> None:
        self.names.append(name)
        self.values.append(np.nan_to_num(values.astype(np.float32)))

    def add_stated(self, name: str, values: np.ndarray) -> None:
        """A term that is estimated only if enough Events have it."""
        stated = self.events.filter(pl.Series(np.asarray(values) != 0))
        if stated.n_unique() < MIN_EVENTS:
            self.left_out.append(name)
        else:
            self.add(name, values)

    def matrix(self) -> np.ndarray:
        return np.column_stack(self.values)


def _rows(panel: pl.DataFrame, shocks: pl.DataFrame, run: Run) -> pl.DataFrame:
    return panel.filter(
        run.keep,
        pl.col(run.outcome).is_not_null(),
        pl.col("source_reaction").is_not_null(),
        pl.col(run.industry).is_not_null(),
    ).join(shocks, on="event_id")


def _filled(values: pl.Series) -> np.ndarray:
    """A control's values with the mean where one is unknown."""
    numbers = values.cast(pl.Float64)
    mean = numbers.mean()
    return numbers.fill_null(mean if isinstance(mean, float) else 0.0).to_numpy()


def _controls(columns: _Columns, rows: pl.DataFrame, run: Run) -> None:
    for name in (*FIRM_CONTROLS, *CONNECTIONS):
        columns.add(name, _filled(rows.get_column(name)))
    if run.outcome.startswith("drift"):
        columns.add("own_event", rows.get_column("own_event").to_numpy())
        columns.add("own_move", rows.get_column("transfer").cast(pl.Float64).to_numpy())


def _role(rows: pl.DataFrame, role: str) -> np.ndarray:
    return rows.get_column(role).to_numpy().astype(np.float32)


def _design(rows: pl.DataFrame, columns: _Columns, run: Run) -> Design:
    return Design(
        rows.get_column(run.outcome).to_numpy(),
        columns.matrix(),
        columns.names,
        (rows.get_column(run.industry) + "|" + rows.get_column("day0").cast(pl.String)).to_numpy(),
        [rows.get_column("day0").to_physical().to_numpy(), rows.get_column("cik").to_numpy()],
        rows.get_column("event_id").n_unique(),
        frozenset(columns.left_out),
    )


def cell_design(panel: pl.DataFrame, shocks: pl.DataFrame, run: Run = MAIN) -> Design:
    """The regression with every shock, alone (`all:<term>`) and by role (`<role>:<term>`)."""
    rows = _rows(panel, shocks, run)
    columns = _Columns(rows.get_column("event_id"))
    reaction = rows.get_column("source_reaction").to_numpy()
    columns.add("source_reaction", reaction)
    for role in ROLES:
        columns.add(role, _role(rows, role))
        columns.add(f"{role}:source_reaction", _role(rows, role) * reaction)
    for term in TERMS:
        values = rows.get_column(term).to_numpy()
        columns.add_stated(f"all:{term}", values)
        for role in ROLES:
            columns.add_stated(f"{role}:{term}", _role(rows, role) * values)
    _controls(columns, rows, run)
    return _design(rows, columns, run)


def aligned_design(
    panel: pl.DataFrame, shocks: pl.DataFrame, run: Run = MAIN, moderators: Sequence[str] = ()
) -> Design:
    """The regression on each role's aligned shocks, and those times each moderator's column."""
    rows = _rows(panel, shocks, run).with_columns(aligned_columns())
    columns = _Columns(rows.get_column("event_id"))
    reaction = rows.get_column("source_reaction").to_numpy()
    columns.add("source_reaction", reaction)
    aligned = {role: rows.get_column(f"aligned_{role}").to_numpy() for role in ROLES}
    for role in ROLES:
        columns.add(role, _role(rows, role))
        columns.add(f"{role}:source_reaction", _role(rows, role) * reaction)
        columns.add_stated(f"all:aligned_{role}", aligned[role])
        columns.add_stated(f"{role}:aligned", _role(rows, role) * aligned[role])
    if "dependency" in moderators:
        for role in ("supplier", "customer"):
            level = rows.get_column(f"{role}_dependency").to_numpy() * _role(rows, role)
            columns.add(f"{role}:dependency", level)
            columns.add_stated(f"{role}:aligned x dependency", level * aligned[role])
        supply = np.zeros(rows.height)
        for row in SIGN_MATRIX:
            if row.name.startswith("supply_"):
                supply += rows.get_column(row.name).to_numpy() * (row.predicted("customer") or 0)
        specific = rows.get_column("specific").to_numpy() * _role(rows, "customer")
        columns.add("customer:specific", specific)
        columns.add_stated("customer:supply", _role(rows, "customer") * supply)
        columns.add_stated("customer:supply x specific", specific * supply)
    if "holdout" in moderators:
        later = (rows.get_column("day0") >= FINAL_HOLDOUT_START).to_numpy().astype(np.float32)
        for role in ROLES:
            columns.add(f"{role}:holdout", _role(rows, role) * later)
        _moderate(columns, rows, aligned, "holdout", later)
    if "reidentified" in moderators:
        known = rows.get_column("reidentified").cast(pl.Float64).fill_null(0.0).to_numpy()
        _moderate(columns, rows, aligned, "reidentified", known)
    _controls(columns, rows, run)
    return _design(rows, columns, run)


def _moderate(
    columns: _Columns,
    rows: pl.DataFrame,
    aligned: Mapping[str, np.ndarray],
    name: str,
    by: np.ndarray,
) -> None:
    for role in ROLES:
        columns.add_stated(f"all:aligned_{role} x {name}", aligned[role] * by)
        columns.add_stated(f"{role}:aligned x {name}", _role(rows, role) * aligned[role] * by)


class _Results:
    """Rows of the `hypothesis_tests` table."""

    def __init__(self, run: str, outcome: str) -> None:
        self.run, self.outcome = run, outcome
        self.rows: list[dict[str, object]] = []

    def add(
        self, hypothesis: str, term: str, design: Design, fit: Fit | None, **more: object
    ) -> None:
        role, _, name = term.rpartition(":")
        self.rows.append(
            {
                "hypothesis": hypothesis,
                "run": self.run,
                "outcome": self.outcome,
                "term": name,
                "role": role or None,
                "observations": None if fit is None else fit.observations,
                "clusters": None if fit is None else fit.df + 1,
                "events": design.events,
                **more,
            }
        )

    def coefficient(
        self, hypothesis: str, term: str, design: Design, fit: Fit, sign: int | None
    ) -> None:
        """A coefficient's test: two-sided without a predicted sign, else one-sided."""
        if term in design.left_out:
            self.add(hypothesis, term, design, None, test="none", verdict="not_estimated")
            return
        index = fit.names.index(term)
        estimate, statistic = float(fit.coefficients[index]), float(fit.t_values[index])
        if sign is None:
            p_value = 2 * min(one_sided_p(fit, term, 1), one_sided_p(fit, term, -1))
        else:
            p_value = one_sided_p(fit, term, sign)
        self.add(
            hypothesis,
            term,
            design,
            fit,
            test={None: "two_sided", 1: "positive", -1: "negative"}[sign],
            estimate=estimate,
            se=float(fit.standard_errors[index]),
            statistic=statistic,
            p_value=p_value,
            verdict=_verdict(statistic, p_value, sign),
        )

    def joint(
        self, hypothesis: str, name: str, terms: Sequence[str], design: Design, fit: Fit
    ) -> None:
        if not terms:
            self.add(hypothesis, name, design, None, test="joint", terms=0, verdict="not_estimated")
            return
        statistic, p_value = wald_test(fit, terms)
        self.add(
            hypothesis,
            name,
            design,
            fit,
            test="joint",
            statistic=statistic,
            p_value=p_value,
            terms=len(terms),
            verdict="supported" if p_value < 0.05 else "not_supported",
        )

    def table(self) -> pl.DataFrame:
        return pl.DataFrame(self.rows, schema=TESTS_SCHEMA)


def _verdict(statistic: float, p_value: float, sign: int | None) -> str:
    if p_value < 0.05:
        return "supported"
    if sign is not None and statistic * sign < -1.96:
        return "contradicted"
    return "not_supported"


def _cells(results: _Results, design: Design, fit: Fit) -> None:
    """H3b: every cell of the Sign matrix, tested as its prediction asks."""
    predicted: list[tuple[str, int]] = []
    zeros: list[str] = []
    for row in SIGN_MATRIX:
        for role in ROLES:
            term, sign = f"{role}:{row.name}", row.predicted(role)
            if term in design.left_out:
                results.add("H3b", term, design, None, test="none", verdict="not_estimated")
            elif sign is None:
                results.coefficient("H3b exploratory", term, design, fit, None)
            elif sign == 0:
                zeros.append(term)
            else:
                predicted.append((term, sign))
    start = len(results.rows)
    for term, sign in predicted:
        results.coefficient("H3b", term, design, fit, sign)
    cells = results.rows[start:]
    if cells:
        q_values = benjamini_hochberg([float(str(cell["p_value"])) for cell in cells])
        for cell, q_value in zip(cells, q_values, strict=True):
            cell["q_value"] = float(q_value)
            if cell["verdict"] == "supported" and q_value >= FALSE_DISCOVERY_RATE:
                cell["verdict"] = "not_supported"
    for term in zeros:
        role = term.partition(":")[0]
        # The margin is a tenth of the mean absolute estimate of the role's predicted cells.
        others = [
            float(fit.coefficients[fit.names.index(one)])
            for one, _ in predicted
            if one.startswith(f"{role}:")
        ]
        if not others:
            results.add("H3b no effect", term, design, None, test="none", verdict="not_estimated")
            continue
        margin = equivalence_margin(others)
        index = fit.names.index(term)
        p_value = tost_p(fit, term, margin)
        results.add(
            "H3b no effect",
            term,
            design,
            fit,
            test="equivalence",
            estimate=float(fit.coefficients[index]),
            se=float(fit.standard_errors[index]),
            statistic=float(fit.t_values[index]),
            p_value=p_value,
            margin=margin,
            verdict="supported" if p_value < 0.05 else "not_supported",
        )


def content_terms(design: Design, roles: Sequence[str] = ROLES) -> list[str]:
    """The names of the shocks' terms by role."""
    return [
        name
        for name in design.names
        if (role := name.partition(":")[0]) in roles and name.partition(":")[2] in TERMS
        if role != name
    ]


def propagation_tests(
    panel: pl.DataFrame, shocks: pl.DataFrame, run: Run, *, details: bool = True
) -> pl.DataFrame:
    """H3a to H3d for Transfer, or H3c and H3e for Drift, of one specification.

    Without `details` only the joint content test and the aligned shocks are computed, which is
    what the placebos compare.
    """
    results = _Results(run.name, run.outcome)
    drift = run.outcome.startswith("drift")
    design = cell_design(panel, shocks, run)
    if not design.testable:
        return results.table()
    fit = design.fit()
    content = content_terms(design)
    if details and not drift:
        # H3a reads the model without content, where the Source reaction stands for it.
        shocks_alone = [f"all:{term}" for term in TERMS]
        plain = design.fit(without=[*content, *shocks_alone])
        reactions = [f"{role}:source_reaction" for role in ROLES]
        results.joint("H3a", "source_reaction by role", reactions, design, plain)
        for term in reactions:
            results.coefficient("H3a", term, design, plain, None)
    results.joint("H3c", "content by role", content, design, fit)
    if details:
        alone = [name for name in design.names if name.startswith("all:")]
        # The control firms' own response: what the placebo of unlinked firms shows.
        results.joint("Control pairs", "content alone", alone, design, fit)
        if not drift:
            _cells(results, design, fit)
    moderators = ("dependency",) if details and not drift else ()
    aligned = aligned_design(panel, shocks, run, moderators)
    aligned_fit = aligned.fit()
    hypothesis = "H3e" if drift else "H3 aligned"
    for role in ROLES:
        results.coefficient(hypothesis, f"{role}:aligned", aligned, aligned_fit, 1)
    if moderators:
        for term in (
            "supplier:aligned x dependency",
            "customer:aligned x dependency",
            "customer:supply x specific",
        ):
            results.coefficient("H3d", term, aligned, aligned_fit, 1)
    return results.table()


def moderated_tests(panel: pl.DataFrame, shocks: pl.DataFrame, moderator: str) -> pl.DataFrame:
    """HL: whether each role's aligned Transfer is weaker in the Final holdout (`holdout`), or
    differs for Events whose Source the model recognized through Masking (`reidentified`)."""
    results = _Results(moderator, MAIN.outcome)
    design = aligned_design(panel, shocks, MAIN, (moderator,))
    if not design.testable:
        return results.table()
    fit = design.fit()
    every = [f"{role}:aligned x {moderator}" for role in ROLES]
    terms = [term for term in every if term not in design.left_out]
    if not terms:
        return results.table()
    results.joint("HL", f"aligned x {moderator} by role", terms, design, fit)
    # A joint test that finds no difference is what HL claims.
    joint = results.rows[-1]
    joint["verdict"] = "supported" if joint["verdict"] == "not_supported" else "contradicted"
    for term in terms:
        results.coefficient("HL", term, design, fit, -1 if moderator == "holdout" else None)
        row = results.rows[-1]
        row["verdict"] = "contradicted" if row["verdict"] == "supported" else "supported"
    return results.table()


SOURCE_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "cik": pl.Int64(),
    "day0": pl.Date(),
    "sic3": pl.String(),
    "source_reaction": pl.Float64(),
    "qualified": pl.Boolean(),
    "log_market_cap": pl.Float64(),
    "beta": pl.Float64(),
    "idiosyncratic_vol_60": pl.Float64(),
    **{name: pl.Float64() for name in (*SURPRISE_COLUMNS, *GUIDANCE_COLUMNS)},
    "guidance_initiated": pl.Float64(),
    "guidance_withdrawn": pl.Float64(),
    # The statements' magnitude weights summed, over new and changed ones and over reiterated ones.
    "novel_weight": pl.Float64(),
    "reiterated_weight": pl.Float64(),
    # An Event of the Gold set's development split, whose reactions the taxonomy's checks saw.
    "seen": pl.Boolean(),
}
# Surprises have tails far beyond what a line can follow.
SURPRISE_TAIL = 0.01


def _winsorized(values: pl.Series) -> np.ndarray:
    known = values.drop_nulls()
    if known.is_empty():
        return np.zeros(len(values))
    low, high = known.quantile(SURPRISE_TAIL), known.quantile(1 - SURPRISE_TAIL)
    return values.clip(low, high).fill_null(0.0).to_numpy()


def source_tests(sources: pl.DataFrame, shocks: pl.DataFrame) -> pl.DataFrame:
    """H2a and H2b, on the Source's own reaction, with its industry by quarter absorbed."""
    results = _Results("main", "source_reaction")
    rows = sources.filter(
        pl.col("qualified"), pl.col("source_reaction").is_not_null(), pl.col("sic3").is_not_null()
    ).join(shocks, on="event_id")
    if rows.is_empty():
        return results.table()

    def design(rows: pl.DataFrame, y: np.ndarray, columns: _Columns) -> Design:
        quarter = pl.format(
            "{}|{}Q{}", "sic3", pl.col("day0").dt.year(), pl.col("day0").dt.quarter()
        )
        return Design(
            y,
            columns.matrix(),
            columns.names,
            rows.select(quarter).to_series().to_numpy(),
            [rows.get_column("day0").to_physical().to_numpy(), rows.get_column("cik").to_numpy()],
            rows.height,
            frozenset(columns.left_out),
        )

    def numbers(columns: _Columns, rows: pl.DataFrame, *, size: bool) -> None:
        """The surprises and guidance, or their size, each with an indicator where unknown."""
        for name in (*SURPRISE_COLUMNS, *GUIDANCE_COLUMNS):
            values = _winsorized(rows.get_column(name))
            columns.add(name, np.abs(values) if size else values)
            columns.add(f"{name} unknown", rows.get_column(name).is_null().to_numpy())
        for name in ("guidance_initiated", "guidance_withdrawn"):
            columns.add(name, rows.get_column(name).to_numpy())
        for name in ("log_market_cap", "beta", "idiosyncratic_vol_60"):
            columns.add(name, _filled(rows.get_column(name)))

    columns = _Columns(rows.get_column("event_id"))
    for term in TERMS:
        columns.add_stated(f"source:{term}", rows.get_column(term).to_numpy())
    stated = list(columns.names)
    numbers(columns, rows, size=False)
    reaction = design(rows, rows.get_column("source_reaction").to_numpy(), columns)
    if not reaction.testable:
        return results.table()
    fit = reaction.fit()
    results.joint("H2a", "content", stated, reaction, fit)
    for term in stated:
        results.coefficient("H2a terms", term, reaction, fit, None)

    unseen = rows.filter(~pl.col("seen"))
    columns = _Columns(unseen.get_column("event_id"))
    novel, reiterated = (
        np.log1p(unseen.get_column(name).to_numpy())
        for name in ("novel_weight", "reiterated_weight")
    )
    # With their sum beside it, the novel weight's coefficient is what novelty adds.
    columns.add("source:statements", novel + reiterated)
    columns.add("source:novel less reiterated", novel)
    numbers(columns, unseen, size=True)
    size = design(unseen, np.abs(unseen.get_column("source_reaction").to_numpy()), columns)
    # Without reiterated statements there is nothing to compare new ones with.
    if size.testable and np.count_nonzero(reiterated) >= MIN_EVENTS:
        results.outcome = "source_reaction_size"
        results.coefficient("H2b", "source:novel less reiterated", size, size.fit(), 1)
    return results.table()


def headline(tests: pl.DataFrame) -> pl.DataFrame:
    """The supported coefficients that pass the bar for a headline claim, t above 3."""
    return tests.filter(
        pl.col("verdict") == "supported",
        pl.col("test").is_in(["positive", "negative", "two_sided"]),
        pl.col("statistic").abs() > HEADLINE_T,
    )


def measured_firms(pairs: pl.DataFrame, outcomes: pl.DataFrame) -> pl.DataFrame:
    """One row per Event and firm: the Targets with their roles and Link attributes, and the first
    three qualifying control firms of each Target.

    `pairs` is the `event_pairs` table, `outcomes` the `outcomes` table.
    """
    qualified = outcomes.filter(pl.col("role") == "control", pl.col("qualified")).select(
        "event_id", "cik"
    )
    controls = (
        pairs.filter(pl.col("role") == "control")
        .join(qualified, on=["event_id", "cik"], how="semi")
        .sort("rank")
        .group_by("event_id", "matched_cik", maintain_order=True)
        .head(CONTROLS)
    )
    linked = pairs.filter(pl.col("role") != "control")
    rows = pl.concat([linked, controls.select(linked.columns)]).with_columns(
        pl.when(pl.col("role") == "supplier").then(supplier_dependency()).alias("_supplier"),
        pl.when(pl.col("role") == "customer").then(customer_dependency()).alias("_customer"),
    )
    return rows.group_by("event_id", "cik").agg(
        pl.col("source_cik").first(),
        *((pl.col("role") == role).any().alias(role) for role in ROLES),
        pl.col("_supplier").max().fill_null(0.0).alias("supplier_dependency"),
        pl.col("_customer").max().fill_null(0.0).alias("customer_dependency"),
        ((pl.col("role") == "customer") & (pl.col("specificity") == "specific"))
        .any()
        .fill_null(False)
        .alias("specific"),
        pl.col("own_event").any(),
        pl.col("own_filing").any(),
        pl.col("own_headline").any(ignore_nulls=False),
    )


def with_outcomes(firms: pl.DataFrame, outcomes: pl.DataFrame) -> pl.DataFrame:
    """Each firm's outcomes, once, with the Source reaction of its Event."""
    own = (
        outcomes.filter(pl.col("role") != "source")
        .unique(["event_id", "cik"])
        .select(
            "event_id",
            "cik",
            "qualified",
            "traded_day0",
            pl.col("announcement_car").alias("transfer"),
            pl.col("day01_car").alias("transfer_01"),
            "drift_5",
            "drift_20",
        )
    )
    reaction = outcomes.filter(pl.col("role") == "source").select(
        "event_id", pl.col("announcement_car").alias("source_reaction")
    )
    return firms.join(own, on=["event_id", "cik"]).join(reaction, on="event_id")


def acquisitions(
    cards: pl.DataFrame, pairs: pl.DataFrame, weights: Mapping[str, float]
) -> pl.DataFrame:
    """The weight of each Event's statements that the Source acquires one of its Competitors, named
    as one or linked as one at the Event (`event_id`, `acquires_competitor`)."""
    rivals = pairs.filter(pl.col("role") == "competitor").select("event_id", "cik").unique()
    named = (
        cards.filter(
            pl.col("channel") == "corporate_control", pl.col("control_subtype") == "acquirer"
        )
        .explode("counterparties", empty_as_null=False, keep_nulls=False)
        .unnest("counterparties", separator="_")
        .rename({"counterparties_cik": "_acquired", "counterparties_role": "_role"})
    )
    linked = named.join(
        rivals.with_columns(pl.lit(True).alias("_rival")),
        left_on=["event_id", "_acquired"],
        right_on=["event_id", "cik"],
        how="left",
    )
    standing = pl.when(pl.col("novelty") == "reiterated").then(0.25).otherwise(1.0)
    return (
        linked.filter((pl.col("_role") == "competitor") | pl.col("_rival").fill_null(False))
        .unique(["event_id", "accession", "statement"])
        .group_by("event_id")
        .agg(
            (pl.col("magnitude").replace_strict(weights, return_dtype=pl.Float64) * standing)
            .sum()
            .alias(ACQUIRES_COMPETITOR)
        )
    )
