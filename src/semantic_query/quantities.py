"""Exact quantity and timestamp comparisons (stdlib only)."""
import re
from datetime import datetime, timedelta, timezone
from fractions import Fraction

__all__ = ["compare_quantity", "compare_time"]

# unit -> (dimension, factor to the dimension's base unit as an exact Fraction)
_UNITS = {
    "mg": ("mass", Fraction(1, 1000000)),
    "g": ("mass", Fraction(1, 1000)),
    "kg": ("mass", Fraction(1)),
    "mm": ("length", Fraction(1, 1000)),
    "cm": ("length", Fraction(1, 100)),
    "m": ("length", Fraction(1)),
    "ms": ("time", Fraction(1, 1000)),
    "s": ("time", Fraction(1)),
    "min": ("time", Fraction(60)),
    "h": ("time", Fraction(3600)),
}
_OPS = {
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
    ">=": lambda a, b: a >= b,
    ">": lambda a, b: a > b,
}
# plain finite decimal: optional leading '-', integer part, optional fraction
_NUMBER_RE = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_MAX_DECIMAL_CHARS = 26  # '-' + 24 digits + '.'
_MAX_DIGITS = 24


def _parse_decimal(text):
    """Parse a strict decimal string into an exact Fraction."""
    # Length is bounded before the regex runs; fullmatch forbids a terminal newline.
    if not isinstance(text, str) or not text.isascii() or not text or len(text) > _MAX_DECIMAL_CHARS:
        raise ValueError(f"invalid decimal value: {text!r}")
    if not _NUMBER_RE.fullmatch(text):
        raise ValueError(f"invalid decimal value: {text!r}")
    if len(text) - text.count(".") - text.count("-") > _MAX_DIGITS:
        raise ValueError(f"decimal value has more than {_MAX_DIGITS} digits: {text!r}")
    return Fraction(text)


def _unit_factor(unit):
    try:
        return _UNITS[unit]
    except (KeyError, TypeError):
        raise ValueError(f"unsupported unit: {unit!r}") from None


def compare_quantity(left, unit, op, right, target_unit=None):
    """Compare ``left unit`` ``op`` ``right target_unit`` exactly.

    Values must be plain finite decimal strings (ASCII, no spaces, no exponent,
    at most 24 digits). Units are restricted to g/kg/mg, m/cm/mm, s/ms/min/h.
    Raises ValueError for invalid values, units, operators or mismatched
    dimensions. Returns a bool.
    """
    # Non-string / unhashable ops must fail with ValueError, not TypeError.
    if not isinstance(op, str) or op not in _OPS:
        raise ValueError(f"unsupported operator: {op!r}")
    left_value = _parse_decimal(left)
    right_value = _parse_decimal(right)
    left_dim, left_factor = _unit_factor(unit)
    right_dim, right_factor = _unit_factor(target_unit) if target_unit is not None else (left_dim, left_factor)
    if left_dim != right_dim:
        raise ValueError(f"mismatched dimensions: {unit!r} ({left_dim}) vs {target_unit!r} ({right_dim})")
    left_base = left_value * left_factor
    right_base = right_value * right_factor
    return _OPS[op](left_base, right_base)


# YYYY-MM-DDTHH:MM:SS[.1-6 digits](Z | +/-HH:MM)
_TS_RE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?"
    r"(Z|[+-]\d{2}:\d{2})"
)
_MAX_TS_CHARS = 35  # 2024-01-01T00:00:00.123456+00:00


def _parse_timestamp(text):
    """Parse a strict ISO-8601 timezone-aware timestamp into an aware datetime (UTC)."""
    # Length is bounded before the regex runs; fullmatch forbids a terminal newline.
    if not isinstance(text, str) or not text.isascii() or not text or len(text) > _MAX_TS_CHARS:
        raise ValueError(f"invalid timestamp: {text!r}")
    match = _TS_RE.fullmatch(text)
    if not match:
        raise ValueError(f"invalid timestamp: {text!r}")
    year, month, day, hour, minute, second = (int(g) for g in match.groups()[:6])
    fraction = match.group(7) or ""
    microsecond = int((fraction + "000000")[:6]) if fraction else 0
    offset = match.group(8)
    if offset == "Z":
        tz = timezone.utc
    else:
        off_hours, off_minutes = int(offset[1:3]), int(offset[4:6])
        if off_minutes > 59 or off_hours * 60 + off_minutes > 14 * 60:
            raise ValueError(f"invalid UTC offset in timestamp: {text!r}")
        tz = timezone(timedelta(hours=off_hours, minutes=off_minutes) * (-1 if offset[0] == "-" else 1))
    try:
        parsed = datetime(year, month, day, hour, minute, second, microsecond, tzinfo=tz)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:  # UTC shift may leave datetime's range
        raise ValueError(f"invalid timestamp: {text!r}") from exc


def compare_time(value, start, end):
    """Return True if ``start <= value < end`` (half-open), comparing instants.

    All three arguments must be strict ISO-8601 timezone-aware timestamps of
    the form YYYY-MM-DDTHH:MM:SS[.1-6 digits](Z or +/-HH:MM). Naive timestamps
    are rejected (no local-time assumptions). Raises ValueError for invalid
    timestamps or an empty/inverted range.
    """
    value_dt = _parse_timestamp(value)
    start_dt = _parse_timestamp(start)
    end_dt = _parse_timestamp(end)
    if not start_dt < end_dt:
        raise ValueError("empty or inverted time range")
    return start_dt <= value_dt < end_dt
