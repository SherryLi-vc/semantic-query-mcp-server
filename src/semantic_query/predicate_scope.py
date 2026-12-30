"""Restricted predicate computation for predicate scope checks."""

import re

MISSING_EVENT = "MISSING_EVENT"
SUBJECT_MISMATCH = "SUBJECT_MISMATCH"

_ID_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}", re.ASCII)
_MAX_CONDITIONS = 32


def _is_text(value):
    """Exact nonblank trimmed UTF-8 str, or False."""
    if type(value) is not str:
        return False
    if value == "" or value != value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _fail():
    raise ValueError("invalid input")


def restricted_predicates(conditions, subject, events):
    """Return a fresh dict of inapplicable predicate ids to reasons.

    ``conditions`` maps a predicate id to ``(field name, requested subject)``.
    ``subject`` is the trusted row subject or None. ``events`` maps field names
    to event ids (None disables the event check). Only inapplicable predicates
    appear in the result, valued ``MISSING_EVENT`` or ``SUBJECT_MISMATCH``.
    """
    if type(conditions) is not dict:
        _fail()
    if not 1 <= len(conditions) <= _MAX_CONDITIONS:
        _fail()
    parsed = []
    for predicate_id, condition in conditions.items():
        if type(predicate_id) is not str:
            _fail()
        if _ID_PATTERN.fullmatch(predicate_id) is None:
            _fail()
        if type(condition) is not tuple or len(condition) != 2:
            _fail()
        field, requested = condition
        if not _is_text(field):
            _fail()
        if requested is not None and not _is_text(requested):
            _fail()
        parsed.append((predicate_id, field, requested))
    if subject is not None and not _is_text(subject):
        _fail()
    checked_events = None
    if events is not None:
        if type(events) is not dict:
            _fail()
        for event_field, event_id in events.items():
            if not _is_text(event_field):
                _fail()
            if event_id is not None and not _is_text(event_id):
                _fail()
        for _, field, _ in parsed:
            if field not in events:
                _fail()
        checked_events = events
    restricted = {}
    for predicate_id, field, requested in parsed:
        if checked_events is not None and checked_events[field] is None:
            restricted[predicate_id] = MISSING_EVENT
        elif (
            subject is not None
            and requested is not None
            and subject != requested
        ):
            restricted[predicate_id] = SUBJECT_MISMATCH
    return restricted
