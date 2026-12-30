"""Union of Qdrant ranked recall and lexical hits within an authorized scope."""

CAP = 1000


def _validate_ids(ids, label):
    if not isinstance(ids, list):
        raise ValueError(f"{label} must be a list")
    for item in ids:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"invalid ID in {label}")


def merge_recall(scope, ranked, lexical, max_extra) -> dict:
    """Merge ranked recall with lexical-only hits.

    Ranked IDs are preserved verbatim in order; at most ``max_extra`` distinct
    lexical-only IDs are appended in ascending ID order.
    """
    _validate_ids(scope, "scope")
    _validate_ids(ranked, "ranked")
    _validate_ids(lexical, "lexical")

    if isinstance(max_extra, bool) or not isinstance(max_extra, int) or max_extra <= 0:
        raise ValueError("max_extra must be a positive integer")
    if len(ranked) + max_extra > CAP:
        raise ValueError("combined result exceeds cap")

    scope_set = set(scope)
    if len(scope_set) != len(scope):
        raise ValueError("scope must contain unique IDs")
    if len(set(ranked)) != len(ranked):
        raise ValueError("ranked must contain unique IDs")
    if not scope_set.issuperset(ranked) or not scope_set.issuperset(lexical):
        raise ValueError("ID outside authorized scope")

    ranked_set = set(ranked)
    lexical_only = sorted(set(lexical) - ranked_set)
    added = lexical_only[:max_extra]

    return {
        "candidate_order": list(ranked) + added,
        "added_ids": added,
        "overlap_ids": sorted(ranked_set & set(lexical)),
        "omitted_ids": lexical_only[max_extra:],
    }
