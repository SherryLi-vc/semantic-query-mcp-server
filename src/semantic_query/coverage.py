"""Coverage summaries for record-judgement outcomes."""

_OUTCOMES = {"MATCH", "CONFLICT", "UNKNOWN", "ERROR"}


def _validate_ids(value, name):
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"{name} IDs must be nonblank strings")
    if len(set(value)) != len(value):
        raise ValueError(f"{name} IDs must be unique")
    return set(value)


def summarize(scope, candidates, outcomes):
    """Summarize candidate judgements without coercing invalid inputs."""
    scope_ids = _validate_ids(scope, "scope")
    candidate_ids = _validate_ids(candidates, "candidates")
    if not candidate_ids <= scope_ids:
        raise ValueError("candidates must be a subset of scope")
    if not isinstance(outcomes, dict):
        raise ValueError("outcomes must be a dict")
    if any(not isinstance(key, str) or not key.strip() for key in outcomes):
        raise ValueError("outcome IDs must be nonblank strings")
    if any(key not in candidate_ids for key in outcomes):
        raise ValueError("outcome IDs must be candidates")
    if any(
        not isinstance(value, str) or value not in _OUTCOMES
        for value in outcomes.values()
    ):
        raise ValueError("invalid outcome")

    counts = {"MATCH": 0, "CONFLICT": 0, "UNKNOWN": 0}
    attempted = failed = 0
    outside_candidates = len(scope) - len(candidates)
    for outcome in outcomes.values():
        attempted += 1
        if outcome == "ERROR":
            failed += 1
        else:
            counts[outcome] += 1

    total = len(scope)
    succeeded = attempted - failed
    unknown = counts["UNKNOWN"]
    return {
        "total": total,
        "candidates": len(candidates),
        "attempted": attempted,
        "succeeded": succeeded,
        "failed": failed,
        "outside_candidates": outside_candidates,
        "pending": len(candidates) - attempted,
        "match": counts["MATCH"],
        "conflict": counts["CONFLICT"],
        "unknown": unknown,
        "search_coverage": succeeded / total if total else None,
        "unknown_rate": unknown / succeeded if succeeded else None,
        "complete": succeeded == total,
    }
