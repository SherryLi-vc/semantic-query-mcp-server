"""Reconcile one page of a verified human amendment transaction.

The page is described twice: ``before`` is the reviewed snapshot and
``after`` is the proposed result.  ``changes`` lists the amendments the
human approved for this page.  The function validates that the
transaction is aligned (same ascending ids and revisions on both pages),
that only the approved rows changed and that each approved row became
``APPROVED`` with the desired digest.  It then reports how many rows
still need work and where processing should continue.
"""

_STATES = frozenset(("APPROVED", "EMPTY", "PENDING", "UNMAPPED", "STALE"))
_UNFINISHED = frozenset(("PENDING", "UNMAPPED", "STALE"))
_HEX_DIGITS = frozenset("0123456789abcdef")
_MAX_PAGE = 100


def _reject():
    raise ValueError("invalid argument")


def _check_identifier(value):
    if type(value) is not str:
        _reject()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        _reject()
    if not value or value != value.strip():
        _reject()


def _check_revision(value):
    if type(value) is not int or value <= 0:
        _reject()


def _check_digest(value):
    if type(value) is not str or len(value) != 64:
        _reject()
    for character in value:
        if character not in _HEX_DIGITS:
            _reject()


def _validate_page(page):
    if type(page) is not list or not 1 <= len(page) <= _MAX_PAGE:
        _reject()
    previous = None
    for row in page:
        if type(row) is not tuple or len(row) != 4:
            _reject()
        rid, revision, state, sha = row
        _check_identifier(rid)
        _check_revision(revision)
        if type(state) is not str or state not in _STATES:
            _reject()
        if state == "APPROVED":
            _check_digest(sha)
        elif sha is not None:
            _reject()
        if previous is not None and not previous < rid:
            _reject()
        previous = rid


def reconcile(before, after, changes, *, start, total):
    """Validate an amendment transaction for one page and report progress."""
    if type(start) is not int or type(total) is not int or start < 0 or total < 0:
        _reject()
    if type(before) is not list or type(after) is not list:
        _reject()
    length = len(before)
    if len(after) != length:
        _reject()
    _validate_page(before)
    _validate_page(after)
    if start + length > total:
        _reject()
    for expected, actual in zip(before, after):
        if expected[0] != actual[0] or expected[1] != actual[1]:
            _reject()

    if type(changes) is not list or not changes:
        _reject()
    positions = {row[0]: position for position, row in enumerate(before)}
    requested = {}
    for change in changes:
        if type(change) is not tuple or len(change) != 3:
            _reject()
        rid, revision, sha = change
        _check_identifier(rid)
        _check_revision(revision)
        _check_digest(sha)
        position = positions.get(rid)
        if position is None or position in requested:
            _reject()
        if before[position][1] != revision:
            _reject()
        requested[position] = sha

    modified = []
    for position, (expected, actual) in enumerate(zip(before, after)):
        sha = requested.get(position)
        if sha is None:
            if actual != expected:
                _reject()
        else:
            if actual[2] != "APPROVED" or actual[3] != sha:
                _reject()
            if actual != expected:
                modified.append((expected[0], expected[1], sha))

    remaining = 0
    for row in after:
        if row[2] in _UNFINISHED:
            remaining += 1

    if remaining:
        action, offset = "REVISIT", start
    elif start + length < total:
        action, offset = "NEXT", start + length
    else:
        action, offset = "END", None

    return {
        "submitted": len(changes),
        "modified": modified,
        "remaining": remaining,
        "action": action,
        "offset": offset,
    }
