from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from disprop.config import Settings
from disprop.documents import Block
from disprop.pipeline import Context, Runner
from disprop.product_similarity import (
    current_reports,
    description_words,
    month_peers,
    peers_at,
    sic3_share,
    similarities,
    vocabulary_word,
)
from disprop.raw import RawStore
from disprop.registry import build_registry
from disprop.steps.annual_reports import ANNUAL_REPORTS_SCHEMA, BLOCKS_SCHEMA
from disprop.tables import Tables


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("semiconductors", ("semiconductor", True)),
        ("batteries", ("battery", True)),
        ("providing", ("provide", False)),
        ("innovative", ("innovative", False)),
        ("significantly", ("significantly", False)),
        # Unknown to WordNet, so product jargon counts as a noun.
        ("biosimilars", ("biosimilars", True)),
    ],
)
def test_words_are_read_as_nouns_by_wordnet_or_as_unknown_jargon(
    word: str, expected: tuple[str, bool]
) -> None:
    assert vocabulary_word(word) == expected


def test_capitalization_counts_only_within_sentences_and_tables_are_left_out() -> None:
    blocks = [
        Block("Products", bold=True),
        Block("We provide Graphics processors to Microsoft. Graphics cards ship in Texas."),
        Block("Revenue | 2022", table=True),
    ]

    words = {word: (noun, mentions, capitalized) for word, noun, mentions, capitalized in (
        description_words(blocks)
    )}  # fmt: skip

    # A heading and a sentence's first word tell nothing of capitalization.
    assert words["product"] == (True, 0, 0)
    assert words["graphics"] == (True, 1, 1)
    assert words["microsoft"] == (True, 1, 1)
    assert words["processor"] == (True, 1, 0)
    # Places, function words and short words are no product vocabulary; tables are not read.
    assert "texas" not in words and "to" not in words and "revenue" not in words
    assert words["provide"][0] is False


def test_the_threshold_matches_the_share_of_industry_pairs() -> None:
    assert sic3_share(["367", "367", "280", "280"]) == pytest.approx(2 / 6)
    # Four industries of three firms each, describing their own products; every firm also uses
    # "company", which is in more than a quarter of the descriptions and so no product word.
    groups = {
        "367": ["chip", "wafer", "foundry"],
        "371": ["vehicle", "engine", "chassis"],
        "283": ["drug", "molecule", "trial"],
        "531": ["store", "apparel", "grocery"],
    }
    rows = []
    industries = {}
    for number, (industry, words) in enumerate(groups.items()):
        for member in range(3):
            cik = 10 * number + member
            industries[cik] = industry
            own = [*words, f"brand{cik}", "company"]
            rows.extend(
                {"cik": cik, "word": word, "noun": True, "mentions": 1, "capitalized": 0}
                for word in own
            )
    words = pl.DataFrame(rows)

    ciks, matrix = similarities(words)
    assert matrix[ciks.index(0), ciks.index(1)] == pytest.approx(3 / 4)
    assert matrix[ciks.index(0), ciks.index(10)] == pytest.approx(0.0)

    peers = month_peers(words, industries, date(2021, 6, 30))
    # Industry pairs are 12 of the 66 pairs; exactly the within-industry pairs are peers.
    assert peers.height == 12
    assert peers.get_column("sic3_share").unique().to_list() == [pytest.approx(12 / 66)]
    assert all(industries[a] == industries[b] for a, b in peers.select("cik", "peer").rows())
    assert (peers.get_column("cik") < peers.get_column("peer")).all()


def at(year: int, month: int = 1, day: int = 1) -> datetime:
    return datetime(year, month, day, 15, tzinfo=UTC)


def test_a_month_reads_each_firms_latest_report_within_fifteen_months() -> None:
    reports = pl.DataFrame(
        {
            "cik": [1, 1, 2, 3],
            "accession": ["a1", "a2", "b1", "c1"],
            "accepted_at": [at(2020, 2), at(2021, 2), at(2019, 12), at(2021, 7, 2)],
        }
    )

    current = current_reports(reports, date(2021, 6, 30))

    # Firm 2's report is older than 15 months, and firm 3's came after the month.
    assert current.sort("cik").rows() == [(1, "a2")]


def test_pairs_are_looked_up_in_the_last_month_closed_before_the_moment() -> None:
    peers = pl.DataFrame(
        {
            "as_of": [date(2021, 5, 31), date(2021, 6, 30)],
            "cik": [1, 1],
            "peer": [2, 3],
            "similarity": [0.4, 0.5],
        }
    )
    moments = pl.DataFrame(
        {
            "cik": [2, 3, 3],
            "peer": [1, 1, 1],
            # The last moment is on the month's end itself, which has not closed yet.
            "moment": [at(2021, 6, 10), at(2021, 7, 1), at(2021, 6, 30)],
        }
    )

    found = peers_at(peers, moments)

    assert found.select("as_of", "product_peer", "similarity").rows() == [
        (date(2021, 5, 31), True, 0.4),
        (date(2021, 6, 30), True, 0.5),
        (date(2021, 5, 31), False, None),
    ]


def test_the_steps_build_each_months_network_from_the_corpus_descriptions(tmp_path: Path) -> None:
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    texts = {
        "367": "We design chips, wafers and foundry services",
        "371": "We build vehicles, engines and chassis",
        "283": "We develop drugs, molecules and trials",
        "531": "We run stores selling apparel and groceries",
    }
    reports, universe = [], []
    for number, (industry, text) in enumerate(texts.items()):
        for member in range(3):
            cik = 10 * number + member + 1
            accession = f"r{cik}"
            reports.append(
                {"cik": cik, "accession": accession, "form": "10-K",
                 "accepted_at": at(2021, 2, 10), "report_date": None}
            )  # fmt: skip
            blocks = pl.DataFrame(
                [
                    {"cik": cik, "accession": accession, "form": "10-K",
                     "accepted_at": at(2021, 2, 10), "document": "d.htm", "block": 0,
                     "section": "1", "section_title": "Business", "sectioned": True,
                     "text": f"{text} under the Brand{cik} name.", "table": False, "bold": False},
                ],
                schema=BLOCKS_SCHEMA,
            )  # fmt: skip
            context.tables.write("annual_report_blocks", accession, blocks, "x")
            universe.extend(
                {"session": session, "cik": cik, "sic": f"{industry}0", "in_universe": True}
                for session in (date(2021, 5, 28), date(2021, 6, 30))
            )
    context.tables.write(
        "annual_reports", "development", pl.DataFrame(reports, schema=ANNUAL_REPORTS_SCHEMA), "x"
    )
    context.tables.write("universe", "all", pl.DataFrame(universe), "x")
    runner = Runner(build_registry(), context)

    runner.run("business_words")
    runner.run("product_similarity", ["development-2021"])

    network = context.tables.read("product_similarity", ["development-2021"])
    assert network.get_column("as_of").unique().sort().to_list() == [
        date(2021, 5, 31),
        date(2021, 6, 30),
    ]
    june = network.filter(pl.col("as_of") == date(2021, 6, 30))
    assert june.height == 12
    assert set(june.select("cik", "peer").rows()) == {
        (a, b) for group in range(4) for a in range(10 * group + 1, 10 * group + 4)
        for b in range(a + 1, 10 * group + 4)
    }  # fmt: skip
