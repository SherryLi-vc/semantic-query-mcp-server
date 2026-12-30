"""Pairwise comparison of two independent label predictions (no gold labels)."""

_LABELS = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})


def _validate(mapping, name):
    if type(mapping) is not dict:
        raise ValueError(f"{name} must be a plain dict")
    if not mapping:
        raise ValueError(f"{name} must not be empty")
    for key, value in mapping.items():
        if type(key) is not str or not key.strip():
            raise ValueError(f"{name} has a key that is not a nonblank string")
        if type(value) is not str or value not in _LABELS:
            raise ValueError(f"{name} has a value that is not a valid label")


def disagreement(left, right):
    """Count agreement types between two ID -> label predictions.

    Counts agreement only; it says nothing about accuracy, since no gold
    labels are involved.  Neither argument is modified and IDs are not
    included in the result.
    """
    _validate(left, "left")
    _validate(right, "right")
    if left.keys() != right.keys():
        raise ValueError("left and right must have identical keys")

    counts = {
        "same_match": 0,
        "same_conflict": 0,
        "same_unknown": 0,
        "opposite": 0,
        "left_unknown_only": 0,
        "right_unknown_only": 0,
    }
    for key, lval in left.items():
        rval = right[key]
        if lval == rval:
            counts["same_" + lval.lower()] += 1
        elif lval == "UNKNOWN":
            counts["left_unknown_only"] += 1
        elif rval == "UNKNOWN":
            counts["right_unknown_only"] += 1
        else:
            counts["opposite"] += 1
    return counts
