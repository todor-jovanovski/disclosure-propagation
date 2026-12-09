"""Filing documents as plain-text blocks: paragraphs and table rows in reading order.

EDGAR documents mix real tables (financial statements) with layout tables that hold headings,
bullet lists or whole pages of paragraphs. A table row becomes one block when each of its cells
holds at most one short line; otherwise every line in its cells becomes a block of its own. Hidden
content, such as the XBRL header of an inline XBRL document, is skipped, and so are page numbers
and running headers or footers.
"""

import re
from collections import Counter
from dataclasses import dataclass

from lxml import etree
from lxml import html as lxml_html

# Elements that start and end a paragraph.
BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "blockquote", "body", "center", "dd", "div", "dl", "dt",
        "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
        "hr", "html", "li", "main", "nav", "ol", "p", "pre", "section", "ul",
    }
)  # fmt: skip
SKIPPED_TAGS = frozenset({"head", "script", "style", "title", "noscript", "template"})
# A row whose cells hold this much text is a layout table holding paragraphs, not a table row.
MAX_ROW_LENGTH = 400
# A short block repeated this often outside tables is a running header or footer.
RUNNING_REPEATS = 4
MAX_RUNNING_LENGTH = 120

_XML_DECLARATION = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)
_HIDDEN = re.compile(r"display\s*:\s*none", re.IGNORECASE)
_WEIGHT = re.compile(r"font-weight\s*:\s*([a-z0-9]+)", re.IGNORECASE)
_SPACE = re.compile(r"[\s\u00a0\u200b\u2002-\u200a\u202f\u205f\u3000]+")
_BULLET = re.compile(r"^[\u2022\u00b7\u25cf\u25aa\u25a0\u2013\u2014\-o\u2023\u2043\u25e6\uf0b7]$")
_PAGE_NUMBER = re.compile(
    r"^(?:page\s*)?[-\u2013\u2014(]?\s*(?:[ivxlc]{1,6}|[a-z]{0,2}-?\s?\d{1,3})\s*[-\u2013\u2014)]?$",
    re.IGNORECASE,
)
_TABLE_OF_CONTENTS = re.compile(r"^(?:back to |return to )?(?:table of contents|index)$", re.I)
_ROWS = etree.XPath("./tr | ./thead/tr | ./tbody/tr | ./tfoot/tr")


@dataclass(frozen=True)
class Block:
    text: str
    # A row of a data table, with its cells separated by " | ".
    table: bool = False
    # Nearly all of its letters are bold, as in a heading.
    bold: bool = False


def decode(content: bytes) -> str:
    """EDGAR documents are UTF-8, ASCII with entities, or Windows-1252."""
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def document_blocks(content: bytes, name: str) -> list[Block]:
    """The blocks of a filed document, by its file type: HTML or plain text."""
    text = decode(content)
    if name.lower().endswith(".txt") and not re.search(r"<html|<body|<div|<p[\s>]", text, re.I):
        return text_blocks(text)
    return html_blocks(text)


def text_blocks(text: str) -> list[Block]:
    """A plain-text document's paragraphs, separated by blank lines."""
    paragraphs = re.split(r"\n\s*\n", text.replace("\r\n", "\n"))
    blocks = [Block(_normalize(paragraph)) for paragraph in paragraphs]
    return _without_page_artifacts([block for block in blocks if block.text])


def html_blocks(markup: str) -> list[Block]:
    markup = _XML_DECLARATION.sub("", markup, count=1)
    if not markup.strip():
        return []
    try:
        root = lxml_html.document_fromstring(markup)
    except etree.ParserError:
        return []
    walker = _Walker()
    walker.visit(root, bold=False)
    walker.flush()
    return _without_page_artifacts(walker.blocks)


def _normalize(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def _own_weight(element: etree._Element) -> bool | None:
    """True if the element makes its text bold, False if it resets it, None if it inherits."""
    if element.tag in ("b", "strong"):
        return True
    style = element.get("style")
    if not style:
        return None
    match = _WEIGHT.search(style)
    if match is None:
        return None
    weight = match.group(1).lower()
    return weight in ("bold", "bolder") or (weight.isdigit() and int(weight) >= 600)


def _is_hidden(element: etree._Element) -> bool:
    style = element.get("style")
    return bool(style and _HIDDEN.search(style))


class _Walker:
    """Walks an element tree in document order, collecting paragraphs and table rows."""

    def __init__(self) -> None:
        self.blocks: list[Block] = []
        self._parts: list[str] = []
        self._letters = 0
        self._bold_letters = 0

    def visit(self, element: etree._Element, *, bold: bool) -> None:
        tag = element.tag
        if not isinstance(tag, str):
            # Comments and processing instructions have no text of their own, only a tail.
            return
        tag = tag.lower()
        if tag in SKIPPED_TAGS or _is_hidden(element):
            return
        if tag == "table":
            self.flush()
            self._table(element, bold=bold)
            return
        is_block = tag in BLOCK_TAGS
        if is_block or tag == "br":
            self.flush()
        weight = _own_weight(element)
        own_bold = bold if weight is None else weight
        if element.text:
            self.add(element.text, bold=own_bold)
        for child in element:
            self.visit(child, bold=own_bold)
            if child.tail:
                self.add(child.tail, bold=own_bold)
        if is_block:
            self.flush()

    def add(self, text: str, *, bold: bool) -> None:
        self._parts.append(text)
        letters = sum(character.isalnum() for character in text)
        self._letters += letters
        if bold:
            self._bold_letters += letters

    def flush(self) -> None:
        text = _normalize("".join(self._parts))
        if text:
            is_bold = self._letters > 0 and self._bold_letters >= 0.9 * self._letters
            self.blocks.append(Block(text, bold=is_bold))
        self._parts, self._letters, self._bold_letters = [], 0, 0

    def _table(self, table: etree._Element, *, bold: bool) -> None:
        rows: list[etree._Element] = _ROWS(table)  # type: ignore[assignment]
        for row in rows:
            cells = [cell for cell in row if isinstance(cell.tag, str) and cell.tag in ("td", "th")]
            lines = [self._cell_lines(cell, bold=bold) for cell in cells]
            texts = [cell_lines[0].text for cell_lines in lines if len(cell_lines) == 1]
            simple = all(len(cell_lines) <= 1 for cell_lines in lines)
            if simple and texts and sum(len(text) for text in texts) <= MAX_ROW_LENGTH:
                row_bold = all(cell_lines[0].bold for cell_lines in lines if cell_lines)
                self.blocks.append(Block(_join_cells(texts), table=True, bold=row_bold))
            else:
                self.blocks.extend(line for cell_lines in lines for line in cell_lines)

    def _cell_lines(self, cell: etree._Element, *, bold: bool) -> list[Block]:
        walker = _Walker()
        if _is_hidden(cell):
            return []
        weight = _own_weight(cell)
        own_bold = bold if weight is None else weight
        if cell.text:
            walker.add(cell.text, bold=own_bold)
        for child in cell:
            walker.visit(child, bold=own_bold)
            if child.tail:
                walker.add(child.tail, bold=own_bold)
        walker.flush()
        return walker.blocks


def _join_cells(texts: list[str]) -> str:
    """Cells separated by " | ", except that a bullet joins the text after it."""
    joined = ""
    for text in texts:
        if not joined:
            joined = text
        elif _BULLET.match(joined.split(" | ")[-1]):
            joined = f"{joined} {text}"
        else:
            joined = f"{joined} | {text}"
    return joined


def _without_page_artifacts(blocks: list[Block]) -> list[Block]:
    """Drop page numbers, table-of-contents links and running headers or footers."""

    def shape(text: str) -> str:
        return re.sub(r"\d+", "#", text.lower())

    repeated = Counter(
        shape(block.text)
        for block in blocks
        if not block.table and len(block.text) <= MAX_RUNNING_LENGTH
    )
    return [
        block
        for block in blocks
        if not _PAGE_NUMBER.match(block.text)
        and not _TABLE_OF_CONTENTS.match(block.text)
        and (
            block.table
            or len(block.text) > MAX_RUNNING_LENGTH
            or repeated[shape(block.text)] < RUNNING_REPEATS
        )
    ]
