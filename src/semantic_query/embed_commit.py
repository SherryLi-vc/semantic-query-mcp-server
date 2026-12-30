"""Atomic validation of one ID-aligned local encoder result before publication."""

import math
import struct

_MAX_IDS = 1024
_MAX_DIMENSION = 65536
_MAGNITUDE_LIMIT = 1.00001

_CALLBACK_ERRORS = (ValueError, TypeError, OverflowError, struct.error)


def _invalid():
    return ValueError("invalid embedding input")


def checked_vectors(ids, vectors, dimension, *, pack, unpack):
    """Validate one encoder result and return ``{id: packed payload}``.

    The whole input is validated before either callback is invoked. Each
    vector is passed to ``pack`` as a fresh copy; the nonempty plain ``str``
    it returns is handed to ``unpack`` exactly once, which is trusted to
    reject non canonical encodings and non unit norms.
    """
    if not callable(pack) or not callable(unpack):
        raise _invalid()
    if type(dimension) is not int or dimension < 1 or dimension > _MAX_DIMENSION:
        raise _invalid()
    if type(ids) is not list or type(vectors) is not list:
        raise _invalid()
    count = len(ids)
    if count < 1 or count > _MAX_IDS or len(vectors) != count:
        raise _invalid()

    seen = set()
    for identifier in ids:
        if type(identifier) is not str or not identifier or identifier.strip() != identifier:
            raise _invalid()
        if identifier in seen:
            raise _invalid()
        seen.add(identifier)

    for vector in vectors:
        if type(vector) is not list or len(vector) != dimension:
            raise _invalid()
        for component in vector:
            kind = type(component)
            if kind is float:
                if not math.isfinite(component) or abs(component) > _MAGNITUDE_LIMIT:
                    raise _invalid()
            elif kind is int:
                if component > _MAGNITUDE_LIMIT or component < -_MAGNITUDE_LIMIT:
                    raise _invalid()
            else:
                raise _invalid()

    payloads = {}
    for identifier, vector in zip(ids, vectors):
        try:
            payload = pack(list(vector))
        except _CALLBACK_ERRORS:
            raise _invalid() from None
        if type(payload) is not str or not payload:
            raise _invalid()
        try:
            unpack(payload, dimension)
        except _CALLBACK_ERRORS:
            raise _invalid() from None
        payloads[identifier] = payload
    return payloads
