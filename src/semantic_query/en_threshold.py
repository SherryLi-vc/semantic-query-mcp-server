"""Detect explicit English numeric comparisons before semantic planning.

``detected`` is a pure, case-insensitive predicate.  It never filters or
rewrites anything; callers decide what to do with a positive result.
"""
import re

__all__ = ["detected"]

_MAX_LEN = 4096

# Signed decimal number; boundaries reject prefix-only hits like "5G".
_NUM = r"(?<![\w.])[+-]?\d+(?:\.\d+)?(?!\w|\.\d)"
# Units must be separated from the number ("5G" is not 5 grams).
_UNIT = (
    r"(?:\s*%|\s+(?:kilograms?|milligrams?|millimetres?|millimeters?|centimetres?|"
    r"centimeters?|metres?|meters?|milliseconds?|seconds?|minutes?|hours?|retries|"
    r"retry|times|tries|kg|mg|mm|cm|ms|min|g|s|m|h)\b)?"
)
_PRE = (
    r"(?<!\w)(?:no\s+more\s+than|no\s+less\s+than|at\s+or\s+above|at\s+or\s+below|"
    r"at\s+least|at\s+most|less\s+than|fewer\s+than|greater\s+than|more\s+than|"
    r"up\s+to|minimum\s+of|maximum\s+of|under|over|above|below)\s+"
)
_SUF = r"\s+or\s+(?:more|fewer|less|higher|lower)(?!\w)"

# Flat alternation, no nested repetition: linear on long digit runs.
_PATTERN = re.compile(
    rf"(?:{_PRE}{_NUM}{_UNIT}"
    rf"|{_NUM}{_UNIT}{_SUF}"
    rf"|\bfrom\s+{_NUM}{_UNIT}\s+to\s+{_NUM}{_UNIT}"
    rf"|\bbetween\s+{_NUM}{_UNIT}\s+and\s+{_NUM}{_UNIT})",
    re.IGNORECASE,
)


def detected(text: str) -> bool:
    """Return True if ``text`` contains an explicit English numeric comparison."""
    if type(text) is not str or len(text) > _MAX_LEN:
        raise ValueError("text must be a plain str of at most 4096 characters")
    return _PATTERN.search(text.lower()) is not None
