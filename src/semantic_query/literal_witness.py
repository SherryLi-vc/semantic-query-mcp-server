"""Locate the first literal, case-insensitive occurrence of a phrase."""

import re

_WIDTH_MIN = 1
_WIDTH_MAX = 8192
_ERROR = "invalid literal_witness arguments"


def _has_surrogate(value):
    return any("\ud800" <= char <= "\udfff" for char in value)


def _validate(text, phrase, width):
    if type(text) is not str or _has_surrogate(text):
        raise ValueError(_ERROR)
    if type(phrase) is not str or _has_surrogate(phrase):
        raise ValueError(_ERROR)
    if not phrase.strip():
        raise ValueError(_ERROR)
    if type(width) is not int or not _WIDTH_MIN <= width <= _WIDTH_MAX:
        raise ValueError(_ERROR)


def literal_witness(text, phrase, *, width):
    """Return witness of first literal occurrence of phrase in text.

    Matching is case-insensitive via re.IGNORECASE on re.escape(phrase).
    Offsets are zero-based Unicode codepoints with exclusive end. Chunk
    numbers are zero-based inclusive, where chunk i spans
    [i * width, (i + 1) * width). Returns None when phrase is absent.
    """
    _validate(text, phrase, width)
    match = re.search(re.escape(phrase), text, re.IGNORECASE)
    if match is None:
        return None
    start, end = match.span()
    return {
        "quote": text[start:end],
        "start": start,
        "end": end,
        "first_chunk": start // width,
        "last_chunk": (end - 1) // width,
    }
