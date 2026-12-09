"""Passages of annual reports and the high-recall lexical filter that selects candidates (spec 5.3).

A passage is a paragraph, a list with its lead-in, or a table, within one section; the nearest
heading above it travels with it as context, and a paragraph broken by a page break is joined
again. The filter selects a passage that names an organization other than the filer and uses a
relationship word, or that states a concentration of customers or sources, which also catches
Unnamed dependencies.

An organization name is a capitalized word sequence that is a known company name, ends in a legal
form, or holds a proper noun: a word the report never writes in lower case. A word capitalized
because it starts a sentence or a table cell is dropped when the report also writes it in lower
case, and common filing vocabulary ("Board of Directors", "GAAP") and the filer's own names, with
the names it gives its units ("Ford Credit"), are never counterparties.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from disprop.entities import LEGAL_FORMS, acronyms, normalize_name, short_form, term_list

# Passages longer than this are split at block boundaries.
MAX_PASSAGE_LENGTH = 4_000
# A block this short without closing punctuation is a heading.
MAX_HEADING_LENGTH = 120
# List items joined to a lead-in ending with a colon.
MAX_LIST_ITEM_LENGTH = 600
MAX_NAME_WORDS = 8

RELATIONSHIP = re.compile(
    r"\b(?:customers?|clients?|suppl(?:y|ies|ied|iers?|ying)|vendors?|sourc(?:e[sd]?|ing)|"
    r"procure(?:s|d|ment)?|purchas(?:e[sd]?|ing|ers?)|buy(?:s|ing|ers?)?|bought|"
    r"manufactur(?:e[sdr]?|ers|ing)|foundr(?:y|ies)|fabs?|subcontract\w*|outsourc\w*|"
    r"assembl(?:e[sdr]?|ers|y|ies|ing)|contract(?:s|ed|ors?)?|agreements?|arrangements?|"
    r"licens(?:e[sde]?|es|ing|ors?)|royalt(?:y|ies)|distribut(?:e[sd]?|ing|ion|ors?)|"
    r"resell(?:ers?|s)?|wholesal(?:e|ers?)|retail(?:ers?)?|dealers?|partners?(?:hips?)?|"
    r"alliances?|joint ventures?|collaborat\w*|OEMs?|original equipment manufacturers?|"
    r"sells?|sold|sales|revenues?|orders?|backlog|design wins?|qualif(?:y|ied|ication)|"
    r"compet(?:e[sd]?|ing|itors?|ition|itive)|rivals?|depend(?:s|ent|ence|ency)?|"
    r"rel(?:y|ies|ied|iance)|provid(?:e[sdr]?|ers|ing)|serv(?:e[sd]?|ing|ices)|acquir\w*|"
    r"merger|spin-?off|divest\w*|deliver\w*|ship(?:s|ped|ping|ments?|sets?)?|production|"
    r"programs?|platforms?|leas(?:e[sd]?|ing)|related[- ]part(?:y|ies)|award(?:s|ed)?|"
    r"design[- ]ins?|sockets?|wins?|won)\b",
    re.IGNORECASE,
)
CONCENTRATION = re.compile(
    r"\b(?:(?:largest|major|significant|principal|key|single|top|ten|five|two|three|one)\s+"
    r"(?:\w+\s+)?(?:customers?|clients?|suppliers?|vendors?|sources?|distributors?)|"
    r"customer\s+[A-Z]\b|sole[- ]sourc\w*|single[- ]sourc\w*|sole\s+suppliers?|"
    r"limited\s+number\s+of\s+(?:\w+\s+)?(?:customers?|suppliers?|sources?|vendors?)|"
    r"concentrat\w+|"
    r"accounted\s+for\s+(?:approximately\s+|about\s+|more\s+than\s+|over\s+|less\s+than\s+)?"
    r"\d+(?:\.\d+)?\s*%|\d+(?:\.\d+)?\s*%\s+of\s+(?:our\s+|the\s+|its\s+|total\s+|net\s+|"
    r"consolidated\s+)*(?:net\s+)?(?:sales|revenues?|purchases))",
    re.IGNORECASE,
)
# Where a word is capitalized because it starts a sentence, a list item or a table cell.
_SENTENCE_START = re.compile(r"(?:^|[.!?:;]\s+|\n\s*|\|\s*|[\u2022\u00b7\u25cf\uf0b7]\s*|\(\s*)$")
_WORD = re.compile(r"[A-Za-z][A-Za-z'\u2019]*")
_TOKEN = r"(?:[A-Z][\w&'\u2019.\-]*|[0-9]+[A-Za-z][\w&\-]*)"
_NAME_SPAN = re.compile(rf"(?<![\w&]){_TOKEN}(?:\s+(?:(?:of|and|the|for|de|&)\s+)?{_TOKEN})*")
_CONNECTORS = frozenset({"of", "and", "the", "for", "de", "&"})
_CLOSING = re.compile(r"[.!?:;)\]\"\u201d\u2019]$")
_BULLET = re.compile(
    r"^(?:[\u2022\u00b7\u25cf\u25aa\u25a0\u2013\u2014\-o\uf0b7]|\(?[a-z0-9]{1,3}[.)])\s"
)
_POSSESSIVE = re.compile(r"['\u2019]s?$")
_DEFINITION = re.compile(
    rf"(?P<name>{_TOKEN}(?:,?\s+(?:(?:of|and|the|for|de|&)\s+)?{_TOKEN})*),?\s+"
    r"(?:\(\s*(?:the\s+)?[\"\u201c]?|or\s+[\"\u201c]?)"
    r"(?P<acronym>[A-Z][A-Z0-9&]{1,9})[\"\u201d]?(?=[\s),.;]|$)"
)
_LEGAL_ENDINGS = frozenset(form.replace(" ", "") for form in LEGAL_FORMS)


def common_terms() -> set[str]:
    """Capitalized words and terms that are never organizations, in normalized form."""
    return set(term_list("general_terms.txt") | term_list("common_terms.txt"))


@dataclass(frozen=True)
class KnownNames:
    """Company names as looked up in text: full normalized names, and short forms and acronyms."""

    full: frozenset[str]
    other: frozenset[str]


def defined_acronyms(texts: Iterable[str], is_name: Callable[[list[str]], bool]) -> set[str]:
    """Acronyms a report defines for organization names.

    As "TSMC" in "Taiwan Semiconductor Manufacturing Company Limited (“TSMC”)" or "AMD" in
    "Advanced Micro Devices, Inc., or AMD".
    """
    found = set()
    for text in texts:
        for match in _DEFINITION.finditer(text):
            words = match.group("name").split()[-MAX_NAME_WORDS:]
            while words and not words[0][:1].isupper():
                words = words[1:]
            if words and is_name(words):
                found.add(_word_key(match.group("acronym")))
    return found


# Abbreviations that end with a period inside names: "U.S.", "Inc.", "Co.", initials.
_ABBREVIATION = re.compile(
    r"^(?:[A-Z]|(?:[A-Za-z]\.)+[A-Za-z]|Inc|Corp|Co|Ltd|Jr|Sr|Mr|Ms|Dr|St|No|Bros)\.$"
)


def _sentences(words: list[str]) -> list[list[str]]:
    """Split a capitalized word sequence where a sentence ends inside it."""
    segments: list[list[str]] = [[]]
    for word in words:
        segments[-1].append(word)
        if word.endswith(".") and not _ABBREVIATION.match(word):
            segments.append([])
    return [segment for segment in segments if segment]


def mid_sentence_words(texts: Iterable[str]) -> tuple[set[str], set[str]]:
    """The words a report capitalizes inside sentences, as proper nouns are, and those of them it
    also capitalizes standing alone ("sales to Walmart and Target")."""
    found: set[str] = set()
    alone: set[str] = set()
    for text in texts:
        for match in _NAME_SPAN.finditer(text):
            words = match.group().rstrip(".,").split()
            if _SENTENCE_START.search(text[: match.start()]):
                words = words[1:]
            found.update(_word_key(word) for word in words)
            # Names in a list stand alone: "Walmart and Target".
            listed = " ".join(words).replace(" & ", " and ").split(" and ")
            alone.update(_word_key(part) for part in listed if part and " " not in part)
    return found, alone


@dataclass(frozen=True)
class BlockRow:
    block: int
    section: str
    text: str
    table: bool
    bold: bool


@dataclass
class Passage:
    section: str
    heading: str | None
    first_block: int
    last_block: int
    text: str
    table: bool
    blocks: list[int] = field(default_factory=list)


def is_heading(row: BlockRow) -> bool:
    text = row.text
    if row.table or len(text) > MAX_HEADING_LENGTH:
        return False
    return row.bold or not _CLOSING.search(text)


def build_passages(rows: Sequence[BlockRow]) -> list[Passage]:
    """Group a report's blocks into passages, section by section, in reading order."""
    passages: list[Passage] = []
    heading: str | None = None
    section: str | None = None
    for index, row in enumerate(rows):
        if row.section != section:
            section, heading = row.section, None
        previous = passages[-1] if passages and passages[-1].section == section else None
        following = rows[index + 1] if index + 1 < len(rows) else None
        # A short line that goes on in lower case is a paragraph broken by a page break.
        broken = following is not None and following.text[:1].islower()
        if is_heading(row) and not broken and not _continues(previous, row):
            heading = row.text
            continue
        if previous is not None and _joins(previous, row):
            separator = "\n" if row.table or _BULLET.match(row.text) else " "
            previous.text = f"{previous.text}{separator}{row.text}"
            previous.last_block = row.block
            previous.blocks.append(row.block)
            continue
        passages.append(
            Passage(row.section, heading, row.block, row.block, row.text, row.table, [row.block])
        )
    return passages


def _continues(previous: Passage | None, row: BlockRow) -> bool:
    """A paragraph cut by a page break goes on in lower case."""
    return (
        previous is not None
        and not previous.table
        and not _CLOSING.search(previous.text)
        and row.text[:1].islower()
    )


def _joins(previous: Passage, row: BlockRow) -> bool:
    if len(previous.text) + len(row.text) > MAX_PASSAGE_LENGTH:
        return False
    if row.table:
        return previous.table
    if previous.table:
        return False
    if _continues(previous, row):
        return True
    in_list = previous.text.endswith(":") or "\n" in previous.text
    return (
        in_list
        and len(row.text) <= MAX_LIST_ITEM_LENGTH
        and bool(_BULLET.match(row.text) or previous.text.endswith(":"))
    )


@dataclass(frozen=True)
class Signals:
    names: list[str]
    relationship: list[str]
    concentration: list[str]

    @property
    def selected(self) -> bool:
        return bool(self.concentration) or (bool(self.names) and bool(self.relationship))


def _word_key(word: str) -> str:
    """A word as names are compared: folded, without punctuation or a possessive ending."""
    folded = unicodedata.normalize("NFKD", _POSSESSIVE.sub("", word))
    folded = "".join(character for character in folded if not unicodedata.combining(character))
    return re.sub(r"[^0-9a-z]+", "", folded.casefold().replace("&", "and"))


class NameFinder:
    """Organization names in one report's passages, other than the filer's own."""

    def __init__(
        self,
        *,
        known: KnownNames,
        common: set[str],
        vocabulary: set[str],
        filer_names: Iterable[str],
        texts: Iterable[str] = (),
    ) -> None:
        self._known = known
        self._common = common
        self._vocabulary = vocabulary
        self._self: set[str] = set()
        self._self_first: set[str] = set()
        for name in filer_names:
            key = normalize_name(name)
            if not key:
                continue
            self._self.update({key, short_form(key)})
            self._self.update(acronym.lower() for acronym in acronyms(name))
            self._self_first.add(key.split()[0])
        texts = list(texts)
        self._mid_sentence, self._alone = mid_sentence_words(texts)
        self._defined: set[str] = set()
        self._defined = defined_acronyms(texts, self._names)

    def find(self, text: str) -> list[str]:
        names = []
        for match in _NAME_SPAN.finditer(text):
            at_start = bool(_SENTENCE_START.search(text[: match.start()]))
            for segment in _sentences(match.group().split()):
                names.extend(self._segment_names(segment, at_start=at_start))
                at_start = True
        return names

    def _segment_names(self, words: list[str], *, at_start: bool) -> list[str]:
        words = [*words[:-1], words[-1].rstrip(".,")]
        if at_start and len(words) == 1:
            # A lone word that starts a sentence is a name only if the report also capitalizes it
            # inside sentences: alone if it is an ordinary word ("Target"), else at all ("Huawei").
            if not self._attested(words[0]):
                return []
        elif at_start and not self._starts_known(words):
            while words and (
                _word_key(words[0]) in self._vocabulary or _word_key(words[0]) in self._common
            ):
                words = words[1:]
        if not words:
            return []
        words[-1] = _POSSESSIVE.sub("", words[-1])
        name = " ".join(words)
        key = normalize_name(name)
        if key and key not in self._common and not self._is_self(key) and self._names(words):
            return [name]
        return []

    def _attested(self, word: str) -> bool:
        key = _word_key(word)
        if key in self._vocabulary or key in self._common:
            return key in self._alone
        return (
            key in self._mid_sentence
            or key in self._defined
            or key in self._known.full
            or key in self._known.other
        )

    def _starts_known(self, words: list[str]) -> bool:
        """Whether a sequence starts with a known company name, as "General Motors buys"."""
        keys = [_word_key(word) for word in words][:MAX_NAME_WORDS]
        for end in range(len(keys), 0, -1):
            key = " ".join(key for key in keys[:end] if key)
            if key in self._common or (end == 1 and len(keys) > 1):
                continue
            if key in self._known.full or (end > 1 and key in self._known.other):
                return True
        return False

    def _names(self, words: list[str]) -> bool:
        """Whether a capitalized word sequence names an organization."""
        keys = [_word_key(word) for word in words][:MAX_NAME_WORDS]
        for start in range(len(keys)):
            for end in range(start + 1, len(keys) + 1):
                key = " ".join(key for key in keys[start:end] if key)
                if key in self._common:
                    continue
                if end - start == 1 and (key in self._vocabulary or key in self._defined):
                    # An ordinary word is a name only as a company's full name standing alone,
                    # as "Target"; an acronym, when the report defines it for a name.
                    if key in self._defined or (len(keys) == 1 and key in self._known.full):
                        return True
                    continue
                if key in self._known.full or key in self._known.other:
                    return True
        if len(words) > 1 and keys[-1] in _LEGAL_ENDINGS:
            return True
        return any(self._is_proper(word, key) for word, key in zip(words, keys, strict=False))

    def _is_proper(self, word: str, key: str) -> bool:
        """A word the report never writes in lower case, as a name; acronyms do not count."""
        if not word[0].isupper() or word.isupper() or key in _CONNECTORS or key in self._common:
            return False
        parts = [_word_key(part) for part in word.split("-") if part]
        return all(part not in self._vocabulary and part not in self._common for part in parts)

    def _is_self(self, key: str) -> bool:
        key = re.sub(r" s$", "", key)
        first = key.split()[0]
        return (
            key in self._self
            or key in self._self_first
            or any(key.startswith(f"{name} ") for name in self._self)
            or (first in self._self_first and first not in self._vocabulary)
        )


def signals(text: str, heading: str | None, finder: NameFinder) -> Signals:
    context = f"{heading}\n{text}" if heading else text
    return Signals(
        names=finder.find(text),
        relationship=[match.group() for match in RELATIONSHIP.finditer(context)],
        concentration=[match.group() for match in CONCENTRATION.finditer(text)],
    )


def vocabulary(texts: Iterable[str]) -> set[str]:
    """The words a report writes in lower case, as `_word_key` compares them."""
    return {_word_key(word) for text in texts for word in _WORD.findall(text) if word.islower()}
