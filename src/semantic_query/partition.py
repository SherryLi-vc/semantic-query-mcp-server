"""Partition expected records by candidate evaluation outcome."""

from collections import Counter

from .coverage import summarize


_OUTCOMES = {"MATCH", "CONFLICT", "UNKNOWN", "ERROR", "CANCELLED", "NOT_EVALUATED"}
_SUCCESS_OUTCOMES = {"MATCH", "CONFLICT", "UNKNOWN"}


def _validate_ids(value, name, *, unique):
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"{name} IDs must be nonblank strings")
    if unique and len(set(value)) != len(value):
        raise ValueError(f"{name} IDs must be unique")
    return set(value)


def partition(expected, candidates, outcomes, *, mode="exhaustive"):
    """Return deterministic ID partitions and evaluation coverage."""
    expected_set = _validate_ids(expected, "expected", unique=True)
    candidate_set = _validate_ids(candidates, "candidates", unique=False)
    if not candidate_set <= expected_set:
        raise ValueError("candidates must be a subset of expected")
    if not isinstance(mode, str) or mode not in {"exhaustive", "hybrid"}:
        raise ValueError("mode must be 'exhaustive' or 'hybrid'")
    if not isinstance(outcomes, dict):
        raise ValueError("outcomes must be a dict")
    if any(not isinstance(key, str) or not key.strip() for key in outcomes):
        raise ValueError("outcome IDs must be nonblank strings")
    if any(key not in candidate_set for key in outcomes):
        raise ValueError("outcome IDs must be candidates")
    if any(
        not isinstance(value, str) or value not in _OUTCOMES
        for value in outcomes.values()
    ):
        raise ValueError("invalid outcome")

    candidate_ids = sorted(candidate_set)
    attempted = {
        key: value for key, value in outcomes.items() if value in _SUCCESS_OUTCOMES | {"ERROR"}
    }
    summary = summarize(expected, candidate_ids, attempted)
    evaluated = {key for key, value in outcomes.items() if value in _SUCCESS_OUTCOMES}
    failed = {key for key, value in outcomes.items() if value == "ERROR"}
    skipped = expected_set - evaluated - failed
    counts = Counter(candidates)

    return {
        "expected_ids": sorted(expected_set),
        "candidate_ids": candidate_ids,
        "evaluated_ids": sorted(evaluated),
        "matched_ids": sorted(key for key, value in outcomes.items() if value == "MATCH"),
        "conflicted_ids": sorted(key for key, value in outcomes.items() if value == "CONFLICT"),
        "unknown_ids": sorted(key for key, value in outcomes.items() if value == "UNKNOWN"),
        "failed_ids": sorted(failed),
        "skipped_ids": sorted(skipped),
        "duplicate_candidate_ids": sorted(key for key, count in counts.items() if count > 1),
        "candidate_coverage": len(candidate_ids) / len(expected) if expected else None,
        "search_coverage": summary["search_coverage"],
        "complete": mode == "exhaustive" and summary["complete"],
        "recall_risk": mode == "hybrid",
    }
