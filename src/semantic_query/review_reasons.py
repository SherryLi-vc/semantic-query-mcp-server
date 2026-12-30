"""Reconstruct ordered review reasons for completed rows."""

import re


_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
_STATUSES = {"MATCH", "CONFLICT", "UNKNOWN"}
_AMBIGUITIES = {"AMBIGUOUS_EVENT", "AMBIGUOUS_SUBJECT"}
_MISSING_EVENT = "MISSING_EVENT"


def expected_reasons(order, labels, missing, ambiguity, required):
    """Return the ordered review reasons without modifying any argument."""
    if type(order) is not list or not 1 <= len(order) <= 32:
        raise ValueError
    if any(type(predicate) is not str for predicate in order):
        raise ValueError
    if any(_IDENTIFIER.fullmatch(predicate) is None for predicate in order):
        raise ValueError
    if len(set(order)) != len(order):
        raise ValueError

    if type(labels) is not dict or len(labels) != len(order):
        raise ValueError
    if any(type(predicate) is not str for predicate in labels):
        raise ValueError
    if any(predicate not in labels for predicate in order):
        raise ValueError
    for predicate in order:
        status = labels[predicate]
        if type(status) is not str or status not in _STATUSES:
            raise ValueError

    if type(missing) is not set:
        raise ValueError
    if any(type(predicate) is not str for predicate in missing):
        raise ValueError
    if any(predicate not in order for predicate in missing):
        raise ValueError
    if any(labels[predicate] != "UNKNOWN" for predicate in missing):
        raise ValueError

    if ambiguity is not None and (
        type(ambiguity) is not str or ambiguity not in _AMBIGUITIES
    ):
        raise ValueError
    if type(required) is not bool:
        raise ValueError

    reasons = []
    for predicate in order:
        if labels[predicate] != "UNKNOWN":
            continue
        reasons.append(predicate)
        if predicate in missing and _MISSING_EVENT not in reasons:
            reasons.append(_MISSING_EVENT)
    if ambiguity is not None:
        reasons.append(ambiguity)
    if required:
        reasons.append("REVIEW_REQUIRED")
    return reasons
