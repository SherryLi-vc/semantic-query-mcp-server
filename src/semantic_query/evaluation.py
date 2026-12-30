"""Evaluate a predicted ID selection against gold labels and candidates."""

_LABELS = ("gold", "candidates", "predicted")


def _validate(name, ids):
    if not isinstance(ids, set):
        raise ValueError(f"{name} must be a set, got {type(ids).__name__}")
    for item in ids:
        if not isinstance(item, str) or not item:
            raise ValueError(f"{name} must contain only nonempty strings, got {item!r}")


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def evaluate_results(gold, candidates, predicted) -> dict:
    """Compute retrieval/judgment metrics.

    Args:
        gold: Set of nonempty string IDs labelled positive by humans.
        candidates: Set of nonempty string IDs retrieved for judgment.
        predicted: Set of nonempty string IDs judged positive (subset of candidates).

    Returns:
        Dict with sorted ID lists ``tp``, ``fp``, ``fn``, ``retrieval_misses``
        (gold outside candidates) and ``judgment_misses`` (gold inside
        candidates but not predicted), plus ``precision``, ``recall``, ``f1``
        (computed as 2TP / (2TP + FP + FN)) and ``candidate_recall``. Ratios
        with a zero denominator are ``None``.

    Raises:
        ValueError: If any argument is not a set of nonempty strings, or
            ``predicted`` is not a subset of ``candidates``.
    """
    for name, ids in zip(_LABELS, (gold, candidates, predicted)):
        _validate(name, ids)
    if not predicted <= candidates:
        raise ValueError("predicted must be a subset of candidates")

    tp = gold & predicted
    fp = predicted - gold
    fn = gold - predicted
    retrieval_misses = gold - candidates
    judgment_misses = (gold & candidates) - predicted

    tp_n, fp_n, fn_n = len(tp), len(fp), len(fn)
    return {
        "tp": sorted(tp),
        "fp": sorted(fp),
        "fn": sorted(fn),
        "retrieval_misses": sorted(retrieval_misses),
        "judgment_misses": sorted(judgment_misses),
        "precision": _ratio(tp_n, tp_n + fp_n),
        "recall": _ratio(tp_n, tp_n + fn_n),
        "f1": _ratio(2 * tp_n, 2 * tp_n + fp_n + fn_n),
        "candidate_recall": _ratio(len(gold & candidates), len(gold)),
    }
