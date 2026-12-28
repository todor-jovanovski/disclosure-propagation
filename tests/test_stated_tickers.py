from datetime import UTC, datetime

import polars as pl

from disprop.steps.stated_tickers import stated_symbol, unnamed_reports


def test_the_symbol_a_report_states_most_is_its_companys() -> None:
    stated = stated_symbol(
        [
            "Broadcom Ltd, 1 Yishun Avenue 7, Singapore",
            "Our ordinary shares are listed on the Nasdaq Global Select Market under the trading "
            "symbol \u201cAVGO\u201d.",
            "Before the merger, BRCM's shares traded under the symbol \u201cBRCM\u201d.",
            "Since then our shares have traded under the symbol \u201cAVGO.\u201d",
        ]
    )
    assert stated is not None
    symbol, quote = stated
    assert symbol == "AVGO" and quote.startswith("Our ordinary shares")
    # Other wordings, and a class after a dot; a word in capitals is no symbol.
    assert stated_symbol(['traded on the NYSE under the ticker symbol "BF.B".'])[0] == "BF.B"  # type: ignore[index]
    assert stated_symbol(["traded under the symbol of (CB) since 1984"])[0] == "CB"  # type: ignore[index]
    assert stated_symbol(["The notes are not listed. No trading symbol is assigned."]) is None


def test_the_last_report_before_the_notice_is_read_for_companies_no_source_names() -> None:
    def filed(cik: int, form: str, year: int, accession: str | None = None) -> dict:
        return {
            "cik": cik,
            "accession": accession or f"{cik}-{form}-{year}",
            "form": form,
            "accepted_at": datetime(year, 3, 1, tzinfo=UTC),
            "primary_document": "report.htm",
        }

    filings = pl.DataFrame(
        [
            *(filed(1, "10-K", year) for year in (2016, 2017, 2019)),
            filed(1, "25-NSE", 2018),
            # Named by a ticker source; never delisted; and one whose report another shares.
            filed(2, "10-K", 2017), filed(2, "25-NSE", 2018),
            filed(3, "10-K", 2017),
            filed(4, "10-K", 2017, "joint"), filed(5, "10-K", 2017, "joint"),
            filed(4, "25-NSE", 2018),
        ]
    )  # fmt: skip
    reports = unnamed_reports(filings, pl.Series([2]))
    assert reports.select("cik", "accession").rows() == [(1, "1-10-K-2017")]
