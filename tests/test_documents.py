from disprop.documents import Block, decode, document_blocks, html_blocks

INLINE_XBRL = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL">
<head><title>aapl-20200926</title><style>p {margin: 0}</style></head>
<body>
<div style="display:none"><ix:header><ix:hidden>Hidden XBRL fact</ix:hidden></ix:header></div>
<div><span style="font-weight:700">Item 1. Business</span></div>
<div><span>The Company sells to </span><span>Best Buy</span><span> and others.</span></div>
<table>
<tr><td><p>Net sales</p></td><td><p>$</p></td><td><p>274,515</p></td></tr>
<tr><td>&#8226;</td><td>Components come from <b>TSMC</b>.</td></tr>
</table>
<div style="text-align:center">23</div>
<p>Text<br/>after a break</p>
</body></html>"""


def test_inline_xbrl_becomes_paragraphs_and_table_rows_without_hidden_facts() -> None:
    blocks = html_blocks(INLINE_XBRL)

    assert blocks == [
        Block("Item 1. Business", bold=True),
        Block("The Company sells to Best Buy and others."),
        Block("Net sales | $ | 274,515", table=True),
        Block("\u2022 Components come from TSMC.", table=True),
        Block("Text"),
        Block("after a break"),
    ]


def test_layout_tables_holding_paragraphs_become_separate_blocks() -> None:
    long = "Our largest customer accounted for 20% of net sales. " * 10
    markup = f"<table><tr><td><p>Customers</p><p>{long}</p></td></tr></table>"

    assert [block.text for block in html_blocks(markup)] == ["Customers", long.strip()]


def test_running_headers_and_page_numbers_are_dropped() -> None:
    topics = ["customers", "suppliers", "competition", "seasonality", "employees"]
    pages = "".join(
        f"<div>Acme Corp | 2020 Form 10-K | {page}</div><p>On {topic}.</p><p>- {page} -</p>"
        for page, topic in enumerate(topics, 1)
    )

    assert [block.text for block in html_blocks(pages)] == [f"On {topic}." for topic in topics]


def test_bold_resets_and_plain_text_documents() -> None:
    markup = '<p style="font-weight:bold">Heading <span style="font-weight:normal">plain</span></p>'
    assert html_blocks(markup) == [Block("Heading plain", bold=False)]

    text = b"FORM 10-K\r\n\r\nItem 1.  Business\n\nWe make\nwidgets."
    assert [block.text for block in document_blocks(text, "report.txt")] == [
        "FORM 10-K",
        "Item 1. Business",
        "We make widgets.",
    ]


def test_windows_1252_documents_decode() -> None:
    assert decode("Company\x92s".encode("latin-1")) == "Company\u2019s"
