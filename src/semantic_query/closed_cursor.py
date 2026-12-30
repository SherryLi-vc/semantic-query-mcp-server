"""Minimal privacy-safe terminal checkpoint for an exhausted or cancelled cursor."""

_KEYS = frozenset({
    "cursor", "ranking", "outcomes", "reviews",
    "tail", "event_tail", "closed_offset", "terminal",
})
_HEX = frozenset("0123456789abcdef")
_ZERO_TAIL = "0" * 64


def _fail():
    raise ValueError("invalid closed cursor state")


def _plain_int(value, minimum):
    return type(value) is int and value >= minimum


def _valid_tail(value):
    return (
        type(value) is str
        and len(value) == 64
        and value != _ZERO_TAIL
        and all(char in _HEX for char in value)
    )


def close_state(offset, tail, event_tail, cancelled):
    """Build a minimal terminal checkpoint, dropping all per-record data."""
    if not _plain_int(offset, 1):
        _fail()
    if not _valid_tail(tail) or not _valid_tail(event_tail):
        _fail()
    if type(cancelled) is not bool:
        _fail()
    return {
        "cursor": None,
        "ranking": None,
        "outcomes": {},
        "reviews": {},
        "tail": tail,
        "event_tail": event_tail,
        "closed_offset": offset,
        "terminal": "CANCELLED" if cancelled else "CLOSED",
    }


def read_closed(state, *, size, hybrid, extra):
    """Validate a terminal checkpoint and return (offset, tail, event_tail, terminal)."""
    if type(state) is not dict:
        _fail()
    for key in state:
        if type(key) is not str:
            _fail()
    if set(state) != _KEYS:
        _fail()
    if state["cursor"] is not None or state["ranking"] is not None:
        _fail()
    outcomes = state["outcomes"]
    reviews = state["reviews"]
    if type(outcomes) is not dict or outcomes:
        _fail()
    if type(reviews) is not dict or reviews:
        _fail()
    offset = state["closed_offset"]
    tail = state["tail"]
    event_tail = state["event_tail"]
    terminal = state["terminal"]
    if not _plain_int(offset, 1):
        _fail()
    if not _valid_tail(tail) or not _valid_tail(event_tail):
        _fail()
    if type(terminal) is not str or terminal not in ("CLOSED", "CANCELLED"):
        _fail()
    if not _plain_int(size, 1):
        _fail()
    if type(hybrid) is not bool:
        _fail()
    if not _plain_int(extra, 0) or (extra != 0 and not hybrid):
        _fail()
    if terminal == "CLOSED":
        if hybrid:
            if offset > size + extra:
                _fail()
        elif offset != size:
            _fail()
    elif offset >= size + extra:
        _fail()
    return (offset, tail, event_tail, terminal)
