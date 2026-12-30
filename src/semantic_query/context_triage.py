"""Triage of remainder records after hybrid completion."""

_STATES = ("MATCH", "CONFLICT", "UNKNOWN", "ERROR")
_PRIORITY = {"UNKNOWN": 0, "ERROR": 1, "MATCH": 2, "CONFLICT": 3}


def _check_plain_int(value):
    if type(value) is not int or value < 0:
        raise ValueError("invalid count")
    return value


def _check_plain_str(value):
    if type(value) is not str or not value.strip():
        raise ValueError("invalid identifier")
    return value


def summarize(counts, outcomes, *, limit=20):
    """Summarize missing-context evidence for remainder records."""
    if type(counts) is not dict or type(outcomes) is not dict:
        raise ValueError("counts and outcomes must be plain dicts")
    if type(limit) is not int or limit <= 0:
        raise ValueError("limit must be a positive int")

    parsed = {}
    for rid, pair in counts.items():
        _check_plain_str(rid)
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError("invalid count entry")
        parsed[rid] = (_check_plain_int(pair[0]), _check_plain_int(pair[1]))

    states = {}
    for rid, state in outcomes.items():
        _check_plain_str(rid)
        if type(state) is not str or state not in _STATES:
            raise ValueError("unknown state")
        states[rid] = state

    unknown = set(parsed) - set(states)
    if unknown:
        raise ValueError("counts reference unknown ids")

    untrusted = []
    unchanged = []
    truncated = []
    follow_up = []
    missing_links = 0

    for rid, state in states.items():
        if rid not in parsed:
            untrusted.append(rid)
            continue
        prior, other = parsed[rid]
        missing_links += prior
        if prior == 0:
            unchanged.append(rid)
        elif prior + other > limit:
            truncated.append(rid)
        else:
            follow_up.append(rid)

    follow_up.sort(key=lambda rid: (_PRIORITY[states[rid]], rid))
    return {
        "untrusted_ids": sorted(untrusted),
        "unchanged_ids": sorted(unchanged),
        "truncated_ids": sorted(truncated),
        "follow_up_ids": follow_up,
        "missing_links": missing_links,
    }
