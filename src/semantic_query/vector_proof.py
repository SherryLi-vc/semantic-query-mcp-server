"""Validation of observed vector routes against declared vector counts."""

_ERROR = "invalid vector proof"


def _require(condition):
    if not condition:
        raise ValueError(_ERROR)


def _check_name(value):
    _require(type(value) is str)
    _require(bool(value))
    _require(value == value.strip())
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(_ERROR) from None


def check_vectors(rows, *, counts, scored, expected=None) -> None:
    """Validate that observed vector routes agree with declared counts.

    ``rows`` is a list of records; each record is a list of
    ``(predicate, field)`` routes. ``counts`` maps each known predicate to
    the number of records routing through it, and ``scored`` is the number
    of records routing through every counted predicate, including those
    with a zero count (zero when ``counts`` is empty).
    ``expected`` optionally pins the field for every counted predicate.
    Raises ``ValueError`` on any structural or semantic mismatch.
    """
    _require(type(rows) is list)
    _require(type(counts) is dict)
    _require(type(scored) is int)
    _require(scored >= 0)

    for predicate, count in counts.items():
        _check_name(predicate)
        _require(type(count) is int)
        _require(count >= 0)

    if expected is not None:
        _require(type(expected) is dict)
        _require(len(expected) == len(counts))
        for predicate, field in expected.items():
            _check_name(predicate)
            _check_name(field)
            _require(predicate in counts)

    routed = dict.fromkeys(counts, 0)
    field_of = {}
    fully_routed = 0

    for record in rows:
        _require(type(record) is list)
        seen = set()
        for route in record:
            _require(type(route) is tuple)
            _require(len(route) == 2)
            predicate, field = route
            _check_name(predicate)
            _check_name(field)
            _require(predicate in counts)
            _require(predicate not in seen)
            seen.add(predicate)
            if expected is not None:
                _require(field == expected[predicate])
            known = field_of.setdefault(predicate, field)
            _require(known == field)
        for predicate in seen:
            routed[predicate] += 1
        if counts and len(seen) == len(counts):
            fully_routed += 1

    for predicate, count in counts.items():
        _require(routed[predicate] == count)

    _require(scored == fully_routed)
