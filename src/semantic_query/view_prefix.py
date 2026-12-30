"""Independent verification of a filtered paginated view prefix."""

import math


_HEX_DIGITS = frozenset("0123456789abcdef")


def _reject():
    raise ValueError("invalid input")


def _valid_text(value):
    return (
        type(value) is str
        and bool(value)
        and value == value.strip()
        and not any(0xD800 <= ord(character) <= 0xDFFF for character in value)
    )


def _valid_score(value):
    if type(value) is int:
        return value >= 0
    if type(value) is float:
        return math.isfinite(value) and value >= 0
    return False


def _valid_digest(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(character in _HEX_DIGITS for character in value)
    )


def _validate_rows(rows):
    ids = set()
    previous_id = None
    previous_score = None

    for current in rows:
        if type(current) is not tuple or len(current) != 4:
            _reject()
        row_id, score, category, row_digest = current
        if not _valid_text(row_id) or not _valid_text(category):
            _reject()
        if not _valid_score(score) or not _valid_digest(row_digest):
            _reject()
        if row_id in ids:
            _reject()
        if previous_id is not None and (
            score > previous_score
            or (score == previous_score and row_id <= previous_id)
        ):
            _reject()

        ids.add(row_id)
        previous_id = row_id
        previous_score = score

    return ids


def verify_prefix(parent, selected, *, scope, group):
    """Validate *selected* against the known filtered prefix of *parent*."""
    if type(parent) is not list or type(selected) is not list:
        _reject()
    if type(scope) is not int or scope < 0 or not _valid_text(group):
        _reject()
    if len(parent) > scope or (scope > 0 and not parent):
        _reject()

    parent_ids = _validate_rows(parent)
    _validate_rows(selected)

    if any(current[2] != group for current in selected):
        _reject()

    known = [current for current in parent if current[2] == group]
    if len(selected) < len(known):
        _reject()
    for index, expected in enumerate(known):
        if selected[index] != expected:
            _reject()

    tail = selected[len(known):]
    if len(tail) > scope - len(parent):
        _reject()

    if parent:
        last_id, last_score = parent[-1][0], parent[-1][1]
        for current in tail:
            row_id, score = current[0], current[1]
            if score > last_score or (
                score == last_score and row_id <= last_id
            ):
                _reject()

    if any(current[0] in parent_ids for current in tail):
        _reject()
