"""Validate an untrusted continuation state before further inference.

The state is a JSON object produced elsewhere and must never be trusted:
every field is type-checked and cross-checked against the frozen expected
ID list before any candidate ranking or review is consumed. All failures
raise ``ValueError``; a valid state returns ``None``.
"""
from __future__ import annotations

from .partition import partition
from .review_summary import summarize_reviews

_STATE_FIELDS = frozenset({"cursor", "ranking", "outcomes", "reviews", "tail"})
_TERMINAL_OUTCOMES = frozenset({"MATCH", "CONFLICT", "UNKNOWN", "ERROR"})
_REVIEW_FIELDS = frozenset({"status", "execution_status"})
_HEX_DIGITS = frozenset("0123456789abcdef")
_SHA256_LENGTH = 64


def _validate_expected(expected: object) -> list[str]:
    if not isinstance(expected, list):
        raise ValueError("expected must be a list")
    seen: set[str] = set()
    for item in expected:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"expected IDs must be nonblank strings: {item!r}")
        if item in seen:
            raise ValueError(f"duplicate expected id: {item!r}")
        seen.add(item)
    return expected


def _validate_cursor(cursor: object, expected: list[str]) -> int:
    if not isinstance(cursor, int) or isinstance(cursor, bool):
        raise ValueError(f"cursor must be an int: {cursor!r}")
    if not 0 < cursor < len(expected):
        raise ValueError(f"cursor out of range: {cursor!r}")
    return cursor


def _validate_ranking(ranking: object, expected: list[str], *, hybrid: bool) -> None:
    if not hybrid:
        if ranking is not None:
            raise ValueError("ranking must be None unless hybrid")
        return
    if not isinstance(ranking, list) or ranking != expected:
        raise ValueError("ranking must equal the expected list exactly")


def _validate_outcomes(
    outcomes: object, expected: list[str], prefix: list[str], *, hybrid: bool
) -> None:
    partition(expected, prefix, outcomes, mode="hybrid" if hybrid else "exhaustive")
    if any(value not in _TERMINAL_OUTCOMES for value in outcomes.values()):
        raise ValueError("outcomes must be MATCH, CONFLICT, UNKNOWN or ERROR")
    if set(outcomes) != set(prefix):
        raise ValueError("outcomes must cover exactly the ids before cursor")


def _validate_reviews(reviews: object, prefix: list[str], *, review: bool) -> None:
    if not isinstance(reviews, dict):
        raise ValueError("reviews must be a dict")
    if not review:
        if reviews:
            raise ValueError("reviews must be empty unless review")
        return
    if set(reviews) != set(prefix):
        raise ValueError("reviews must cover exactly the ids before cursor")
    for rid, record in reviews.items():
        if not isinstance(record, dict):
            raise ValueError(f"review for {rid!r} is not a dict")
        if "status" not in record or not set(record) <= _REVIEW_FIELDS:
            raise ValueError(f"review for {rid!r} may only hold status/execution_status")
    summarize_reviews(prefix, reviews)


def _validate_tail(tail: object) -> None:
    if not isinstance(tail, str) or len(tail) != _SHA256_LENGTH:
        raise ValueError("tail must be a 64 character SHA256 hex digest")
    if any(char not in _HEX_DIGITS for char in tail):
        raise ValueError("tail must be lowercase hex")


def validate_cursor(state, expected, *, hybrid, review) -> None:
    """Validate ``state`` against the frozen ``expected`` ID list.

    ``state`` must be a dict with exactly the keys ``cursor``, ``ranking``,
    ``outcomes``, ``reviews`` and ``tail``. ``cursor`` is a strict int with
    ``0 < cursor < len(expected)``. ``ranking`` is ``None`` unless
    ``hybrid``, in which case it must equal ``expected`` exactly. ``outcomes``
    maps exactly the first ``cursor`` expected IDs to MATCH, CONFLICT,
    UNKNOWN or ERROR. ``reviews`` is empty unless ``review``, in which case
    it maps the same prefix IDs to a dict holding ``status`` and an optional
    ``execution_status``, validated by ``summarize_reviews``. ``tail`` is a
    lowercase hex SHA256 digest. Raises ``ValueError`` when invalid.
    """
    if not isinstance(hybrid, bool) or not isinstance(review, bool):
        raise ValueError("hybrid and review must be bools")
    ids = _validate_expected(expected)
    if not isinstance(state, dict) or set(state) != _STATE_FIELDS:
        raise ValueError("state must be a dict with exactly cursor, ranking, outcomes, reviews, tail")

    cursor = _validate_cursor(state["cursor"], ids)
    prefix = ids[:cursor]
    _validate_ranking(state["ranking"], ids, hybrid=hybrid)
    _validate_outcomes(state["outcomes"], ids, prefix, hybrid=hybrid)
    _validate_reviews(state["reviews"], prefix, review=review)
    _validate_tail(state["tail"])
