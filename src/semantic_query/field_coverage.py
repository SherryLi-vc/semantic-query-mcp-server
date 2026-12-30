_OUTCOME_KEYS = frozenset({"id", "execution", "status"})
_STATUSES = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})


def _reject():
    raise ValueError("invalid audit scope")


def _valid_id(value):
    return (
        type(value) is str
        and bool(value)
        and value == value.strip()
        and not any("\ud800" <= character <= "\udfff" for character in value)
    )


def _validate_id_list(values):
    if type(values) is not list:
        _reject()
    if not all(_valid_id(value) for value in values):
        _reject()
    identifiers = set(values)
    if len(identifiers) != len(values):
        _reject()
    return identifiers


def audit_scope(expected, candidates, outcomes):
    """Validate an audit scope and summarize its execution outcomes."""
    expected_set = _validate_id_list(expected)
    candidate_set = _validate_id_list(candidates)
    if type(outcomes) is not list or not candidate_set <= expected_set:
        _reject()

    evaluated = []
    matched = []
    conflicted = []
    unknown = []
    failed = []
    stale = []
    pending = []
    seen = set()

    for outcome in outcomes:
        if type(outcome) is not dict or len(outcome) != 3:
            _reject()
        if not all(type(key) is str and key in _OUTCOME_KEYS for key in outcome):
            _reject()
        if set(outcome) != _OUTCOME_KEYS:
            _reject()

        identifier = outcome["id"]
        execution = outcome["execution"]
        status = outcome["status"]
        if not _valid_id(identifier) or identifier in seen or identifier not in expected_set:
            _reject()
        if type(execution) is not str:
            _reject()
        seen.add(identifier)

        if execution == "SUCCESS":
            if (
                identifier not in candidate_set
                or type(status) is not str
                or status not in _STATUSES
            ):
                _reject()
            evaluated.append(identifier)
            if status == "MATCH":
                matched.append(identifier)
            elif status == "CONFLICT":
                conflicted.append(identifier)
            else:
                unknown.append(identifier)
        elif execution == "ERROR":
            if status is not None:
                _reject()
            failed.append(identifier)
        elif execution == "STALE":
            if status is not None:
                _reject()
            stale.append(identifier)
        elif execution == "PENDING":
            if status is not None:
                _reject()
            pending.append(identifier)
        else:
            _reject()

    if len(seen) != len(expected_set):
        _reject()

    expected_ids = sorted(expected_set)
    candidate_ids = sorted(candidate_set)
    evaluated_ids = sorted(evaluated)
    size = len(expected_set)
    return {
        "expected_ids": expected_ids,
        "candidate_ids": candidate_ids,
        "evaluated_ids": evaluated_ids,
        "matched_ids": sorted(matched),
        "conflicted_ids": sorted(conflicted),
        "unknown_ids": sorted(unknown),
        "failed_ids": sorted(failed),
        "stale_ids": sorted(stale),
        "pending_ids": sorted(pending),
        "skipped_ids": sorted(expected_set - candidate_set),
        "candidate_coverage": len(candidate_set) / size if size else None,
        "evaluation_coverage": len(evaluated) / size if size else None,
        "full_scan": len(evaluated) == size,
    }
