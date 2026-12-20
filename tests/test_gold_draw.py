from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from disprop.gold import draw
from disprop.gold.corpus import disclosure_filers, report_filers, sample_rows
from disprop.gold.frames import universe_sizes
from disprop.gold.keys import with_passage_keys
from disprop.gold.labels import LabelRecord
from disprop.gold.sampling import ERAS
from disprop.gold.store import GoldStore, SampleExistsError
from disprop.tables import Tables

SEED = 11


def _frame(count: int, *, kind: str | None = None, form: str = "10-K") -> pl.DataFrame:
    eras = [name for name, _ in ERAS]
    rows = []
    for number in range(count):
        cik = number % 397
        rows.append(
            {
                "key": f"{kind or form}-{number}",
                "accession": f"{kind or form}-{number}",
                "cik": cik,
                "form": "20-F" if form == "10-K" and number % 5 == 0 else form,
                "accepted_at": datetime(2016 + number % 10, 3, 1, tzinfo=UTC),
                "era": eras[number % 4],
                "filer_type": "foreign" if form == "10-K" and number % 5 == 0 else "domestic",
                "kind": kind,
                "needs_classification": kind in ("six_k", "material") and number % 2 == 0,
                "sic": "3674",
                "sector": ["BusEq", "Hlth", "Money"][number % 3],
                "size_tercile": number % 4,
                "split": "development" if cik % 10 < 3 else "test",
            }
        )
    return pl.DataFrame(rows).with_columns(pl.col("size_tercile").cast(pl.Int8))


def _frames() -> draw.Frames:
    return draw.Frames(
        annual_reports=_frame(4_000),
        six_k=_frame(4_000, form="6-K", kind="six_k"),
        officer_change=_frame(4_000, form="8-K", kind="material"),
        shock_cards=pl.concat(
            [
                _frame(3_000, form="8-K", kind="earnings_8k"),
                _frame(3_000, form="6-K", kind="six_k"),
                _frame(3_000, form="8-K", kind="material"),
            ]
        ),
    )


def test_units_are_split_30_70_and_spread_over_eras() -> None:
    units = draw.draw_units(_frames(), SEED)
    counts = dict(
        units.group_by("component", "split").len().select(
            pl.concat_str("component", "split", separator="/"), "len"
        ).iter_rows()
    )  # fmt: skip
    assert counts == {
        "annual_reports/development": 15,
        "annual_reports/test": 35,
        "six_k/development": 240,
        "six_k/test": 560,
        "officer_change/development": 120,
        "officer_change/test": 280,
        # Reserves: quotas of 18, 6 and 6 Events, the 6-Ks eight times and Material Events five
        # times over.
        "shock_cards/development": 18 + 6 * 8 + 6 * 5,
        "shock_cards/test": 42 + 14 * 8 + 14 * 5,
    }
    reports = units.filter(pl.col("component") == "annual_reports")
    by_era = reports.group_by("split", "era").len()
    assert sorted(by_era.filter(pl.col("split") == "test")["len"].to_list()) == [8, 9, 9, 9]
    foreign = reports.filter(pl.col("filer_type") == "foreign").group_by("split", "era").len()
    assert foreign.height == 8
    # Every unit keeps its chance of being drawn.
    assert (reports["stratum_sample"] <= reports["stratum_population"]).all()


def test_the_shock_card_reserve_is_ordered_within_each_stratum() -> None:
    units = draw.draw_units(_frames(), SEED)
    cards = units.filter(pl.col("component") == "shock_cards")
    quotas = cards.group_by("split", "stratum").agg(pl.col("quota").first(), pl.len())
    assert quotas.group_by("split").agg(pl.col("quota").sum()).sort("split")["quota"].to_list() == [
        30,
        70,
    ]
    for _, group in cards.group_by("split", "stratum"):
        assert sorted(group["reserve"].to_list()) == list(range(1, group.height + 1))


def _passages(units: pl.DataFrame) -> pl.DataFrame:
    rows = []
    for accession in units.filter(pl.col("component") == "annual_reports")["accession"]:
        for number in range(60):
            selected = number % 6 == 0
            rows.append(
                {
                    "accession": accession,
                    "passage": number,
                    "section": "1",
                    "heading": None,
                    "text": f"Passage {number} of {accession}.",
                    "selected": selected,
                    "names": ["Apple"] if selected or number % 5 == 1 else [],
                    "relationship": ["customer"] if selected or number % 5 >= 2 else [],
                    "concentration": [],
                }
            )
    return with_passage_keys(pl.DataFrame(rows))


def _screens(units: pl.DataFrame) -> pl.DataFrame:
    accessions = units.filter(pl.col("component") != "annual_reports")["accession"].unique().sort()
    return pl.DataFrame(
        {"accession": accessions, "passed": [i % 3 != 0 for i in range(len(accessions))]}
    )


def test_items_are_every_selected_passage_and_samples_of_the_rest() -> None:
    units = draw.draw_units(_frames(), SEED)
    items = draw.draw_items(units, _passages(units), _screens(units), SEED)
    passages = items.filter(pl.col("component") == "annual_reports")
    selected = passages.filter(pl.col("item_stratum") == "selected")
    assert selected.height == 50 * 10
    rejected = passages.filter(pl.col("item_stratum") != "selected")
    shares = dict(rejected.group_by("item_stratum").len().iter_rows())
    assert shares == {"names": 200, "relationship": 600, "neither": 200}
    assert rejected.filter(pl.col("split") == "development").height == 300

    six_k = items.filter(pl.col("component") == "six_k")
    assert dict(six_k.group_by("item_stratum").len().iter_rows()) == {
        "passed": 150,
        "rejected": 50,
    }
    officer = items.filter(pl.col("component") == "officer_change")
    assert officer.height == 100

    # Reserve disclosures that need classification and fail their screen are dropped.
    cards = items.filter(pl.col("component") == "shock_cards")
    flagged = units.filter(pl.col("needs_classification"))["accession"]
    failed = set(_screens(units).filter(~pl.col("passed"))["accession"]) & set(flagged)
    assert not set(cards["item"]) & failed

    for (_, _), group in items.group_by("component", "split"):
        assert group["blind"].sum() == round(group.height * 0.2)


def test_passages_are_keyed_by_their_text_and_order() -> None:
    passages = pl.DataFrame(
        {
            "accession": ["a", "a", "a"],
            "passage": [0, 1, 2],
            "section": ["1", "1", "1"],
            "heading": [None, None, None],
            "text": ["Same \u201ctext\u201d.", "Other.", 'Same  "text".'],
        }
    )
    keys = with_passage_keys(passages)["passage_key"].to_list()
    assert keys[0].endswith("-0")
    assert keys[2] == keys[0][:-1] + "1"
    assert keys[1] != keys[0]


def test_the_gold_corpus_holds_units_until_items_are_drawn() -> None:
    units = draw.draw_units(_frames(), SEED)
    before = sample_rows(units, pl.DataFrame(schema=draw.ITEM_COLUMNS))
    pools = units.filter(pl.col("component").is_in(["six_k", "officer_change", "shock_cards"]))
    assert set(disclosure_filers(before).rows()) == set(pools.select("cik", "accession").rows())

    items = draw.draw_items(units, _passages(units), _screens(units), SEED)
    after = sample_rows(units, items)
    expected = items.filter(pl.col("component").is_in(["six_k", "officer_change", "shock_cards"]))
    assert set(disclosure_filers(after)["accession"]) == set(expected["accession"])


def test_shock_card_items_bring_their_sources_latest_annual_report() -> None:
    accepted = datetime(2022, 5, 1, tzinfo=UTC)
    sample = pl.DataFrame(
        {
            "component": ["annual_reports", "shock_cards"],
            "phase": ["unit", "item"],
            "item": ["r1", "e1"],
            "accession": ["r1", "e1"],
            "cik": [1, 2],
            "accepted_at": [accepted, accepted],
            "split": ["test", "test"],
            "blind": [False, False],
        }
    )
    filings = pl.DataFrame(
        {
            "cik": [2, 2, 2, 2],
            "accession": ["older", "recent", "later", "proxy"],
            "form": ["10-K", "10-K", "10-K", "DEF 14A"],
            "accepted_at": [
                accepted - timedelta(days=400),
                accepted - timedelta(days=60),
                accepted + timedelta(days=30),
                accepted - timedelta(days=30),
            ],
        }
    )
    assert set(report_filers(sample, filings).rows()) == {(1, "r1"), (2, "recent")}


def test_the_sample_is_written_once_and_labels_are_appended(tmp_path) -> None:
    store = GoldStore(tmp_path)
    units = draw.draw_units(_frames(), SEED)
    store.write_units(units, {"seed": SEED})
    assert store.units().equals(units.select(draw.UNIT_COLUMNS.keys()))
    with pytest.raises(SampleExistsError):
        store.write_units(units, {"seed": SEED})
    assert store.manifest() == {"units": {"seed": SEED}}

    def record(decision: bool, at: int) -> LabelRecord:
        return LabelRecord(
            item="a1",
            labeled_at=datetime(2026, 12, 14, 12, at, tzinfo=UTC),
            seconds=30,
            blind=True,
            prefill=None,
            guide="g",
            label={
                "releases_results_or_guidance": decision,
                "quote": "Revenue rose 12%." if decision else "",
            },
        )

    store.append_label("six_k", record(True, 0))
    store.append_label("six_k", record(False, 1))
    assert len(store.label_history("six_k")) == 2
    assert store.labels("six_k")["a1"].label["releases_results_or_guidance"] is False
    with pytest.raises(ValueError, match="releases_results_or_guidance"):
        store.append_label("six_k", record(True, 2).model_copy(update={"label": {"quote": ""}}))


def test_universe_sizes_rank_the_universe_s_companies_by_its_breakpoints(tmp_path) -> None:
    tables = Tables(tmp_path)
    session = datetime(2024, 1, 2, tzinfo=UTC).date()
    universe = pl.DataFrame(
        {
            "session": [session] * 4,
            "cik": [1, 2, 3, 4],
            "market_cap": [1.0, 2.0, 3.0, 100.0],
            "sic": ["2834", "2834", "7372", "6770"],
            "in_universe": [True, True, True, False],
        }
    )
    tables.write("universe", "all", universe, "test")
    sizes = universe_sizes(tables).sort("cik")
    assert sizes.select("cik", "size_tercile").rows() == [(1, 1), (2, 2), (3, 3)]
