"""Ordinary shares per American depositary share, from cover-page security titles.

A foreign issuer reports its ordinary shares outstanding while its ADSs trade, so market
capitalization divides the ADS price by this ratio. Titles state it in many ways: "each
representing five Ordinary Shares", "each ADS represents two Class B ordinary shares", "two
American depositary shares representing one Class A ordinary share", "each representing
one-fourth of one share".
"""

import re

_UNITS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "hundred": 100,
}
_FRACTIONS = {
    "half": 2,
    "third": 3,
    "fourth": 4,
    "quarter": 4,
    "fifth": 5,
    "sixth": 6,
    "eighth": 8,
    "tenth": 10,
    "twentieth": 20,
}
_NUMBER = r"\d[\d,]*(?:\.\d+)?|\d+/\d+|[a-z]+(?:[- ][a-z]+)?"
_IS_DEPOSITARY = re.compile(r"depositary|\bADSs?\b|\bADRs?\b", re.IGNORECASE)
_ADS = r"(?:american\s*depositary\s*shares?|ADSs?|ADRs?)"
_EACH_REPRESENTS = re.compile(
    rf"(?:each(?:\s+of\s+which)?|one)\s*(?:{_ADS})?\s*represent(?:s|ing)\s*(?P<count>{_NUMBER})\b",
    re.IGNORECASE,
)
_MANY_REPRESENT = re.compile(
    rf"(?P<adss>{_NUMBER})\s+{_ADS}\s+represent(?:s|ing)?\s*(?P<count>{_NUMBER})\b",
    re.IGNORECASE,
)
_EVERY_COUNT_REPRESENT = re.compile(
    rf"(?:every|each)\s+(?P<adss>{_NUMBER})\s+represent(?:s|ing)\s*(?P<count>{_NUMBER})\b",
    re.IGNORECASE,
)
_REPRESENTING = re.compile(rf"{_ADS}\s+represent(?:s|ing)\s*(?P<count>{_NUMBER})\b", re.IGNORECASE)
# "Seventy-two (72)" and "six (6)": the digits in parentheses state the number.
_SPELLED_WITH_DIGITS = re.compile(r"\b[a-z]+(?:-[a-z]+)?\s*\((\d[\d,]*)\)", re.IGNORECASE)


def _number(text: str) -> float | None:
    text = text.strip().lower().replace(",", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    if fraction := re.fullmatch(r"(\d+)/(\d+)", text):
        return int(fraction.group(1)) / int(fraction.group(2))
    words = re.split(r"[- ]", text)
    if len(words) == 2 and words[0] not in _UNITS:
        # A leading word such as "every" in "every two American depositary shares".
        words = words[1:]
    if len(words) == 2 and words[0] in _UNITS and words[1].rstrip("s") in _FRACTIONS:
        return _UNITS[words[0]] / _FRACTIONS[words[1].rstrip("s")]
    if len(words) == 2 and words[0] in _UNITS and words[1] in _UNITS:
        # "one hundred", or a number followed by an unrelated word: keep the first.
        return float(_UNITS[words[0]] * (_UNITS[words[1]] if words[1] == "hundred" else 1))
    if words[0] in _UNITS:
        return float(_UNITS[words[0]])
    return None


# A depositary agreement's statement of its ratio: "each American Depositary Share representing
# four (4) ordinary shares", "(Each American Depositary Share represents one deposited Share)",
# "Each ADS represents two (2) Shares". The count must be a number and be followed by shares, so
# "a specified number of shares" and "an integral number of Deposited Securities" do not count.
_COUNT = (
    r"(?:\d[\d,]*(?:\.\d+)?|\d+/\d+|"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|"
    r"forty|fifty|sixty|hundred)(?:[- ](?:half|third|fourth|quarter|fifth|tenth|hundred)s?)?)"
)
_STATEMENT = re.compile(
    r"(?:(?:each|one)\s+(?:american\s+depositary\s+share|depositary\s+share|ADS)|"
    r"(?:american\s+depositary\s+shares|ADSs)\s*(?:\([^)]{0,40}\))?,?\s+each)\s+"
    rf"represent(?:s|ing)\s+(?P<count>{_COUNT})(?:\s*\(\s*[\d.,/]+\s*\))?(?:\s+of\s+(?:one|an?))?"
    r"(?:\s+[\w-]+){0,4}?\s+shares?\b",
    re.IGNORECASE,
)
_EFFECTIVE = re.compile(r"\beffective\b|overstamp", re.IGNORECASE)


def ratio_statements(text: str) -> list[tuple[float, bool]]:
    """Ratios stated in a depositary document, each flagged when it announces a change."""
    found = []
    text = re.sub(r"\s+", " ", text)
    for match in _STATEMENT.finditer(text):
        count = _number(re.sub(r"\s+of\s+(?:one|an?)$", "", match.group("count")))
        if count:
            context = text[max(0, match.start() - 120) : match.start()]
            found.append((count, bool(_EFFECTIVE.search(context))))
    return found


def depositary_ratio(texts: list[str]) -> float | None:
    """The ratio a depositary filing states: its latest announced change, else its usual one."""
    statements = [statement for text in texts for statement in ratio_statements(text)]
    if not statements:
        return None
    changes = [count for count, effective in statements if effective]
    if changes:
        return changes[-1]
    counts = [count for count, _ in statements]
    return max(dict.fromkeys(counts), key=counts.count)


def ordinary_shares_per_ads(title: str | None) -> float | None:
    """The ratio stated in a depositary-share title, or None if the title states none."""
    if not title or not _IS_DEPOSITARY.search(title):
        return None
    text = _SPELLED_WITH_DIGITS.sub(r"\1", re.sub(r"\s+", " ", title))
    for pattern in (_MANY_REPRESENT, _EVERY_COUNT_REPRESENT):
        if found := pattern.search(text):
            adss, count = _number(found.group("adss")), _number(found.group("count"))
            if adss and count:
                return count / adss
    for pattern in (_EACH_REPRESENTS, _REPRESENTING):
        if (found := pattern.search(text)) and (count := _number(found.group("count"))):
            return count
    return None
