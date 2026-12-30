"""Aggregate validated claim review rows in a single pass."""


_STATES = ("PENDING", "UNMAPPED", "EMPTY", "STALE", "APPROVED")


def _invalid():
    raise ValueError("invalid tally input") from None


def tally(rows, *, total):
    """Validate and reconcile an ordered iterable of claim review rows."""
    if type(total) is not int or total < 0:
        _invalid()

    try:
        iterator = iter(rows)
    except TypeError:
        _invalid()

    counts = {
        "PENDING": 0,
        "UNMAPPED": 0,
        "EMPTY": 0,
        "STALE": 0,
        "APPROVED": 0,
    }
    consumed = 0
    proposal_total = 0
    approved_claims = 0
    reviewed_empty = 0
    previous_id = None

    for row in iterator:
        if consumed == total:
            _invalid()
        if type(row) is not tuple or len(row) != 4:
            _invalid()

        rid, state, proposals, approved = row
        if type(rid) is not str or not rid or rid != rid.strip():
            _invalid()
        try:
            rid.encode("utf-8")
        except UnicodeEncodeError:
            _invalid()
        if type(state) is not str or state not in _STATES:
            _invalid()
        if type(proposals) is not int or proposals < 0:
            _invalid()
        if state == "PENDING" and proposals == 0:
            _invalid()
        if state in ("EMPTY", "UNMAPPED") and proposals != 0:
            _invalid()
        if state == "APPROVED":
            if type(approved) is not int or approved < 0:
                _invalid()
        elif approved is not None:
            _invalid()
        if previous_id is not None and rid <= previous_id:
            _invalid()

        previous_id = rid
        consumed += 1
        counts[state] += 1
        proposal_total += proposals
        if approved is not None:
            approved_claims += approved
            if approved == 0:
                reviewed_empty += 1

    if consumed != total:
        _invalid()

    return {
        "total": total,
        "counts": counts,
        "proposals": proposal_total,
        "approved_claims": approved_claims,
        "remaining": counts["PENDING"] + counts["UNMAPPED"] + counts["STALE"],
        "reviewed_empty": reviewed_empty,
    }
