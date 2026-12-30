"""Validation for deterministic ranking results."""

import math


_ERROR = "invalid ranking"


def _reject():
    raise ValueError(_ERROR)


def check_ranking(rows, *, mode, limit, truncated) -> None:
    """Validate a ranking without modifying the supplied rows."""
    if type(rows) is not list:
        _reject()
    if type(mode) is not str or mode not in ("complete", "fast"):
        _reject()
    if limit is not None and (
        type(limit) is not int or not 1 <= limit <= 100000
    ):
        _reject()
    if truncated is not None and type(truncated) is not str:
        _reject()
    if mode == "complete" and truncated is not None:
        _reject()

    seen_ids = set()
    previous_id = None
    previous_score = None
    any_noncandidate = False
    routed_seen = False
    candidate_seen = False
    minimum_limit = 1
    maximum_limit = 100000

    for position, row in enumerate(rows):
        if type(row) is not tuple or len(row) != 4:
            _reject()
        row_id, score, routed, candidate = row

        if type(row_id) is not str:
            _reject()
        if not row_id or row_id != row_id.strip():
            _reject()
        try:
            row_id.encode("utf-8")
        except UnicodeEncodeError:
            _reject()
        if row_id in seen_ids:
            _reject()
        seen_ids.add(row_id)

        if type(score) is int:
            pass
        elif type(score) is float:
            if not math.isfinite(score):
                _reject()
        else:
            _reject()
        if score < 0:
            _reject()
        if type(routed) is not bool or type(candidate) is not bool:
            _reject()
        if (score > 0) != routed:
            _reject()

        if position and (
            score > previous_score
            or (score == previous_score and row_id <= previous_id)
        ):
            _reject()

        if mode == "complete":
            if not candidate:
                _reject()
        elif limit is not None:
            if candidate != (routed and position < limit):
                _reject()
        else:
            if candidate and not routed:
                _reject()
            if candidate:
                candidate_seen = True
                minimum_limit = max(minimum_limit, position + 1)
            elif routed:
                maximum_limit = min(maximum_limit, position)
            if minimum_limit > maximum_limit:
                _reject()

        routed_seen = routed_seen or routed
        any_noncandidate = any_noncandidate or not candidate
        previous_id = row_id
        previous_score = score

    if mode == "fast":
        if limit is None:
            if routed_seen and not candidate_seen:
                _reject()
            if minimum_limit > maximum_limit:
                _reject()
        expected_truncation = "CANDIDATE_LIMIT" if any_noncandidate else None
        if truncated != expected_truncation:
            _reject()
