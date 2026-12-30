"""Gap calculations for ranked fast queries."""


def fast_gaps(scope, eligible, selected):
    """Return ranked omission, routing, expansion, and completion gaps."""
    if (
        type(scope) is not int
        or type(eligible) is not int
        or type(selected) is not int
        or selected < 0
        or eligible < selected
        or scope < eligible
        or selected > 100000
        or (eligible > 0 and selected == 0)
    ):
        raise ValueError("invalid fast_gaps arguments")

    capped_eligible = min(eligible, 100000)
    ranked_omitted = eligible - selected
    unrouted = scope - eligible

    if ranked_omitted and unrouted:
        reason = "LIMIT_AND_NO_ROUTE"
    elif ranked_omitted:
        reason = "LIMIT"
    elif unrouted:
        reason = "NO_ROUTE"
    else:
        reason = None

    return {
        "ranked_omitted": ranked_omitted,
        "unrouted": unrouted,
        "expandable": capped_eligible - selected,
        "complete_only": scope - capped_eligible,
        "reason": reason,
    }
