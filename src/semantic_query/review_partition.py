"""Partition attempted records using primary outcomes and reviewer verdicts.

Pure classification of supplied records; no truth claims are made.
"""
from __future__ import annotations

from .review_summary import (
    AGREEMENT,
    ERROR,
    NOT_EVALUATED,
    REVIEW_REQUIRED,
    summarize_reviews,
)

MATCH = "MATCH"
CONFLICT = "CONFLICT"
UNKNOWN = "UNKNOWN"

_PRIMARY_OUTCOMES = frozenset({MATCH, CONFLICT, UNKNOWN, ERROR})

_RESULT_KEYS = (
    "agreed_match_ids",
    "agreed_conflict_ids",
    "unknown_ids",
    "pending_review_ids",
    "failed_ids",
)


def _validate_outcomes(outcomes: object) -> None:
    if not isinstance(outcomes, dict):
        raise ValueError("outcomes must be a dict")
    for rid, value in outcomes.items():
        if not isinstance(rid, str) or not rid.strip():
            raise ValueError(f"invalid outcome id: {rid!r}")
        if not isinstance(value, str) or value not in _PRIMARY_OUTCOMES:
            raise ValueError(f"unknown outcome for {rid!r}: {value!r}")


def reviewed_outcomes(outcomes: dict, reviews: dict) -> dict:
    """Partition record ids into disjoint, exhaustive groups.

    ``outcomes`` maps each id to MATCH, CONFLICT, UNKNOWN or ERROR.
    ``reviews`` maps the exact same ids to review records as consumed by
    :func:`~semantic_query.review_summary.summarize_reviews`; extra review
    fields are ignored. A primary ERROR must carry a NOT_EVALUATED review and
    always lands in ``failed_ids``. A REVIEW_REQUIRED review (including the
    reviewer-ERROR form with ``execution_status`` ERROR) is pending whenever
    the primary outcome is a success. Otherwise a primary UNKNOWN is unknown,
    and a primary MATCH/CONFLICT is agreed only on AGREEMENT, else pending.
    Returns a dict with exactly ``agreed_match_ids``, ``agreed_conflict_ids``,
    ``unknown_ids``, ``pending_review_ids`` and ``failed_ids``, each a sorted
    list. The inputs are never modified. Raises ValueError on malformed input.
    """
    _validate_outcomes(outcomes)
    if not isinstance(reviews, dict):
        raise ValueError("reviews must be a dict")
    if set(outcomes) != set(reviews):
        raise ValueError("outcomes and reviews must have identical id keys")

    ids = sorted(outcomes)
    # Reuse the shared validator/aggregator for review record shape.
    summarize_reviews(ids, reviews)

    agreed_match: list[str] = []
    agreed_conflict: list[str] = []
    unknown: list[str] = []
    pending: list[str] = []
    failed: list[str] = []

    for rid in ids:
        primary = outcomes[rid]
        status = reviews[rid]["status"]

        if primary == ERROR:
            if status != NOT_EVALUATED:
                raise ValueError(
                    f"primary ERROR requires NOT_EVALUATED review: {rid!r}"
                )
            failed.append(rid)
        elif status == REVIEW_REQUIRED:
            # Reviewer could not decide (or errored): outranks primary UNKNOWN.
            pending.append(rid)
        elif primary == UNKNOWN:
            unknown.append(rid)
        elif status == AGREEMENT:
            if primary == MATCH:
                agreed_match.append(rid)
            else:
                agreed_conflict.append(rid)
        else:
            pending.append(rid)

    return {
        "agreed_match_ids": agreed_match,
        "agreed_conflict_ids": agreed_conflict,
        "unknown_ids": unknown,
        "pending_review_ids": pending,
        "failed_ids": failed,
    }
