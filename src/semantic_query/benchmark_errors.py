"""Stratify failures of a reviewed retrieval run into error groups."""

_GOLD_STATUSES = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})
_OUTCOME_STATUSES = frozenset({"MATCH", "CONFLICT", "UNKNOWN", "ERROR", "PENDING", "STALE"})

_BUCKET_KEYS = (
    "not_retrieved",
    "unknown",
    "conflict",
    "error",
    "pending",
    "stale",
    "false_match_conflict",
    "false_match_unknown",
)


def _validate_identifier(value):
    """Raise ValueError unless value is a trimmed, nonblank, non-surrogate str."""
    if type(value) is not str:
        raise ValueError("invalid identifier")
    if not value or value.strip() != value:
        raise ValueError("invalid identifier")
    if any("\ud800" <= character <= "\udfff" for character in value):
        raise ValueError("invalid identifier")


def error_groups(gold, outcomes, candidates):
    """Group gold MATCH misses by cause and flag false MATCH outcomes.

    gold maps identifier -> MATCH/CONFLICT/UNKNOWN; outcomes maps the same
    identifiers -> MATCH/CONFLICT/UNKNOWN/ERROR/PENDING/STALE; candidates is
    a list of unique identifiers drawn from gold. Every identifier outside
    candidates must have outcome PENDING. Returns a dict with the eight
    bucket keys, each holding a sorted list of identifiers.
    """
    if type(gold) is not dict or type(outcomes) is not dict:
        raise ValueError("invalid input")
    if not gold or not outcomes:
        raise ValueError("invalid input")
    if type(candidates) is not list:
        raise ValueError("invalid input")

    # Validate every key on its own before comparing key sets: a str subclass
    # or surrogate key can compare equal to a valid plain key.
    for identifier, status in gold.items():
        _validate_identifier(identifier)
        if type(status) is not str or status not in _GOLD_STATUSES:
            raise ValueError("invalid gold status")

    for identifier, outcome in outcomes.items():
        _validate_identifier(identifier)
        if type(outcome) is not str or outcome not in _OUTCOME_STATUSES:
            raise ValueError("invalid outcome status")

    if gold.keys() != outcomes.keys():
        raise ValueError("invalid input")

    candidate_set = set()
    for identifier in candidates:
        _validate_identifier(identifier)
        if identifier in candidate_set:
            raise ValueError("duplicate candidate")
        if identifier not in gold:
            raise ValueError("foreign candidate")
        candidate_set.add(identifier)

    for identifier, outcome in outcomes.items():
        if identifier not in candidate_set and outcome != "PENDING":
            raise ValueError("noncandidate outcome must be pending")

    groups = {key: [] for key in _BUCKET_KEYS}

    for identifier, status in gold.items():
        outcome = outcomes[identifier]
        if status == "MATCH":
            if identifier not in candidate_set:
                groups["not_retrieved"].append(identifier)
            elif outcome != "MATCH":
                groups[outcome.lower()].append(identifier)
        elif outcome == "MATCH":
            if status == "CONFLICT":
                groups["false_match_conflict"].append(identifier)
            else:
                groups["false_match_unknown"].append(identifier)

    for bucket in groups.values():
        bucket.sort()

    return groups
