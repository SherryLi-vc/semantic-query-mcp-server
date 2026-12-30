"""Support agreement checks between two model judgements.

No truth claims are made here: the functions only compare labels.
"""

_VALID = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})
_NLI_TO_TARGET = {"entailment": "MATCH", "contradiction": "CONFLICT", "neutral": "UNKNOWN"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _check_id(cid, source):
    _require(isinstance(cid, str) and cid.strip(), f"{source} constraint id {cid!r} must be a nonblank string")


def _check_label(value, source):
    _require(isinstance(value, str), f"{source} label must be a string")
    _require(value in _VALID, f"{source} label {value!r} is not MATCH, CONFLICT or UNKNOWN")


def check_support(primary, secondary, *, primary_model, secondary_model):
    """Compare two per-constraint judgement dicts.

    Returns ``{"status": ..., "disagreements": [...]}`` where status is
    ``NOT_EVALUATED`` when secondary is None, otherwise ``REVIEW_REQUIRED``
    (with sorted differing IDs) or ``AGREEMENT``.
    """
    _require(isinstance(primary_model, str) and primary_model.strip(), "primary_model must be a nonblank string")
    _require(isinstance(primary, dict) and primary, "primary must be a nonempty dict")
    for cid in primary:
        _check_id(cid, "primary")
    for cid, value in primary.items():
        _check_label(value, f"primary[{cid!r}]")

    if secondary is None and secondary_model is None:
        return {"status": "NOT_EVALUATED", "disagreements": []}

    _require(isinstance(secondary, dict), "secondary must be a dict when provided")
    _require(isinstance(secondary_model, str) and secondary_model.strip(), "secondary_model must be a nonblank string")
    _require(primary_model.strip().casefold() != secondary_model.strip().casefold(), "primary_model and secondary_model must differ")
    _require(set(primary) == set(secondary), "primary and secondary must have identical key sets")

    for cid in secondary:
        _check_id(cid, "secondary")
    for cid, value in secondary.items():
        _check_label(value, f"secondary[{cid!r}]")

    disagreements = sorted(cid for cid in primary if primary[cid] != secondary[cid])
    status = "REVIEW_REQUIRED" if disagreements else "AGREEMENT"
    return {"status": status, "disagreements": disagreements}


def nli_status(label, mapping):
    """Map a model-specific NLI label to MATCH, CONFLICT or UNKNOWN.

    ``mapping`` must be an explicit bijection from exactly three distinct,
    nonblank model-specific labels to the lowercase values ``entailment``,
    ``contradiction`` and ``neutral`` (each exactly once). Those values map
    deterministically to MATCH, CONFLICT and UNKNOWN respectively; no default
    label ordering is assumed.
    """
    _require(isinstance(mapping, dict), "mapping must be a dict")
    _require(len(mapping) == 3, "mapping must contain exactly three labels")
    seen = []
    for key, value in mapping.items():
        _require(isinstance(key, str) and key.strip(), "mapping labels must be nonblank strings")
        _require(isinstance(value, str) and value in _NLI_TO_TARGET, f"mapping value {value!r} must be lowercase entailment, contradiction or neutral")
        _require(value not in seen, "mapping values must be entailment, contradiction and neutral exactly once")
        seen.append(value)

    _require(isinstance(label, str) and label.strip(), "label must be a nonblank string")
    _require(label in mapping, f"label {label!r} is not in the mapping")
    return _NLI_TO_TARGET[mapping[label]]
