"""Compute the expansion delta between two execution-outcome snapshots."""

_SUCCESSFUL = frozenset(("MATCH", "CONFLICT", "UNKNOWN"))
_UNSUCCESSFUL = frozenset(("ERROR", "PENDING", "STALE"))
_OUTCOMES = _SUCCESSFUL | _UNSUCCESSFUL


def _validate_ids(record_id):
    if type(record_id) is not str:
        raise ValueError("record id must be a plain str")
    stripped = record_id.strip()
    if not stripped or stripped != record_id:
        raise ValueError("record id must be nonblank and trimmed")
    if any("\ud800" <= char <= "\udfff" for char in record_id):
        raise ValueError("record id must not contain surrogates")


def _validate_outcome(outcome):
    if outcome is not None and (type(outcome) is not str or outcome not in _OUTCOMES):
        raise ValueError("outcome must be None or an exact outcome str")


def _validate(mapping, label):
    if type(mapping) is not dict:
        raise ValueError(label + " must be a plain dict")
    for record_id, outcome in mapping.items():
        _validate_ids(record_id)
        _validate_outcome(outcome)


def expansion_delta(previous, current):
    """Return added/resolved/outstanding/remaining counts between snapshots.

    ``previous`` is ``None`` for the first step; otherwise both arguments are
    plain dicts mapping record id to ``None`` (unselected) or one of the
    outcome strings. Raises ``ValueError`` for malformed input or invalid
    transitions. Does not mutate inputs and never includes ids in the result.
    """
    if previous is not None:
        _validate(previous, "previous")
    _validate(current, "current")

    if previous is not None:
        if previous.keys() != current.keys():
            raise ValueError("previous and current record id sets differ")
        for record_id, before in previous.items():
            if before is None:
                continue
            after = current[record_id]
            if after is None:
                raise ValueError("a selected record became unselected")
            if before in _SUCCESSFUL and after != before:
                raise ValueError("a successful outcome changed")

    added = 0
    resolved = 0
    outstanding = 0
    remaining = 0
    for record_id, after in current.items():
        if after is None:
            remaining += 1
            continue
        before = None if previous is None else previous[record_id]
        if before is None:
            added += 1
        if before in _UNSUCCESSFUL and after in _SUCCESSFUL:
            resolved += 1
        if after not in _SUCCESSFUL:
            outstanding += 1
    return {"added": added, "resolved": resolved, "outstanding": outstanding, "remaining": remaining}
