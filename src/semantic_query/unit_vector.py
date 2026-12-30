"""Decode a canonical base64 unit-vector encoding into a tuple of floats."""

import base64
import math
import struct

__all__ = ["decode_unit"]

_MAX_DIMENSION = 4096
_NORM_TOLERANCE = 1e-5
_ERROR_MESSAGE = "invalid unit vector encoding"


def decode_unit(raw, dimension):
    """Decode canonical padded base64 of little-endian float32 unit vector.

    The result is a tuple of plain floats of exactly ``dimension`` entries
    whose Euclidean norm is within 1e-5 of 1.0. No normalization is performed.
    All invalid inputs raise a generic ``ValueError`` without echoing input.
    """
    if type(raw) is not str or type(dimension) is not int:
        raise ValueError(_ERROR_MESSAGE)
    if dimension < 1 or dimension > _MAX_DIMENSION:
        raise ValueError(_ERROR_MESSAGE)

    byte_count = dimension * 4
    encoded_length = 4 * ((byte_count + 2) // 3)
    if len(raw) != encoded_length:
        raise ValueError(_ERROR_MESSAGE)

    try:
        data = base64.b64decode(raw, validate=True)
    except Exception:
        raise ValueError(_ERROR_MESSAGE) from None
    if len(data) != byte_count:
        raise ValueError(_ERROR_MESSAGE)

    try:
        canonical = base64.b64encode(data).decode("ascii")
    except Exception:
        raise ValueError(_ERROR_MESSAGE) from None
    if canonical != raw:
        raise ValueError(_ERROR_MESSAGE)

    values = struct.unpack("<%df" % dimension, data)
    for value in values:
        if not math.isfinite(value):
            raise ValueError(_ERROR_MESSAGE)
    if not abs(math.hypot(*values) - 1.0) <= _NORM_TOLERANCE:
        raise ValueError(_ERROR_MESSAGE)
    return values
