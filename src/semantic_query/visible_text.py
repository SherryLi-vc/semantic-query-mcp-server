"""Conservative comparison key for overlap review of held-out evaluation text.

``visible_key`` builds a lossy-but-careful string used only to detect whether
evaluation text leaks into other material.  It is not a general-purpose
normaliser: it deliberately keeps punctuation, digits and accents so that
look-alike but distinct text is not merged.
"""

from __future__ import annotations

import unicodedata
from typing import Final

__all__ = ["visible_key"]

_VARIATION_SELECTORS: Final[frozenset[int]] = frozenset(
    range(0xFE00, 0xFE10)
) | frozenset(range(0xE0100, 0xE01F0))

_BAD_INPUT: Final[str] = "visible_key requires a plain str that is UTF-8 encodable"
_EMPTY_RESULT: Final[str] = "visible_key produced an empty comparison key"


def visible_key(text: str) -> str:
    """Return a conservative comparison key for ``text``.

    Steps: drop Unicode ``Cf`` characters and variation selectors, NFKC,
    casefold, NFKC again, collapse whitespace runs to one ASCII space, trim.

    Raises:
        ValueError: ``text`` is not a plain ``str``, is not UTF-8 encodable
            (e.g. lone surrogates), or normalises to an empty string.  The
            message never echoes the input and no exception is chained.
    """
    if type(text) is not str:
        raise ValueError(_BAD_INPUT) from None
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(_BAD_INPUT) from None

    stripped = "".join(
        ch
        for ch in text
        if ord(ch) not in _VARIATION_SELECTORS and unicodedata.category(ch) != "Cf"
    )
    key = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", stripped).casefold())
    key = " ".join(key.split())
    if not key:
        raise ValueError(_EMPTY_RESULT) from None
    return key
