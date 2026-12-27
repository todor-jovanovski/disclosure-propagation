import subprocess
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from disprop.outcomes import outcomes
from disprop.preregistration import (
    HOLDOUT_TAG,
    TAG,
    HoldoutClosedError,
    NotFrozenError,
    is_frozen,
    require_frozen,
    require_opened,
)
from disprop.steps.abnormal import FACTORS

DAY0 = 320


def weekdays(count: int) -> list[date]:
    days, day = [], date(2020, 1, 1)
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def store(rng: np.random.Generator) -> dict[str, pl.DataFrame]:
    sessions = weekdays(400)
    market = rng.normal(0.0005, 0.01, len(sessions))
    factors = pl.DataFrame(
        {
            "date": sessions,
            "rf": 0.0001,
            "mkt_rf": market - 0.0001,
            **{name: rng.normal(0, 0.003, len(sessions)) for name in FACTORS[1:]},
        }
    )
    returns, panel = [], []
    for cik, security, price, jump, drift, last in [
        (1, "s1", 50.0, 0.08, 0.01, len(sessions)),
        (2, "s2", 3.0, 0.0, 0.0, len(sessions)),
        (3, "s3", 40.0, 0.0, 0.0, len(sessions)),
        # Its listing ends 10 sessions after Day 0.
        (4, "s4", 30.0, 0.0, 0.0, DAY0 + 10),
    ]:
        ret = 0.0002 + 1.5 * market + rng.normal(0, 0.005, len(sessions))
        ret[DAY0] += jump
        ret[DAY0 + 1 : DAY0 + 6] += drift
        if cik == 4:
            ret[last - 1] = -0.5
        for index in range(last):
            traded = not (cik == 3 and index == DAY0)
            if traded:
                returns.append(
                    {"security": security, "session": sessions[index], "ret": ret[index], "gap": 0}
                )
            panel.append(
                {
                    "session": sessions[index],
                    "cik": cik,
                    "security": security,
                    "close": price,
                    "volume": 1000 if traded else 0,
                }
            )
    return {
        "sessions": pl.DataFrame({"session": sessions}),
        "market": pl.DataFrame({"session": sessions, "market": market}),
        "factors": factors,
        "returns": pl.DataFrame(returns),
        "panel": pl.DataFrame(panel),
        "finals": pl.DataFrame(schema={"security": pl.String(), "final_return": pl.Float64()}),
    }


def test_outcomes_keep_day0_estimates_and_measure_drift_after_the_window() -> None:
    data = store(np.random.default_rng(7))
    day0 = data["sessions"].item(DAY0, "session")
    measured = pl.DataFrame(
        {
            "event_id": ["e1"] * 4,
            "cik": [1, 2, 3, 4],
            "role": ["source", "supplier", "customer", "competitor"],
            "day0": [day0] * 4,
            "window_end": [day0] * 4,
        }
    )

    result = outcomes(
        measured,
        data["panel"],
        data["returns"],
        data["market"],
        data["factors"],
        data["sessions"],
        data["finals"],
    )
    rows = {row["cik"]: row for row in result.iter_rows(named=True)}

    source = rows[1]
    assert source["qualified"] and source["window_sessions"] == 1
    assert source["announcement_car"] == pytest.approx(0.08, abs=0.02)
    assert source["day01_car"] == pytest.approx(0.09, abs=0.025)
    assert source["drift_5"] == pytest.approx(0.05, abs=0.025) and source["drift_5_days"] == 5
    assert source["drift_20_days"] == 20 and not source["ended_in_horizon"]
    # A penny stock and a firm that did not trade on Day 0 do not qualify.
    assert not rows[2]["qualified"] and rows[2]["close_before"] == 3.0
    assert not rows[3]["traded_day0"] and not rows[3]["qualified"]
    ended = rows[4]
    assert ended["ended_in_horizon"] and ended["drift_20_days"] == 9
    assert ended["drift_20"] < -0.4

    # Delisted for its performance, it also takes its replacement return, once, on the session
    # after its last one: inside the 20 sessions of Drift, outside the first five.
    failed = outcomes(
        measured,
        data["panel"],
        data["returns"],
        data["market"],
        data["factors"],
        data["sessions"],
        pl.DataFrame({"security": ["s4"], "final_return": [-0.55]}),
    ).row(3, named=True)
    assert failed["drift_20"] == pytest.approx(ended["drift_20"] - 0.55)
    assert failed["drift_5"] == pytest.approx(ended["drift_5"])
    assert failed["announcement_car"] == pytest.approx(ended["announcement_car"])


def test_an_outcome_is_unknown_until_the_prices_cover_its_window() -> None:
    data = store(np.random.default_rng(9))
    days = data["sessions"].get_column("session").to_list()
    # The store's last session is the tenth after the Event's window.
    until = days[DAY0 + 10]
    for name in ("returns", "panel"):
        data[name] = data[name].filter(pl.col("session") <= until)
    measured = pl.DataFrame(
        {
            "event_id": ["early", "last", "next"],
            "cik": [1, 1, 1],
            "role": ["source"] * 3,
            "day0": [days[DAY0], until, until],
            "window_end": [days[DAY0], until, days[DAY0 + 11]],
        }
    )
    found = outcomes(
        measured,
        data["panel"],
        data["returns"],
        data["market"],
        data["factors"],
        data["sessions"],
        data["finals"],
    )
    early, last, following = found.sort("event_id").rows(named=True)
    assert early["announcement_car"] is not None and early["drift_5"] is not None
    assert early["drift_20"] is None and early["drift_20_days"] == 10
    assert last["announcement_car"] is not None
    assert last["day01_car"] is None and last["drift_5"] is None
    # The Announcement window's second session is still to come.
    assert following["announcement_car"] is None

    # The factors end a week before the prices, so Drift ends with them.
    data["factors"] = data["factors"].filter(pl.col("date") <= days[DAY0 + 4])
    [again] = outcomes(
        measured.head(1),
        data["panel"],
        data["returns"],
        data["market"],
        data["factors"],
        data["sessions"],
        data["finals"],
    ).rows(named=True)
    assert again["announcement_car"] == early["announcement_car"] and again["drift_5"] is None


def test_a_target_in_two_roles_moved_once() -> None:
    data = store(np.random.default_rng(8))
    days = data["sessions"].get_column("session").to_list()
    measured = pl.DataFrame(
        {
            "event_id": ["e1", "e1", "e2"],
            "cik": [1, 1, 1],
            "role": ["supplier", "competitor", "supplier"],
            "day0": [days[DAY0]] * 3,
            # The second Event's window runs a session longer from the same Day 0.
            "window_end": [days[DAY0], days[DAY0], days[DAY0 + 1]],
        }
    )

    def measure(rows: pl.DataFrame) -> pl.DataFrame:
        return outcomes(
            rows,
            data["panel"],
            data["returns"],
            data["market"],
            data["factors"],
            data["sessions"],
            data["finals"],
        ).sort("event_id", "role")

    both = measure(measured)
    alone = measure(measured.filter(pl.col("role") == "supplier"))

    assert both.select("event_id", "role").rows() == [
        ("e1", "competitor"),
        ("e1", "supplier"),
        ("e2", "supplier"),
    ]
    assert both.filter(pl.col("role") == "supplier").equals(alone)
    values = both.filter(pl.col("event_id") == "e1").drop("role")
    assert values.row(0) == values.row(1)
    longer = both.row(2, named=True)
    assert longer["window_sessions"] == longer["announcement_days"] == 2
    assert longer["announcement_car"] == pytest.approx(longer["day01_car"])


def test_outcomes_wait_for_the_preregistration_tag(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    # A bare identity, without the machine's signing or hooks.
    identity = (
        *("-c", "user.name=t", "-c", "user.email=t@t"),
        *("-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"),
    )
    git(*identity, "commit", "-q", "--allow-empty", "-m", "x")
    assert not is_frozen(tmp_path)
    with pytest.raises(NotFrozenError):
        require_frozen(tmp_path)
    with pytest.raises(NotFrozenError):
        require_opened(tmp_path)
    git(*identity, "tag", "--no-sign", TAG)
    assert is_frozen(tmp_path)
    require_frozen(tmp_path)
    # The Final holdout waits for a tag of its own.
    with pytest.raises(HoldoutClosedError):
        require_opened(tmp_path)
    git(*identity, "tag", "--no-sign", HOLDOUT_TAG)
    require_opened(tmp_path)


def test_the_outcomes_step_refuses_to_run_before_the_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from disprop import preregistration
    from disprop.steps import outcomes as step

    monkeypatch.setattr(preregistration, "checkout", lambda: tmp_path)
    with pytest.raises(NotFrozenError):
        step.OUTCOMES.compute(None, "development")  # type: ignore[arg-type]
