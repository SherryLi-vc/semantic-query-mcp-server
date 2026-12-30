"""Detect explicit English measurement thresholds in plain text.

A threshold combines a comparator or range with an explicit number and a
measurement unit (time, mass, length, retries/attempts).  No conversion is
performed.
"""

import re

__all__ = ["detected"]

_MAX_LEN = 4096

_NUM_WORDS = sorted(
    (
        "one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty "
        "fifty sixty seventy eighty ninety hundred thousand million billion half "
        "quarter a an zero"
    ).split(),
    key=len,
    reverse=True,
)

_UNIT_WORDS = sorted(
    (
        "nanosecond nanoseconds microsecond microseconds millisecond milliseconds "
        "second seconds minute minutes hour hours day days week weeks month months "
        "year years gram grams kilogram kilograms milligram milligrams tonne tonnes "
        "ton tons ounce ounces pound pounds meter meters metre metres kilometer "
        "kilometers kilometre kilometres centimeter centimeters centimetre "
        "centimetres millimeter millimeters millimetre millimetres inch inches "
        "foot feet yard yards mile miles retry retries attempt attempts "
        "ms secs sec mins min hrs hr kg mg mm cm km ft oz lbs lb yd mi"
    ).split(),
    key=len,
    reverse=True,
)

_SINGLE_LETTER_UNITS = ("s", "m", "g", "h")

_COMPARATORS = sorted(
    (
        "at least", "at most", "at minimum", "at maximum", "no more than",
        "no less than", "no greater than", "no fewer than", "less than",
        "fewer than", "greater than", "more than", "under", "below", "over",
        "above", "within", "up to", "minimum of", "maximum of",
    ),
    key=len,
    reverse=True,
)


def _ci(word):
    """Case-insensitive regex for a fixed word."""
    return "".join(
        "[" + ch.lower() + ch.upper() + "]" if ch.isalpha() else re.escape(ch)
        for ch in word
    )


_WORDS = "|".join(_ci(w) for w in _NUM_WORDS)
_WORD = r"(?<![A-Za-z])(?:" + _WORDS + r")(?![A-Za-z])"
_NUM = (
    r"(?:\d{1,9}(?:\.\d{1,9})?"
    r"|(?>(?:" + _WORD + r")(?:[\s-]+(?:" + _WORD + r")){0,7})"
    r"(?:\s+" + _ci("and") + r"\s+" + _ci("a") + r"\s+" + _ci("half") + r")?)"
)

# Single-letter units need a leading guard so "5G" (digits glued to a letter)
# is not mistaken for "5 g".
_UNIT = "|".join(
    [_ci(w) for w in _UNIT_WORDS]
    + [r"(?<![A-Za-z0-9])" + _ci(c) for c in _SINGLE_LETTER_UNITS]
)
_UNIT_RE = r"(?:" + _UNIT + r")(?![A-Za-z])"

_PATTERN = re.compile(
    r"(?<![A-Za-z])(?:" + "|".join(_ci(w) for w in _COMPARATORS) + r")\s++"
    + _NUM + r"\s*" + _UNIT_RE
    + r"|(?<![A-Za-z])(?:" + _ci("between") + "|" + _ci("from") + r")\s++"
    + _NUM + r"(?:\s*" + _UNIT_RE + r")?\s+(?:"
    + _ci("and") + "|" + _ci("to") + r")\s++" + _NUM + r"\s*" + _UNIT_RE
    + r"|" + _NUM + r"\s*" + _UNIT_RE + r"\s+" + _ci("or") + r"\s+(?:"
    + _ci("more") + "|" + _ci("less") + r")(?![A-Za-z])"
)


def detected(text: str) -> bool:
    """Return True if *text* contains an explicit measurement threshold."""
    if type(text) is not str:
        raise ValueError("text must be a plain str")
    if len(text) > _MAX_LEN:
        raise ValueError("text exceeds the maximum supported length")
    return _PATTERN.search(text) is not None
