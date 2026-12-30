"""Strict date-only structured filter parsing.

``date_value`` accepts exactly one input shape: a plain ``str`` of ten
ASCII characters in ``YYYY-MM-DD`` form with a four-digit year in
``0001..9999`` and a valid Gregorian calendar date. It returns the exact
``datetime.date``. Every other input raises ``ValueError``.
"""

import datetime

__all__ = ["date_value"]

_DIGITS = frozenset("0123456789")
_ERROR_MESSAGE = "expected strict YYYY-MM-DD date string"


def _is_ascii_digit(ch: str) -> bool:
    return ch in _DIGITS


def date_value(value):
    """Return the ``datetime.date`` for a strict ``YYYY-MM-DD`` string.

    Accepts only a plain ``str`` (not a subclass) of exactly ten ASCII
    characters: four digits, ``-``, two digits, ``-``, two digits, with a
    year in ``0001..9999`` and a valid calendar date. Surrogates, any
    non-ASCII character, whitespace, alternate ISO forms (week dates,
    timestamps, compact dates, unpadded fields), ``date`` objects, ``None``
    and every other type are rejected with ``ValueError``.

    The error message never echoes the input.
    """
    if type(value) is not str:
        raise ValueError(_ERROR_MESSAGE)
    if len(value) != 10:
        raise ValueError(_ERROR_MESSAGE)
    if not value.isascii():
        raise ValueError(_ERROR_MESSAGE)
    if (
        value[4] != "-"
        or value[7] != "-"
        or not all(
            _is_ascii_digit(value[i]) for i in (0, 1, 2, 3, 5, 6, 8, 9)
        )
    ):
        raise ValueError(_ERROR_MESSAGE)
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ValueError(_ERROR_MESSAGE) from None
