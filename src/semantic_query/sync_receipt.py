"""Summaries for synchronization receipt attempts."""


_FIELDS = frozenset({"job", "snap", "status", "calls", "computed", "reused"})
_STATUSES = frozenset({"SUCCESS", "PARTIAL", "STALE", "CANCELLED", "PAUSED"})
_LOWER_HEX = frozenset("0123456789abcdef")


def _is_identifier(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(character in _LOWER_HEX for character in value)
    )


def summarize_passes(history, limit):
    """Validate and summarize a bounded, nonempty receipt history."""
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ValueError("invalid input")
    if type(history) is not list or not history or len(history) > limit:
        raise ValueError("invalid input")

    totals = {"calls": 0, "computed": 0, "reused": 0}
    copied_history = []
    last_index = len(history) - 1

    for index, item in enumerate(history):
        if type(item) is not dict or len(item) != len(_FIELDS):
            raise ValueError("invalid input")
        if any(type(key) is not str for key in item) or set(item) != _FIELDS:
            raise ValueError("invalid input")
        if not _is_identifier(item["job"]) or not _is_identifier(item["snap"]):
            raise ValueError("invalid input")

        status = item["status"]
        if type(status) is not str or status not in _STATUSES:
            raise ValueError("invalid input")
        if index != last_index and status != "STALE":
            raise ValueError("invalid input")

        for field in totals:
            value = item[field]
            if type(value) is not int or value < 0:
                raise ValueError("invalid input")
            totals[field] += value

        copied_history.append(item.copy())

    return {
        "attempts": len(history),
        "exhausted": len(history) == limit and history[-1]["status"] == "STALE",
        "totals": totals,
        "history": copied_history,
    }
