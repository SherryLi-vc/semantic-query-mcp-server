"""Per-stage progress and retryable failure summary from grouped counts."""

_KINDS = ("embed", "extract", "lexical")
_STATUSES = ("SUCCESS", "EMPTY", "RUNNING", "PENDING", "FAILED")
_KEYS = ("persisted", "resolved", "running", "pending", "retryable")


def _is_plain_text(value):
    """Return True for an exact str without surrogate code points."""
    if type(value) is not str:
        return False
    for char in value:
        if "\ud800" <= char <= "\udfff":
            return False
    return True


def _is_plain_count(value):
    """Return True for a positive exact int (bool excluded)."""
    return type(value) is int and value > 0


def _validate_stages(stages):
    if type(stages) is not list or not stages:
        raise ValueError("invalid stages")
    selected = []
    seen = set()
    for kind in stages:
        if not _is_plain_text(kind) or kind not in _KINDS:
            raise ValueError("invalid stages")
        if kind in seen:
            raise ValueError("invalid stages")
        seen.add(kind)
        selected.append(kind)
    return selected


def _summarize(counts):
    resolved = counts["SUCCESS"] + counts["EMPTY"]
    return {
        "persisted": sum(counts[status] for status in _STATUSES),
        "resolved": resolved,
        "running": counts["RUNNING"],
        "pending": counts["PENDING"],
        "retryable": counts["FAILED"],
    }


def stage_summary(groups, stages):
    """Summarize per-stage progress for the selected kinds.

    ``groups`` is a plain list of exact ``(kind, status, count)`` tuples with
    unique kind/status combinations; ``stages`` is a nonempty plain list of
    distinct valid kinds. Returns a dict keyed only by selected kinds, each
    value holding persisted, resolved, running, pending and retryable counts.
    """
    selected = _validate_stages(stages)
    if type(groups) is not list:
        raise ValueError("invalid groups")
    counts = {kind: {status: 0 for status in _STATUSES} for kind in selected}
    seen = set()
    for group in groups:
        if type(group) is not tuple or len(group) != 3:
            raise ValueError("invalid group")
        kind, status, count = group
        if not _is_plain_text(kind) or kind not in _KINDS:
            raise ValueError("invalid group")
        if not _is_plain_text(status) or status not in _STATUSES:
            raise ValueError("invalid group")
        if not _is_plain_count(count):
            raise ValueError("invalid group")
        key = (kind, status)
        if key in seen:
            raise ValueError("duplicate group")
        seen.add(key)
        if kind in counts:
            counts[kind][status] += count
    return {kind: _summarize(counts[kind]) for kind in selected}
