"""Company names: normalization, aliases and entity-resolution candidates (spec 5.4).

Names are compared in a normalized form: accents and case folded, "&" read as "and", punctuation
dropped, and legal forms ("Inc.", "Co., Ltd.", "S.A.") and SEC's state markers ("/DE/") removed
from the end, so "Taiwan Semiconductor Manufacturing Company Limited" and SEC's "TAIWAN
SEMICONDUCTOR MANUFACTURING CO LTD" are one name. An alias is a dated name of a company: its SEC
names with their Valid times, current and given up, the subsidiaries its annual reports list, known
from each report's acceptance, its tickers, and the acronym and first word of a name of several
words.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from importlib import resources

from disprop.documents import Block

# Legal forms removed from the end of a normalized name, longest first.
LEGAL_FORMS = (
    "co ltd", "co inc", "co llc", "l l c", "l p", "s a", "n v", "b v", "s p a", "k k", "s a s",
    "s r l", "incorporated", "corporation", "company", "limited", "inc", "corp", "co", "ltd",
    "llc", "lp", "llp", "plc", "ag", "sa", "nv", "bv", "se", "gmbh", "spa", "kk", "pte", "pty",
    "oyj", "ab", "asa", "sas", "sarl", "srl", "bhd", "berhad", "tbk", "pcl", "lc", "pc",
)  # fmt: skip
_LEGAL_FORM_END = re.compile(
    r"(?:(?:^|\s+)(?:" + "|".join(re.escape(form) for form in LEGAL_FORMS) + r"))+$"
)
_LEGAL_FORM_WORDS = frozenset(form for form in LEGAL_FORMS if " " not in form)
# Legal forms written as dotted letters, which split into one-letter words: "S.A." is ["s", "a"].
_DOTTED_FORMS = [
    form.split() for form in LEGAL_FORMS if all(len(part) == 1 for part in form.split(" "))
]
# Generic last words that names are often written without: "Micron" for Micron Technology.
SHORT_FORM_DROPS = frozenset(
    {
        "holdings", "holding", "group", "international", "technologies", "technology",
        "systems", "solutions", "industries", "enterprises", "worldwide", "com", "brands",
        "companies", "holdco", "usa", "platforms", "semiconductors",
    }
)  # fmt: skip
_STATE_MARKER = re.compile(r"\s*/[A-Za-z]{2,3}/?\s*$")
_ACRONYM_DOTS = re.compile(r"\b([A-Za-z])\.(?=[A-Za-z]\b)")
_NOT_WORD = re.compile(r"[^0-9a-z]+")
_CONNECTORS = frozenset({"of", "and", "the", "for", "de", "du", "la", "le", "der", "und"})
# Words in a subsidiary list that mark a header or a note rather than a name.
_ABBREVIATED_FORM_END = re.compile(r"\b(?:Inc|Corp|Co|Ltd|L\.P|S\.A|N\.V|B\.V|plc|L\.L\.C)\.$")
_SUBSIDIARY_HEADER = re.compile(
    r"jurisdiction|incorporat|organiz|subsidiar|percentage|ownership|owned by|name of|^name$|"
    r"state or|country|exhibit|pursuant|omitted|registrant|^\W*$|^ex-\d|\.html?\b|\.txt\b",
    re.IGNORECASE,
)
_LIST_MARKER = re.compile(r"^[\s\u2022\u25e6\u25aa\u25cf\u00b7\u2013\u2014-]+")
_TRAILING_PARENTHESIS = re.compile(r"\s*\([^()]*\)\s*$")
# A jurisdiction or branch after a dash: "Spirit AeroSystems France SARL - France".
_TRAILING_DASH = re.compile(r"\s+[-\u2013\u2014]\s+.{1,40}$")


def normalize_name(name: str) -> str:
    """The comparable form of a company name; empty if nothing but a legal form remains."""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = _STATE_MARKER.sub("", text)
    while _ACRONYM_DOTS.search(text):
        text = _ACRONYM_DOTS.sub(r"\1", text)
    text = text.casefold().replace("&", " and ")
    text = _NOT_WORD.sub(" ", text).strip()
    text = re.sub(r"^the\s+", "", text)
    return _LEGAL_FORM_END.sub("", text).strip()


def acronyms(name: str) -> set[str]:
    """Initials of a name of several words, as "AMD", with and without a trailing "Co".

    A legal form written with dots, such as "S.A." or "N.V.", is dropped as "SA" or "NV" is.
    """
    words = _NOT_WORD.sub(" ", _STATE_MARKER.sub("", name).casefold()).split()
    while words:
        if words[-1] in _LEGAL_FORM_WORDS and words[-1] not in ("co", "company"):
            words.pop()
            continue
        dotted = next((form for form in _DOTTED_FORMS if words[-len(form) :] == form), None)
        if dotted is None or len(words) == len(dotted):
            break
        del words[-len(dotted) :]
    initials = "".join(word[0] for word in words if word not in _CONNECTORS).upper()
    found = {initials} if len(initials) >= 2 else set()
    if words and words[-1] in ("co", "company") and len(initials) >= 3:
        found.add(initials[:-1])
    return found


def short_form(key: str) -> str:
    """A normalized name without its generic last words, as "micron" for "micron technology"."""
    words = key.split()
    while len(words) > 1 and words[-1] in SHORT_FORM_DROPS:
        words.pop()
    return " ".join(words)


def first_word(key: str) -> str | None:
    """The first word of a normalized name of several words, under which filings often name the
    company alone ("Delta" for Delta Air Lines), unless it is short, a number, a connector, or
    already the name's short form."""
    words = key.split()
    if len(words) < 2:
        return None
    word = words[0]
    if len(word) < 3 or word.isdigit() or word in _CONNECTORS or word == short_form(key):
        return None
    return word


def name_keys(name: str, *, with_acronyms: bool) -> set[str]:
    """The normalized forms under which a company's name is looked up in text."""
    key = normalize_name(name)
    if not key:
        return set()
    keys = {key, short_form(key)}
    if with_acronyms and len(key.split()) >= 3:
        keys.update(acronym.lower() for acronym in acronyms(name) if len(acronym) >= 3)
    return {key for key in keys if len(key) >= 2 and not key.isdigit()}


@cache
def term_list(name: str) -> frozenset[str]:
    """A list of normalized terms in `disprop/terms`, one per line, with "#" comment lines."""
    text = resources.files("disprop.terms").joinpath(name).read_text()
    return frozenset(line for line in text.splitlines() if line and not line.startswith("#"))


def subsidiary_names(blocks: Iterable[Block]) -> list[str]:
    """The subsidiary names in a subsidiary list (10-K Exhibit 21, 20-F Exhibit 8).

    Lists are tables of name, jurisdiction and sometimes ownership, or lines with the
    jurisdiction after a comma, a dash or in parentheses, often behind list markers.
    """
    places = term_list("general_terms.txt")
    names = []
    for block in blocks:
        text = block.text.split(" | ")[0] if block.table else block.text
        text = _LIST_MARKER.sub("", text).strip(" *\u2020\u2021")
        text = _TRAILING_PARENTHESIS.sub("", text)
        text = _TRAILING_DASH.sub("", text)
        place = text.rsplit(",", 1)
        if len(place) == 2 and normalize_name(place[1]) in places:
            text = place[0]
        text = text.strip(" ,;")
        if (
            len(text) < 3
            or len(text) > 150
            or text.startswith("(")
            or _SUBSIDIARY_HEADER.search(text)
            or not re.search(r"[A-Za-z]{2}", text)
            or (text.endswith(".") and not _ABBREVIATED_FORM_END.search(text))
        ):
            continue
        names.append(text)
    return names


@dataclass(frozen=True)
class Alias:
    cik: int
    name: str
    key: str
    kind: str
    # Valid time: when the name was the company's; open-ended when None.
    valid_from: datetime | None
    valid_to: datetime | None
    # When the alias became knowable, such as the acceptance of the report listing a subsidiary.
    known_at: datetime | None

    def known_by(self, moment: datetime) -> bool:
        return self.known_at is None or self.known_at <= moment

    def valid_at(self, moment: datetime) -> bool:
        return (self.valid_from is None or self.valid_from <= moment) and (
            self.valid_to is None or moment <= self.valid_to
        )


@dataclass(frozen=True)
class Candidate:
    cik: int
    alias: str
    # The alias's kind as known at the moment: a company's name it no longer had then is a
    # "former_name".
    kind: str
    # "exact" for a company's name valid then, "alias" for any other alias known then, "fuzzy"
    # for a similar name or alias known then.
    match: str
    score: float


# Alias kinds that name the company itself, matched first.
NAME_KINDS = ("name",)
FUZZY_KINDS = ("name", "short_name", "subsidiary")
MIN_FUZZY_SCORE = 0.5


def _trigrams(key: str) -> set[str]:
    padded = f"  {key} "
    return {padded[index : index + 3] for index in range(len(padded) - 2)}


class Resolver:
    """Date-valid candidates for a counterparty name: exact, alias and fuzzy matches (spec 5.4).

    Only aliases known by the moment of the disclosure are candidates. A company's own names match
    exactly while they are its name, and other aliases (short names, acronyms, first words,
    subsidiaries, tickers) and past names match as aliases; fuzzy matches compare character
    trigrams.
    """

    def __init__(self, aliases: Iterable[Alias]) -> None:
        self._aliases = list(aliases)
        self._by_key: dict[str, list[int]] = {}
        self._postings: dict[str, list[int]] = {}
        self._trigram_counts: list[int] = []
        for position, alias in enumerate(self._aliases):
            self._by_key.setdefault(alias.key, []).append(position)
            grams = _trigrams(alias.key) if alias.kind in FUZZY_KINDS else set()
            self._trigram_counts.append(len(grams))
            for gram in grams:
                self._postings.setdefault(gram, []).append(position)

    def candidates(self, name: str, moment: datetime, *, fuzzy_limit: int = 5) -> list[Candidate]:
        """Every exact and alias match, then the best fuzzy ones; callers rank and cut them."""
        key = normalize_name(name)
        if not key:
            return []
        best: dict[int, Candidate] = {}

        def offer(candidate: Candidate) -> None:
            current = best.get(candidate.cik)
            if current is None or _rank(candidate) < _rank(current):
                best[candidate.cik] = candidate

        for position in self._by_key.get(key, []):
            alias = self._aliases[position]
            if not alias.known_by(moment):
                continue
            exact = _is_name_then(alias, moment)
            kind = _kind_then(alias, moment)
            offer(Candidate(alias.cik, alias.name, kind, "exact" if exact else "alias", 1.0))
        grams = _trigrams(key)
        shared: dict[int, int] = {}
        for gram in grams:
            for position in self._postings.get(gram, []):
                shared[position] = shared.get(position, 0) + 1
        # In alias order, so that equal scores are cut the same way in every process, whatever
        # order the set of trigrams iterates in.
        for position, count in sorted(shared.items()):
            score = count / (len(grams) + self._trigram_counts[position] - count)
            alias = self._aliases[position]
            if score >= MIN_FUZZY_SCORE and alias.known_by(moment):
                kind = _kind_then(alias, moment)
                offer(Candidate(alias.cik, alias.name, kind, "fuzzy", round(score, 3)))
        ranked = sorted(best.values(), key=_rank)
        matched = [candidate for candidate in ranked if candidate.match != "fuzzy"]
        fuzzy = [candidate for candidate in ranked if candidate.match == "fuzzy"]
        return matched + fuzzy[:fuzzy_limit]


def _is_name_then(alias: Alias, moment: datetime) -> bool:
    return alias.kind in NAME_KINDS and alias.valid_at(moment)


def _kind_then(alias: Alias, moment: datetime) -> str:
    """The alias's kind as known at the moment: a name the company had given up is a former name.

    A name it gave up later is still its name, so a filing made before the rename learns nothing
    of it.
    """
    if alias.kind in NAME_KINDS:
        return "name" if alias.valid_at(moment) else "former_name"
    return alias.kind


def _rank(candidate: Candidate) -> tuple[int, float]:
    return ({"exact": 0, "alias": 1, "fuzzy": 2}[candidate.match], -candidate.score)
