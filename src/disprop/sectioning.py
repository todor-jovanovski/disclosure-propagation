"""Annual reports split into the sections that disclose Links (spec 5.2-5.3).

A 10-K or 20-F is split at its item headings. The table of contents lists the same headings, so it
is found as the first run of headings in rising item order, close together, after which the item
order falls back; an item's section starts at its first heading after that run, in item order,
which also skips running headers and cross-references later in the report. The kept sections are
those that disclose relationships: a 10-K's business description (Item 1), risk factors (1A),
MD&A (7) and financial statements with their notes (8); a 20-F's key information with its risk
factors (Item 3), information on the company (4), operating and financial review (5) and financial
statements (17 or 18). When the MD&A or financial statements item only points elsewhere, as when
the statements follow the signatures, the report is also kept from its exhibits item to the end.
A report whose business description is not found is kept whole, as are reports organized by their
own headings with a cross-reference index, so a sectioning failure costs compute, not recall.
"""

import re
from dataclasses import dataclass
from itertools import pairwise

from disprop.documents import Block


@dataclass(frozen=True)
class Layout:
    kept: tuple[str, ...]
    # Whether lettered sub-items of kept items, such as a 20-F's "Item 3.D", are kept with them.
    keeps_sub_items: bool
    business: str
    # Items whose sections must hold report text, or else that text is at the end.
    referenced: tuple[tuple[str, ...], ...]
    end_pages: str

    def keeps(self, item: str) -> bool:
        parent = item.rstrip("ABCDEFGHIJ")
        return item in self.kept or (self.keeps_sub_items and parent in self.kept)


LAYOUTS = {
    "10-K": Layout(("1", "1A", "7", "8"), False, "1", (("7",), ("8",)), "15"),
    "20-F": Layout(("3", "4", "5", "17", "18"), True, "4", (("5",), ("17", "18")), "19"),
}
# A business description shorter than this was not found.
MIN_BUSINESS_LENGTH = 2_000
# An MD&A or financial statements item shorter than this only points elsewhere.
MIN_REFERENCED_LENGTH = 5_000
# A table of contents holds at most this much text per heading, page numbers and notes included.
MAX_CONTENTS_TEXT_PER_HEADING = 1_000
MIN_CONTENTS_HEADINGS = 3
MAX_HEADING_LENGTH = 200
WHOLE = "whole"

_ITEM_HEADING = re.compile(
    r"^(?:part\s+[ivx]+\s*[-\u2013\u2014.,:]?\s*)?items?\s*(?P<number>\d{1,2})(?!\d)"
    r"(?:[.\s]?(?P<letter>[a-j])(?=[.:\s\u2013\u2014-]|$))?"
    r"\s*\.?(?:\s*(?:and|&|,)\s*\d{1,2}\s*[a-j]?\b\.?)?\s*[-\u2013\u2014.:]*\s*(?P<title>.*)$",
    re.IGNORECASE,
)
_CHECKBOX = re.compile(r"[\u2610\u2611\u2612\u25a1\u25a0]")


@dataclass(frozen=True)
class Section:
    item: str
    title: str
    # Block indices: the heading's block and the end, exclusive.
    start: int
    end: int


@dataclass(frozen=True)
class Heading:
    item: str
    title: str
    index: int

    @property
    def order(self) -> tuple[int, str]:
        number = re.match(r"\d+", self.item)
        return (int(number.group()) if number else 0, self.item.lstrip("0123456789"))


def item_headings(blocks: list[Block]) -> list[Heading]:
    """Blocks that consist of an item heading, such as "Item 1A. Risk Factors"."""
    headings = []
    for index, block in enumerate(blocks):
        text = block.text.replace(" | ", " ")
        # Cover-page check boxes ("Item 17 [ ] Item 18 [x]") are not headings.
        if len(text) > MAX_HEADING_LENGTH or _CHECKBOX.search(text):
            continue
        match = _ITEM_HEADING.match(text)
        if match is None:
            continue
        item = match.group("number").lstrip("0") + (match.group("letter") or "").upper()
        title = match.group("title").strip()
        if not title and index + 1 < len(blocks) and len(blocks[index + 1].text) < 150:
            title = blocks[index + 1].text
        headings.append(Heading(item, title, index))
    return headings


def body_headings(headings: list[Heading], blocks: list[Block], business: str) -> list[Heading]:
    """The headings that start the report's items: after the table of contents, in item order.

    The table of contents is a run of headings in rising item order, after which the order falls
    back as the body starts over; it lists the business description and holds little text per
    heading, unlike a body whose order falls back at a running header or a cross-reference.
    """
    offsets = [0]
    for block in blocks:
        offsets.append(offsets[-1] + len(block.text))

    contents_end = 0
    start = 0
    for end in range(1, len(headings)):
        if headings[end].order > headings[end - 1].order:
            continue
        run = headings[start:end]
        text = offsets[run[-1].index + 1] - offsets[run[0].index]
        if (
            len(run) >= MIN_CONTENTS_HEADINGS
            and any(heading.item == business for heading in run)
            and text <= MAX_CONTENTS_TEXT_PER_HEADING * len(run)
        ):
            contents_end = end
            break
        start = end
    accepted: list[Heading] = []
    for heading in headings[contents_end:]:
        if not accepted or heading.order > accepted[-1].order:
            accepted.append(heading)
    return accepted


def split_items(blocks: list[Block], form: str) -> list[Section] | None:
    """The kept sections of a 10-K or 20-F, or None if its business description is not found."""
    layout = LAYOUTS.get(form.split("/")[0].replace("10-KT", "10-K"))
    if layout is None:
        return None
    headings = body_headings(item_headings(blocks), blocks, layout.business)
    sections = [
        Section(heading.item, heading.title, heading.index, following.index)
        for heading, following in pairwise([*headings, Heading("", "", len(blocks))])
    ]
    by_item = {section.item: section for section in sections}

    def length(*items: str) -> int:
        return sum(
            len(block.text)
            for item in items
            if item in by_item
            for block in blocks[by_item[item].start : by_item[item].end]
        )

    if length(layout.business) < MIN_BUSINESS_LENGTH:
        return None
    kept = [section for section in sections if layout.keeps(section.item)]
    if any(length(*items) < MIN_REFERENCED_LENGTH for items in layout.referenced):
        # The pages at the end start at the exhibits item, or else at the last item heading.
        end_pages = by_item.get(layout.end_pages, sections[-1])
        kept = [section for section in kept if section.start < end_pages.start]
        kept.append(Section(end_pages.item, end_pages.title, end_pages.start, len(blocks)))
    return kept


def whole(blocks: list[Block]) -> list[Section]:
    return [Section(WHOLE, "", 0, len(blocks))] if blocks else []
