"""Pure scoring of field label outcomes against gold labels."""

GOLD_STATUSES = ("MATCH", "CONFLICT", "UNKNOWN")
OUTCOME_STATUSES = ("MATCH", "CONFLICT", "UNKNOWN", "ERROR", "STALE", "PENDING")

_COMPLETED_OUTCOMES = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})
_UNFINISHED_OUTCOMES = frozenset({"ERROR", "STALE", "PENDING"})
_POSITIVE = "MATCH"

_INVALID = "invalid score_labels input"


def _validate_id(value):
    if type(value) is not str:
        raise ValueError(_INVALID)
    if not value or value != value.strip():
        raise ValueError(_INVALID)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError(_INVALID)


def score_labels(gold, outcomes, candidates):
    """Score predicted field label outcomes against gold labels.

    ``gold`` maps ids to MATCH, CONFLICT or UNKNOWN. ``outcomes`` has exactly
    the same keys and maps them to MATCH, CONFLICT, UNKNOWN, ERROR, STALE or
    PENDING. ``candidates`` is a list of unique ids that are a subset of the
    gold scope. Completed outcomes (MATCH, CONFLICT, UNKNOWN) are permitted
    only for ids in ``candidates``.

    MATCH is the positive class. All metrics are computed over the full gold
    scope, so unjudged positives never leave the denominator. Division by zero
    yields ``None``. Inputs are never mutated. Invalid input raises
    ``ValueError``.
    """
    if type(gold) is not dict:
        raise ValueError(_INVALID)
    if type(outcomes) is not dict:
        raise ValueError(_INVALID)
    if type(candidates) is not list:
        raise ValueError(_INVALID)

    for field_id, gold_status in gold.items():
        _validate_id(field_id)
        if type(gold_status) is not str or gold_status not in _COMPLETED_OUTCOMES:
            raise ValueError(_INVALID)

    if len(outcomes) != len(gold):
        raise ValueError(_INVALID)
    for field_id, outcome in outcomes.items():
        _validate_id(field_id)
        if field_id not in gold:
            raise ValueError(_INVALID)
        if type(outcome) is not str or outcome not in OUTCOME_STATUSES:
            raise ValueError(_INVALID)

    candidate_ids = set()
    for field_id in candidates:
        _validate_id(field_id)
        if field_id not in gold:
            raise ValueError(_INVALID)
        if field_id in candidate_ids:
            raise ValueError(_INVALID)
        candidate_ids.add(field_id)

    for field_id, outcome in outcomes.items():
        if outcome in _COMPLETED_OUTCOMES and field_id not in candidate_ids:
            raise ValueError(_INVALID)

    total = len(gold)
    true_positive = 0
    predicted_positive = 0
    gold_positive = 0
    retrieved_positive = 0
    unknown_count = 0
    unfinished_count = 0
    misses = []
    retrieval_misses = []
    false_positives = []
    disagreements = []
    confusion = {status: {outcome: 0 for outcome in OUTCOME_STATUSES} for status in GOLD_STATUSES}

    for field_id, gold_status in gold.items():
        outcome = outcomes[field_id]
        confusion[gold_status][outcome] += 1

        if gold_status == _POSITIVE:
            gold_positive += 1
            if field_id in candidate_ids:
                retrieved_positive += 1
            else:
                retrieval_misses.append(field_id)
            if outcome == _POSITIVE:
                true_positive += 1
            else:
                misses.append(field_id)

        if outcome == _POSITIVE:
            predicted_positive += 1
            if gold_status != _POSITIVE:
                false_positives.append(field_id)
        elif outcome == "UNKNOWN":
            unknown_count += 1

        if outcome in _UNFINISHED_OUTCOMES:
            unfinished_count += 1
        if outcome != gold_status:
            disagreements.append(field_id)

    precision = true_positive / predicted_positive if predicted_positive else None
    recall = true_positive / gold_positive if gold_positive else None
    candidate_recall = retrieved_positive / gold_positive if gold_positive else None
    f1_denominator = predicted_positive + gold_positive
    f1 = 2 * true_positive / f1_denominator if f1_denominator else None
    unknown_fraction = unknown_count / total if total else None
    unfinished_fraction = unfinished_count / total if total else None

    return {
        "precision": precision,
        "recall": recall,
        "candidate_recall": candidate_recall,
        "f1": f1,
        "unknown_fraction": unknown_fraction,
        "unfinished_fraction": unfinished_fraction,
        "misses": sorted(misses),
        "retrieval_misses": sorted(retrieval_misses),
        "false_positives": sorted(false_positives),
        "disagreements": sorted(disagreements),
        "confusion": confusion,
    }
