"""Summarize hybrid candidate pages accumulated so far."""

from .partition import partition

_SUCCESS_OUTCOMES = {"MATCH", "CONFLICT", "UNKNOWN"}
_REQUIRED_KEYS = {"record_id", "execution_status", "overall_status"}


def _ordered_unique(ids):
    """Return IDs in first-occurrence order without duplicates."""
    seen = set()
    ordered = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _result_outcome(result):
    """Map a result record to a partition outcome, rejecting invalid semantics."""
    if not isinstance(result, dict):
        raise ValueError("results must be dicts")
    if not _REQUIRED_KEYS <= set(result):
        raise ValueError("results must contain record_id, execution_status and overall_status")
    record_id = result["record_id"]
    if not isinstance(record_id, str) or not record_id.strip():
        raise ValueError("result IDs must be nonblank strings")
    execution_status = result["execution_status"]
    overall_status = result["overall_status"]
    if execution_status == "SUCCESS":
        if not isinstance(overall_status, str) or overall_status not in _SUCCESS_OUTCOMES:
            raise ValueError("SUCCESS results must have MATCH, CONFLICT or UNKNOWN overall_status")
        return record_id, overall_status
    if execution_status == "ERROR":
        if overall_status is not None:
            raise ValueError("ERROR results must have null overall_status")
        return record_id, "ERROR"
    raise ValueError("execution_status must be SUCCESS or ERROR")


def summarize_candidates(scope, candidates, results):
    """Summarize one hybrid page of candidate evaluations deterministically."""
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    if any(not isinstance(item, str) or not item.strip() for item in candidates):
        raise ValueError("candidates IDs must be nonblank strings")
    if not isinstance(results, list):
        raise ValueError("results must be a list")

    ordered = _ordered_unique(candidates)
    candidate_set = set(ordered)

    record_ids = []
    outcomes = {}
    for result in results:
        record_id, outcome = _result_outcome(result)
        if record_id not in candidate_set:
            raise ValueError("result IDs must be candidates")
        if record_id in outcomes:
            raise ValueError("result IDs must be unique")
        outcomes[record_id] = outcome
        record_ids.append(record_id)

    if record_ids != ordered[: len(record_ids)]:
        raise ValueError("results must be a contiguous prefix of candidates in order")

    summary = partition(scope, candidates, outcomes, mode="hybrid")
    all_attempted = len(record_ids) == len(ordered)
    summary["candidates_complete"] = all_attempted and all(
        outcome in _SUCCESS_OUTCOMES for outcome in outcomes.values()
    )
    summary["next_offset"] = None if all_attempted else len(record_ids)
    summary["outside_candidate_ids"] = sorted(set(summary["expected_ids"]) - candidate_set)
    return summary
