"""Compare exhaustive predicate outcomes from two audited runs."""

_LABELS = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})


def _constraint_ids(run):
    if type(run) is not dict or not run:
        raise ValueError("each run must be a nonempty plain dict")
    expected = None
    for record_id, record in run.items():
        if type(record_id) is not str or not record_id.strip():
            raise ValueError("record IDs must be nonblank plain strings")
        if type(record) is not dict or not record:
            raise ValueError("records must be nonempty plain dicts")
        constraints = set()
        for constraint_id, value in record.items():
            if type(constraint_id) is not str or not constraint_id.strip():
                raise ValueError("constraint IDs must be nonblank plain strings")
            if type(value) is not str or value not in _LABELS:
                raise ValueError("predicate values must be MATCH, CONFLICT, or UNKNOWN")
            constraints.add(constraint_id)
        if expected is None:
            expected = constraints
        elif constraints != expected:
            raise ValueError("all records must have identical constraint IDs")
    return expected


def compare(left, right):
    """Return aggregate predicate drift counts without modifying either run."""
    left_constraints = _constraint_ids(left)
    right_constraints = _constraint_ids(right)
    if left.keys() != right.keys():
        raise ValueError("runs must have identical record IDs")
    if left_constraints != right_constraints:
        raise ValueError("runs must have identical constraint IDs")

    counts = {
        "records": len(left),
        "predicates": 0,
        "changed_records": 0,
        "opposite": 0,
        "became_unknown": 0,
        "resolved_unknown": 0,
        "unchanged": 0,
    }
    for record_id, left_record in left.items():
        right_record = right[record_id]
        record_changed = False
        for constraint_id, before in left_record.items():
            after = right_record[constraint_id]
            counts["predicates"] += 1
            if before == after:
                counts["unchanged"] += 1
                continue
            record_changed = True
            if before == "UNKNOWN":
                counts["resolved_unknown"] += 1
            elif after == "UNKNOWN":
                counts["became_unknown"] += 1
            else:
                counts["opposite"] += 1
        if record_changed:
            counts["changed_records"] += 1
    return counts
