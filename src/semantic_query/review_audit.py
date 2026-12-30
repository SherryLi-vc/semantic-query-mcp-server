"""Audit persisted secondary reviews without loading a model."""

import json

from .nli import verify_pairs

_NLI_LABELS = {
    "MATCH": "entailment",
    "CONFLICT": "contradiction",
    "UNKNOWN": "neutral",
}
_NOT_EVALUATED = {"status": "NOT_EVALUATED"}
_REVIEW_FAILED = {"status": "REVIEW_REQUIRED", "execution_status": "ERROR"}


def _invalid():
    raise ValueError("Invalid review audit")


def _exact(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return (left.keys() == right.keys() and
                all(_exact(left[key], right[key]) for key in left))
    if isinstance(left, list):
        return (len(left) == len(right) and
                all(_exact(a, b) for a, b in zip(left, right)))
    return left == right


def validate_review(result, plan, review, reviewer):
    """Validate a persisted review, returning None when it is authentic."""
    try:
        if not isinstance(result, dict) or not isinstance(plan, dict):
            _invalid()
        if not isinstance(review, dict):
            _invalid()

        primary_model = result.get("judgment_model")
        if not isinstance(reviewer, str) or not reviewer.strip():
            _invalid()
        if not isinstance(primary_model, str) or not primary_model.strip():
            _invalid()
        if primary_model.strip().casefold() == reviewer.strip().casefold():
            _invalid()

        execution_status = result.get("execution_status")
        if execution_status == "ERROR":
            if not _exact(review, _NOT_EVALUATED):
                _invalid()
            return None
        if execution_status != "SUCCESS":
            _invalid()
        if _exact(review, _REVIEW_FAILED):
            return None

        secondary = review.get("secondary")
        if not isinstance(secondary, dict):
            _invalid()
        reversed_labels = {}
        for constraint_id, judgment in secondary.items():
            if not isinstance(constraint_id, str) or not constraint_id.strip():
                _invalid()
            if not isinstance(judgment, str) or judgment not in _NLI_LABELS:
                _invalid()
            reversed_labels[constraint_id] = _NLI_LABELS[judgment]

        definitions = {
            item["id"]: item["definition"]
            for group in (
                "required_constraints",
                "optional_constraints",
                "exclusion_constraints",
            )
            for item in plan[group]
        }
        recomputed = verify_pairs(
            result["constraint_judgments"],
            definitions,
            json.dumps(reversed_labels),
            primary_model=primary_model,
            secondary_model=reviewer,
        )
        if not _exact(recomputed, review):
            _invalid()
        return None
    except Exception:
        raise ValueError("Invalid review audit") from None
