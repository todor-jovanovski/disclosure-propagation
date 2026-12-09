from datetime import UTC, datetime

import polars as pl

from disprop.steps.disclosures import corpus_disclosures, screen, wanted


def test_documents_are_the_body_and_press_releases_or_every_6k_exhibit() -> None:
    assert wanted("8-K", "8-K", "a.htm")
    assert wanted("8-K", "EX-99.1", "pr.htm")
    assert not wanted("8-K", "EX-10.1", "contract.htm")
    assert wanted("6-K", "EX-1", "release.htm")
    assert not wanted("6-K", "EX-101.INS", "x.htm")
    assert not wanted("6-K", "GRAPHIC", "logo.jpg")


def test_screens_keep_candidate_earnings_releases_and_officer_changes() -> None:
    release = "TSMC Reports Fourth Quarter EPS of NT$11.41. Net revenue rose 42.8%."
    assert screen("6-K", release)[:2] == ("earnings_release", True)
    monthly = "TSMC November 2022 revenue report."
    assert screen("6-K", monthly)[:2] == ("earnings_release", False)
    departure = "On May 1, John Doe resigned as Chief Financial Officer."
    assert screen("8-K", departure) == ("officer_change", True, ["chief financial officer"])
    director = "The Board elected Jane Roe as a director, effective May 1."
    assert screen("8-K", director)[1] is False


def test_the_development_corpus_holds_the_sample_disclosures_from_the_year_before() -> None:
    def at(year: int) -> datetime:
        return datetime(year, 5, 1, tzinfo=UTC)

    events = pl.DataFrame(
        {
            "cik": [320193, 320193, 999],
            "accession": ["e1", "e2", "e3"],
            "accepted_at": [at(2020), at(2019), at(2021)],
            "event_class": ["earnings"] * 3,
            "needs_classification": [False] * 3,
        }
    )
    filings = pl.DataFrame(
        {
            "cik": [1046179, 1046179],
            "accession": ["k1", "q1"],
            "form": ["6-K", "10-Q"],
            "accepted_at": [at(2022), at(2022)],
        }
    )

    disclosures = corpus_disclosures(events, filings, "development", None)

    assert disclosures.select("accession", "form").rows() == [("e1", "8-K"), ("k1", "6-K")]
