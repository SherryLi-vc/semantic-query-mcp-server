"""Summarize reviewer verdicts over a fixed scope of expected ids.

Pure aggregation of supplied review records; no truth claims are made.
"""
from __future__ import annotations

from dataclasses import dataclass

AGREEMENT = "AGREEMENT"
REVIEW_REQUIRED = "REVIEW_REQUIRED"
NOT_EVALUATED = "NOT_EVALUATED"
PARTIAL = "PARTIAL"

ERROR = "ERROR"
SUCCESS = "SUCCESS"

_VALID_STATUSES = frozenset({AGREEMENT, REVIEW_REQUIRED, NOT_EVALUATED, PARTIAL})


@dataclass(frozen=True)
class ReviewSummary:
    agreed_ids: list[str]
    review_required_ids: list[str]
    partially_checked_ids: list[str]
    unchecked_ids: list[str]
    review_error_ids: list[str]
    all_agree: bool
    review_coverage: float | None


def _validate_expected_ids(expected_ids: object) -> list[str]:
    if not isinstance(expected_ids, list):
        raise ValueError("expected_ids must be a list")
    seen: set[str] = set()
    for item in expected_ids:
        if not isinstance(item, str):
            raise ValueError(f"expected id is not a string: {item!r}")
        if not item.strip():
            raise ValueError("expected id is blank")
        if item in seen:
            raise ValueError(f"duplicate expected id: {item!r}")
        seen.add(item)
    return expected_ids


def summarize_reviews(expected_ids: object, reviews: object) -> ReviewSummary:
    """Aggregate review records for ``expected_ids``.

    ``reviews`` maps an expected id to a dict with a ``status`` of
    AGREEMENT, REVIEW_REQUIRED, NOT_EVALUATED or PARTIAL. An optional
    ``execution_status`` may be absent, or ``SUCCESS`` with any status, or
    ``ERROR`` only when the status is REVIEW_REQUIRED; any other value
    (including None or blank) is rejected. An AGREEMENT record carrying
    nonempty ``disagreements`` or ``unchecked`` is contradictory and
    rejected. All other review fields are ignored.

    Raises ValueError for malformed input.
    """
    ids = _validate_expected_ids(expected_ids)
    if not isinstance(reviews, dict):
        raise ValueError("reviews must be a dict")

    scope = set(ids)
    agreed: list[str] = []
    required: list[str] = []
    partial: list[str] = []
    unchecked: list[str] = []
    errors: list[str] = []

    for rid, record in reviews.items():
        if not isinstance(rid, str) or rid not in scope:
            raise ValueError(f"foreign review id: {rid!r}")
        if not isinstance(record, dict):
            raise ValueError(f"review for {rid!r} is not a dict")

        status = record.get("status")
        if not isinstance(status, str) or status not in _VALID_STATUSES:
            raise ValueError(f"unknown status for {rid!r}: {status!r}")

        execution_status = record.get("execution_status")
        if "execution_status" in record:
            if not isinstance(execution_status, str):
                raise ValueError(
                    f"malformed execution_status for {rid!r}: {execution_status!r}"
                )
            if execution_status == ERROR:
                if status != REVIEW_REQUIRED:
                    raise ValueError(
                        f"execution_status ERROR requires REVIEW_REQUIRED: {rid!r}"
                    )
            elif execution_status != SUCCESS:
                raise ValueError(
                    f"unknown execution_status for {rid!r}: {execution_status!r}"
                )

        if status == AGREEMENT and (
            record.get("disagreements") or record.get("unchecked")
        ):
            raise ValueError(f"contradictory AGREEMENT review for {rid!r}")

        if status == AGREEMENT:
            agreed.append(rid)
        elif status == REVIEW_REQUIRED:
            required.append(rid)
            if execution_status == ERROR:
                errors.append(rid)
        elif status == PARTIAL:
            partial.append(rid)
        else:
            unchecked.append(rid)

    unchecked.extend(scope - set(reviews))

    non_error_required = len(required) - len(errors)
    return ReviewSummary(
        agreed_ids=sorted(agreed),
        review_required_ids=sorted(required),
        partially_checked_ids=sorted(partial),
        unchecked_ids=sorted(unchecked),
        review_error_ids=sorted(errors),
        all_agree=bool(ids) and len(agreed) == len(ids),
        review_coverage=None if not ids else (len(agreed) + non_error_required) / len(ids),
    )
