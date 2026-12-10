"""Masking: the Source's names, tickers and brand names replaced by placeholders (spec 6.1).

The Research model types a disclosure without being told whose it is, so that what it may know about
the company after the disclosure cannot leak into the typing (ADR-0009). Names and tickers come
from the Source's dated aliases. Brand and product-line names come from the Research model, which
lists them from the opening of the business description in each of the Source's annual reports,
quoting the sentence that names each. Counterparty names stay visible.

A name is matched in any capitalization but masked only where it starts with a capital or a digit,
so "Target" is masked and "our target" is not. A name of several words also masks its first word,
as filers call themselves ("Ford" for Ford Motor), unless the text writes that word in lower case,
which marks it as an ordinary word ("General" for General Motors); one-word subsidiary names get the
same test ("Domestic"), and names that are places or filing vocabulary are never masked.

Acronyms and tickers match in upper case only, a ticker of one or two letters (Ford's "F") only
after an exchange's name, and every symbol after an exchange's name is masked, so that
"TWSE: 2330" does not name TSMC either. Web and e-mail addresses are masked whole, since they carry
the name. Brands keep a number per Source in the order the Source's reports first list them, so a
brand has the same placeholder in all of its disclosures.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from disprop.llm import Task

COMPANY = "[Company]"
TICKER = "[Ticker]"
LINK = "[Link]"

# The item that holds the business description, by form; a 40-F's is in an exhibit, found by its
# heading as in reports that were not split at their items.
BUSINESS_SECTIONS = {"10-K": "1", "10-KT": "1", "20-F": "4"}
OPENING_CHARACTERS = 16_000
# Enough for about a hundred names with their quotes.
MAX_OUTPUT_TOKENS = 8_192

_BUSINESS_HEADING = re.compile(
    r"(?:item\s*\d+[a-z]?\.?\s*[:.\-\u2013\u2014]?\s*)?(?:\d+\.\s*)?(?:our\s+)?"
    r"(?:business(?:\s+overview)?|business\s+(?:&|and)\s+strategy|"
    r"description\s+of\s+(?:the|our)\s+business|information\s+on\s+the\s+company|"
    r"products?(?:\s+portfolio)?(?:\s+and\s+services)?)\.?",
    re.IGNORECASE,
)
_WORD = re.compile(r"[a-z0-9]+")
_LEGAL_FORM = (
    r"(?:[\s,]+(?:Inc|Incorporated|Corp|Corporation|Co|Company|Ltd|Limited|LLC|L\.L\.C|plc|"
    r"N\.?V|S\.?A|AG|SE|Holdings?|Group)\.?)*"
)
_EXCHANGE_SYMBOL = re.compile(
    r"\b((?:NYSE(?: American| Arca)?|Nasdaq(?: Global Select Market| Global Market)?|NASDAQ|"
    r"TSXV?|TWSE|TPEx|TSE|LSE|Euronext(?: Amsterdam| Paris)?|HKEX|SEHK|ASX|SIX)\s*:\s*)"
    r"[A-Z0-9][A-Z0-9.\-]{0,9}\b"
)
_ADDRESS = re.compile(
    r"\b(?:https?://|www\.)\S+|\b[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+|"
    r"\b[\w\-]+(?:\.[\w\-]+)*\.(?:com|net|org|io|co|tw|nl|ca|de|jp|cn|kr|uk|eu)\b(?:/\S*)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ReportBlock:
    section: str
    text: str
    table: bool


def business_opening(form: str, blocks: Sequence[ReportBlock]) -> str:
    """The first characters of a report's business description.

    A report split at its items starts at its business item; any other starts at its first
    business heading, as "Our Products" or "4. Our Business & Strategy", or at its beginning.
    """
    section = BUSINESS_SECTIONS.get(form)
    selected = [block for block in blocks if section is not None and block.section == section]
    if not selected:
        start = next(
            (
                index
                for index, block in enumerate(blocks)
                if not block.table and _BUSINESS_HEADING.fullmatch(block.text.strip())
            ),
            0,
        )
        selected = list(blocks[start:])
    parts: list[str] = []
    size = 0
    for block in selected:
        if parts and size + len(block.text) > OPENING_CHARACTERS:
            break
        parts.append(block.text)
        size += len(block.text) + 1
    return "\n".join(parts)[:OPENING_CHARACTERS]


class Brand(BaseModel):
    """A name under which the filer sells, as one sentence of the passage states it."""

    model_config = ConfigDict(extra="forbid")

    quote: str
    name: str


class BrandNames(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brands: list[Brand]


SYSTEM = """You list the names under which a company sells, from the start of the business \
description in its annual report. The company that filed the report is the filer.
List each name the passage uses for the filer's own products, product lines, models, services, \
platforms and named technologies, the brands and trade names it sells them under, and any trade \
name it uses for itself other than its legal name, as written in the passage: for example \
"iPhone", "Model Y", "737 MAX", "Pine-Sol", "GeForce", "CoWoS" or "Supermicro".
Do not list the filer's legal names, which are handled separately; other companies' names or \
brands, including those of customers, suppliers, partners and licensors; generic product \
categories ("smartphones", "electric vehicles", "data center"); standards and technologies the \
filer does not own ("5G", "Bluetooth", "Wi-Fi", "Android"); names of segments that only describe \
a business ("Automotive", "Pharmacy Services"); or places, people, regulators and indexes.
Fields of each name:
- quote: text copied character for character from the passage, at most one sentence, that names \
it; when the name is far from the start of a list, copy the list's lead-in and the name joined \
with " ... ", as in "Our brands include ... Pine-Sol".
- name: the name exactly as written in the quote.
List each name once. Return an empty list when the passage names none of the filer's brands."""

BRAND_TASK = Task(
    name="brand_names",
    version="1",
    system=SYSTEM,
    output=BrandNames,
    max_tokens=MAX_OUTPUT_TOKENS,
)


def render(filer: str, report: str, text: str) -> str:
    return f"Filer: {filer}\nReport: {report}\n\n{text}"


@dataclass(frozen=True)
class _Term:
    pattern: str
    # The lower-case first word, so a text is searched only for terms it could contain.
    first_word: str
    placeholder: str
    # Matched in any capitalization, so it counts only where it starts with a capital or digit.
    proper: bool = False
    # A one-word name that the text also writes in lower case is an ordinary word there.
    ordinary_if_lower: str | None = None
    # The length of the longest name it matches, so longer names win at the same position.
    length: int = 0


def _bounded(pattern: str) -> str:
    return rf"(?<![\w&]){pattern}(?![\w&])"


def _name_term(key: str, *, ordinary_if_lower: bool) -> _Term:
    words = key.split()
    parts = ["(?:and|&)" if word == "and" else re.escape(word) for word in words]
    return _Term(
        pattern=_bounded(rf"(?i:{r'[\s\-.,]*'.join(parts)}{_LEGAL_FORM})"),
        first_word=words[0],
        placeholder=COMPANY,
        proper=True,
        ordinary_if_lower=key if ordinary_if_lower and len(words) == 1 else None,
        length=len(key),
    )


def _literal_term(forms: Iterable[str], placeholder: str) -> _Term | None:
    variants = sorted({form for form in forms if form}, key=len, reverse=True)
    words = _WORD.findall(variants[0].lower()) if variants else []
    if not words:
        return None
    return _Term(
        pattern=_bounded("(?:" + "|".join(re.escape(form) for form in variants) + ")"),
        first_word=words[0],
        placeholder=placeholder,
        length=len(variants[0]),
    )


class Mask:
    """Replaces one Source's names, tickers and brands in a text with placeholders."""

    def __init__(self, terms: Sequence[_Term]) -> None:
        self._terms = sorted(terms, key=lambda term: term.length, reverse=True)

    def __call__(self, text: str) -> str:
        masked = _ADDRESS.sub(LINK, text)
        masked = _EXCHANGE_SYMBOL.sub(rf"\1{TICKER}", masked)
        words = set(_WORD.findall(masked.lower()))
        present = [term for term in self._terms if term.first_word in words]
        if not present:
            return masked
        pattern = re.compile(
            "|".join(f"(?P<t{i}>{term.pattern})" for i, term in enumerate(present))
        )
        lower_words = set(re.findall(r"\b[a-z][a-z0-9]*\b", masked))

        def replace(match: re.Match[str]) -> str:
            term = present[int((match.lastgroup or "t0")[1:])]
            found = match.group(0)
            if term.proper and not (found[0].isupper() or found[0].isdigit()):
                return found
            if term.ordinary_if_lower is not None and term.ordinary_if_lower in lower_words:
                return found
            return term.placeholder

        return pattern.sub(replace, masked)


def build_mask(
    names: Iterable[tuple[str, str]],
    brands: Sequence[str],
    excluded: frozenset[str] = frozenset(),
) -> Mask:
    """A Source's Mask from its aliases' keys and kinds and its brands in placeholder order.

    `excluded` holds normalized words that are never masked as names, such as places.
    """
    terms: list[_Term] = []
    first_words: set[str] = set()
    for key, kind in names:
        if not key or key in excluded or key.isdigit():
            continue
        if kind == "acronym":
            term = _literal_term([key.upper()], COMPANY)
        elif kind == "ticker":
            term = _literal_term([key.upper()], TICKER) if len(key) >= 3 else None
        else:
            term = _name_term(key, ordinary_if_lower=kind == "subsidiary")
            if kind != "subsidiary" and " " in key:
                first_words.add(key.split()[0])
        if term is not None:
            terms.append(term)
    terms.extend(
        _name_term(word, ordinary_if_lower=True)
        for word in sorted(first_words)
        if len(word) >= 3 and word not in excluded and not word.isdigit()
    )
    for number, brand in enumerate(brands, start=1):
        term = _literal_term([brand, brand.upper(), brand.title()], f"[Brand {number}]")
        if term is not None:
            terms.append(term)
    return Mask(terms)


def brand_order(brands: Iterable[str]) -> list[str]:
    """Brands in order of first listing, each once, compared without case or extra spaces."""
    seen: set[str] = set()
    ordered: list[str] = []
    for brand in brands:
        key = " ".join(brand.casefold().split())
        if key and key not in seen:
            seen.add(key)
            ordered.append(" ".join(brand.split()))
    return ordered
