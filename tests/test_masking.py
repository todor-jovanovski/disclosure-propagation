from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from disprop.config import Settings
from disprop.masking import (
    BRAND_TASK,
    OPENING_CHARACTERS,
    PLACEHOLDER,
    ReportBlock,
    brand_order,
    build_mask,
    business_opening,
    fill_names,
    unmask,
)
from disprop.pipeline import Context
from disprop.raw import RawStore
from disprop.steps.aliases import ALIASES_SCHEMA
from disprop.steps.annual_reports import ANNUAL_REPORTS_SCHEMA
from disprop.steps.masking import BRAND_NAMES_SCHEMA, source_mask
from disprop.tables import Tables

TESLA = [
    ("tesla", "name"),
    ("tesla motors", "former_name"),
    ("tm", "acronym"),
    ("tsla", "ticker"),
    ("cruise", "subsidiary"),
    ("domestic", "subsidiary"),
    ("china", "subsidiary"),
]


def test_names_tickers_and_addresses_are_masked_and_counterparties_stay() -> None:
    mask = build_mask(TESLA, ["Model Y", "Supercharger"], frozenset({"china"}))
    text = (
        "AUSTIN, Texas - Tesla, Inc. (Nasdaq: TSLA) delivered 405,000 vehicles. "
        "Tesla's Model Y and MODEL Y Long Range led; Panasonic supplies cells to Tesla. "
        "See ir.tesla.com or write to ir@tesla.com. TSLA shares rose."
    )
    assert mask(text) == (
        "AUSTIN, Texas - [Company] (Nasdaq: [Ticker]) delivered 405,000 vehicles. "
        "[Company]'s [Brand 1] and [Brand 1] Long Range led; Panasonic supplies cells to "
        "[Company]. See [Link] or write to [Link]. [Ticker] shares rose."
    )


def test_an_exchange_symbol_is_masked_whatever_its_form() -> None:
    mask = build_mask([("taiwan semiconductor manufacturing", "name"), ("tsmc", "acronym")], [])
    assert mask("TSMC (TWSE: 2330, NYSE: TSM) today announced") == (
        "[Company] (TWSE: [Ticker], NYSE: [Ticker]) today announced"
    )
    ford = build_mask([("ford motor", "name"), ("ford", "short_name"), ("f", "ticker")], [])
    assert ford("Ford Motor Company (NYSE: F) filed Form F-1.") == (
        "[Company] (NYSE: [Ticker]) filed Form F-1."
    )


def test_names_count_only_as_proper_nouns() -> None:
    target = build_mask([("target", "name")], [])
    assert target("Target Corporation met its sales target.") == "[Company] met its sales target."


def test_a_names_first_word_is_masked_unless_the_text_uses_it_as_a_word() -> None:
    ford = build_mask([("ford motor", "name")], [])
    assert ford("Ford Motor Co. said Ford Pro grew and Ford's margin rose.") == (
        "[Company] said [Company] Pro grew and [Company]'s margin rose."
    )
    gm = build_mask([("general motors", "name")], [])
    assert gm("General Motors cut General and administrative costs in general.") == (
        "[Company] cut General and administrative costs in general."
    )


def test_one_word_subsidiaries_that_are_ordinary_words_or_places_stay() -> None:
    mask = build_mask(TESLA, [], frozenset({"china"}))
    assert mask("Cruise raised capital.") == "[Company] raised capital."
    assert mask("Domestic sales grew while domestic demand slowed in China.") == (
        "Domestic sales grew while domestic demand slowed in China."
    )


def test_longer_names_win_and_brands_keep_their_number() -> None:
    mask = build_mask(
        [("apple", "name"), ("procter and gamble", "former_name")], ["iPhone", "Apple Pay"]
    )
    assert mask("Apple Pay and iPhone grew at Apple, not at Procter & Gamble Co.") == (
        "[Brand 2] and [Brand 1] grew at [Company], not at [Company]"
    )


def test_acronyms_match_in_upper_case_only() -> None:
    mask = build_mask([("advanced micro devices", "name"), ("amd", "acronym")], [])
    assert mask("AMD and Advanced Micro Devices, Inc.; amd64 stays") == (
        "[Company] and [Company]; amd64 stays"
    )


def test_each_masked_character_keeps_the_span_of_the_original_it_stands_for() -> None:
    mask = build_mask(TESLA, ["Model Y"], frozenset({"china"}))
    text = "Tesla, Inc. (Nasdaq: TSLA) sold Model Y; see ir.tesla.com."
    masked = mask.aligned(text)

    assert masked.text == mask(text)
    spans = {
        match.group(0): text[slice(*masked.original(*match.span()))]
        for match in PLACEHOLDER.finditer(masked.text)
    }
    assert spans == {
        "[Company]": "Tesla, Inc.",
        "[Ticker]": "TSLA",
        "[Brand 1]": "Model Y",
        "[Link]": "ir.tesla.com",
    }
    exchange = masked.text.index("Nasdaq: ")
    assert text[slice(*masked.original(exchange, exchange + 8))] == "Nasdaq: "


def test_a_quote_of_the_masked_text_reads_back_as_filed() -> None:
    mask = build_mask(TESLA, ["Model Y"], frozenset({"china"}))
    original = (
        "Overview\nTesla\u2019s  Model Y deliveries grew 40%,\nand Panasonic expanded supply."
        " Tesla, Inc. expects growth."
    )
    masked = mask.aligned(original)

    found = unmask(
        "[Company]'s [Brand 1] deliveries grew 40% ... [Company] expects growth.", masked, original
    )

    assert found is not None
    assert found.quote == "Tesla's Model Y deliveries grew 40% ... Tesla, Inc. expects growth."
    assert found.names == {"[Company]": "Tesla", "[Brand 1]": "Model Y"}
    assert unmask("[Company]'s [Brand 1] deliveries fell", masked, original) is None
    assert fill_names("[Brand 1] demand at [Brand 2]", found.names) == (
        "Model Y demand at [Brand 2]"
    )


def test_brands_are_ordered_by_first_listing_without_case_or_spacing_repeats() -> None:
    assert brand_order(["Model Y", "Powerwall", "model  y", "Megapack", "POWERWALL"]) == [
        "Model Y",
        "Powerwall",
        "Megapack",
    ]


def test_the_opening_starts_at_the_business_item_or_heading() -> None:
    blocks = [
        ReportBlock("cover", "FORM 10-K", False),
        ReportBlock("1", "Item 1. Business", True),
        ReportBlock("1", "We design iPhone.", False),
        ReportBlock("1A", "Risk Factors", False),
    ]
    assert business_opening("10-K", blocks) == "Item 1. Business\nWe design iPhone."
    whole = [
        ReportBlock("whole", "Table of Contents", False),
        ReportBlock("whole", "Our Products | 17", True),
        ReportBlock("whole", "Our Products", False),
        ReportBlock("whole", "We sell Xeon processors.", False),
    ]
    assert business_opening("10-K", whole) == "Our Products\nWe sell Xeon processors."
    unmarked = [ReportBlock("whole", "Annual Report", False), ReportBlock("whole", "x" * 9, False)]
    assert business_opening("40-F", unmarked).startswith("Annual Report")
    long = [ReportBlock("1", "y" * 10_000, False) for _ in range(3)]
    assert len(business_opening("10-K", long)) <= OPENING_CHARACTERS


def test_the_brand_schema_is_strict_and_quotes_first() -> None:
    schema = BRAND_TASK.output.model_json_schema()
    brand = schema["$defs"]["Brand"]
    assert brand["additionalProperties"] is False
    assert brand["required"] == ["quote", "name"]


def test_a_sources_mask_uses_what_was_known_at_the_moment(tmp_path: Path) -> None:
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    early = datetime(2017, 1, 1, tzinfo=UTC)
    aliases = pl.DataFrame(
        [
            {"cik": 1, "name": "Tesla, Inc.", "key": "tesla", "kind": "name",
             "valid_from": early, "valid_to": None, "known_at": early},
            {"cik": 1, "name": "TSLA", "key": "tsla", "kind": "ticker",
             "valid_from": datetime(2022, 1, 1, tzinfo=UTC), "valid_to": None,
             "known_at": datetime(2022, 1, 1, tzinfo=UTC)},
            # A former name stays masked, a subsidiary sold does not, and a first word is
            # Masking's own decision, by the text.
            {"cik": 1, "name": "Tesla Motors, Inc.", "key": "tesla motors", "kind": "name",
             "valid_from": early, "valid_to": datetime(2017, 2, 1, tzinfo=UTC), "known_at": early},
            {"cik": 1, "name": "SolarCity Corp", "key": "solarcity", "kind": "subsidiary",
             "valid_from": early, "valid_to": datetime(2022, 2, 1, tzinfo=UTC), "known_at": early},
            {"cik": 1, "name": "Tesla Motors, Inc.", "key": "units", "kind": "first_word",
             "valid_from": early, "valid_to": None, "known_at": early},
        ],
        schema=ALIASES_SCHEMA,
    )  # fmt: skip
    context.tables.write("aliases", "all", aliases, "x")
    reports = pl.DataFrame(
        {
            "cik": [1, 1],
            "accession": ["r1", "r2"],
            "form": ["10-K", "10-K"],
            "accepted_at": [datetime(2021, 2, 1, tzinfo=UTC), datetime(2022, 2, 1, tzinfo=UTC)],
            "report_date": [None, None],
        },
        schema=ANNUAL_REPORTS_SCHEMA,
    )
    context.tables.write("annual_reports", "development", reports, "x")
    for accession, listed in (
        ("r1", [("Model 3", True), ("Model Y", True)]),
        ("r2", [("Cybertruck", True), ("model 3", True), ("Roadster 2", False)]),
    ):
        accepted = reports.filter(pl.col("accession") == accession)["accepted_at"][0]
        rows = [
            {"cik": 1, "accession": accession, "accepted_at": accepted, "position": position,
             "name": name, "quote": name, "quote_verified": found, "name_found": True}
            for position, (name, found) in enumerate(listed)
        ]  # fmt: skip
        context.tables.write(
            "brand_names", accession, pl.DataFrame(rows, schema=BRAND_NAMES_SCHEMA), "x"
        )

    text = "Tesla (TSLA) sold Model Y and Cybertruck units; Roadster 2 waits."
    assert source_mask(context, 1, datetime(2021, 6, 1, tzinfo=UTC))(text) == (
        "[Company] (TSLA) sold [Brand 2] and Cybertruck units; Roadster 2 waits."
    )
    assert source_mask(context, 1, datetime(2023, 1, 1, tzinfo=UTC))(text) == (
        "[Company] ([Ticker]) sold [Brand 2] and [Brand 3] units; Roadster 2 waits."
    )
    history = "Tesla Motors bought SolarCity in 2016."
    assert source_mask(context, 1, datetime(2021, 6, 1, tzinfo=UTC))(history) == (
        "[Company] bought [Company] in 2016."
    )
    assert source_mask(context, 1, datetime(2023, 1, 1, tzinfo=UTC))(history) == (
        "[Company] bought SolarCity in 2016."
    )
