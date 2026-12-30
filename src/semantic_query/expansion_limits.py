"""Geometric expansion limit generation and validation."""


def expansion_limits(start, ceiling, *, factor=2):
    """Return geometrically increasing limits, clipped to the exact ceiling."""
    if any(type(value) is not int for value in (start, ceiling, factor)):
        raise ValueError("invalid limits")
    if not 1 <= start <= ceiling <= 100000 or not 2 <= factor <= 10:
        raise ValueError("invalid limits")

    limits = [start]
    current = start
    while current < ceiling:
        current = min(current * factor, ceiling)
        limits.append(current)
    return limits


def validate_limits(limits):
    """Validate an exact list of increasing limits and return an independent copy."""
    if type(limits) is not list or not 1 <= len(limits) <= 32:
        raise ValueError("invalid limits")

    previous = 0
    for limit in limits:
        if type(limit) is not int or not 1 <= limit <= 100000 or limit <= previous:
            raise ValueError("invalid limits")
        previous = limit
    return list(limits)
