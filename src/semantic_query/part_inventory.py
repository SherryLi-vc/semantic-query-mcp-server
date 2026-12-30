"""Completion checks for grouped SQL part inventory counts."""

_KINDS = frozenset(("embed", "extract", "lexical"))
_STATUSES = frozenset(("EMPTY", "SUCCESS"))


def _require_text(value):
    """Raise ValueError unless value is plain nonblank trimmed UTF-8 text."""
    if type(value) is not str:
        raise ValueError("malformed text value")
    if not value or value != value.strip():
        raise ValueError("malformed text value")
    for character in value:
        if "\ud800" <= character <= "\udfff":
            raise ValueError("malformed text value")


def _require_count(value):
    """Raise ValueError unless value is a positive plain int."""
    if type(value) is not int or value <= 0:
        raise ValueError("malformed count value")


def _require_expected(expected):
    """Raise ValueError unless expected is a plain inventory mapping."""
    if type(expected) is not dict:
        raise ValueError("malformed expected inventory")
    for key, total in expected.items():
        if type(key) is not tuple or len(key) != 2:
            raise ValueError("malformed expected inventory")
        field, kind = key
        _require_text(field)
        _require_text(kind)
        if kind not in _KINDS:
            raise ValueError("malformed expected inventory")
        _require_count(total)


def inventory_complete(expected, groups):
    """Return True when grouped part counts exactly match ``expected``.

    ``expected`` maps exact ``(field, kind)`` tuples to positive plain int
    totals.  ``groups`` is a single-pass iterable of exact
    ``(field, kind, status, count)`` tuples.  Counts are summed per
    ``(field, kind)`` across statuses and must equal the expected totals with
    no extra keys and only SUCCESS/EMPTY statuses; any mismatch returns
    False.  Malformed input raises ValueError, and the iterable is always
    consumed in full before a decision is made.
    """
    _require_expected(expected)
    try:
        iterator = iter(groups)
    except TypeError:
        raise ValueError("malformed groups") from None

    totals = {}
    seen = set()
    matched = True
    for group in iterator:
        if type(group) is not tuple or len(group) != 4:
            raise ValueError("malformed group")
        field, kind, status, count = group
        _require_text(field)
        _require_text(kind)
        _require_text(status)
        _require_count(count)
        marker = (field, kind, status)
        if marker in seen:
            raise ValueError("duplicate group")
        seen.add(marker)
        if kind not in _KINDS or status not in _STATUSES:
            matched = False
        elif (field, kind) in expected:
            totals[(field, kind)] = totals.get((field, kind), 0) + count
        else:
            matched = False

    if not matched:
        return False
    for key, total in expected.items():
        if totals.get(key) != total:
            return False
    return True
