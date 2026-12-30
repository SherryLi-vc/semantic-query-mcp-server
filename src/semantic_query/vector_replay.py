"""Verify replayed text embeddings without depending on a model implementation."""

import math


_ERROR_MESSAGE = "vector replay verification failed"


def _is_unit_vector(vector, dimension):
    if type(vector) not in (list, tuple) or len(vector) != dimension:
        return False
    if any(
        type(value) is not float or not math.isfinite(value) for value in vector
    ):
        return False
    return abs(math.hypot(*vector) - 1.0) <= 1e-5


def _verify_batch(entries, dimension, encode):
    if type(dimension) is not int or not 1 <= dimension <= 4096:
        raise ValueError
    if type(entries) is not list or not 1 <= len(entries) <= 32:
        raise ValueError

    for entry in entries:
        if type(entry) is not tuple or len(entry) != 2:
            raise ValueError
        text, stored = entry
        if type(text) is not str or not text.strip():
            raise ValueError
        if any(0xD800 <= ord(character) <= 0xDFFF for character in text):
            raise ValueError
        if type(stored) is not tuple or not _is_unit_vector(stored, dimension):
            raise ValueError

    request = [(str(index), entry[0]) for index, entry in enumerate(entries)]
    returned = encode(request)

    if type(returned) is not list or len(returned) != len(entries):
        raise ValueError
    for entry, vector in zip(entries, returned):
        if not _is_unit_vector(vector, dimension):
            raise ValueError
        stored = entry[1]
        similarity = math.fsum(
            stored_value * returned_value
            for stored_value, returned_value in zip(stored, vector)
        )
        if not similarity > 0.9999:
            raise ValueError

    return len(entries)


def verify_batch(entries, dimension, encode):
    """Return the verified entry count or raise a generic ValueError."""
    try:
        return _verify_batch(entries, dimension, encode)
    except Exception:
        raise ValueError(_ERROR_MESSAGE) from None
