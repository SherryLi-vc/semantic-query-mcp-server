import re
from decimal import Decimal


_DECIMAL_PATTERN = re.compile(r"-?[0-9]+(?:[.][0-9]+)?")
_INT_LIMIT = 10**128
_ERROR_MESSAGE = "invalid decimal value"


def decimal_value(value):
    """Convert an exact built-in integer or decimal string to Decimal."""
    if type(value) is int:
        if abs(value) >= _INT_LIMIT:
            raise ValueError(_ERROR_MESSAGE)
        return Decimal(value)

    if type(value) is str:
        if len(value) > 128 or _DECIMAL_PATTERN.fullmatch(value) is None:
            raise ValueError(_ERROR_MESSAGE)
        return Decimal(value)

    raise ValueError(_ERROR_MESSAGE)
