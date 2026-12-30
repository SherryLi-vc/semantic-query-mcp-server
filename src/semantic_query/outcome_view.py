"""Strictly validated outcome views over semantic query status totals.

Plain builtins only: ``str`` keys, ``int`` counts, ``bool`` flags and plain
``dict`` containers. Subclasses (including ``bool`` posing as ``int``) are
rejected. Every malformed input raises a generic ``ValueError`` that never
echoes the offending value. Nothing is mutated and no I/O is performed.
"""

_KEYS = ("MATCH", "CONFLICT", "UNKNOWN", "ERROR", "PENDING", "STALE")
_UNRESOLVED_KEYS = ("ERROR", "PENDING", "STALE")
_VIEW_KEYS = frozenset(("group", "count", "totals", "unresolved", "unknown"))
_MODES = ("fast", "complete")
_MAX_COUNT = 2**63 - 1


def _is_count(value):
    """True for a plain int (not bool) within the public count bounds."""
    return type(value) is int and 0 <= value <= _MAX_COUNT


def _check_metadata(group, scope, complete, mode):
    if type(group) is not str or group not in _KEYS:
        raise ValueError("invalid outcome group")
    if not _is_count(scope):
        raise ValueError("invalid outcome scope")
    if type(complete) is not bool:
        raise ValueError("invalid outcome complete flag")
    if type(mode) is not str or mode not in _MODES:
        raise ValueError("invalid outcome mode")


def _checked_totals(totals, scope):
    """Validate a totals mapping against scope and return a fresh copy."""
    if type(totals) is not dict or len(totals) != len(_KEYS):
        raise ValueError("invalid outcome totals")
    copied = {}
    total = 0
    for key in _KEYS:
        if key not in totals:
            raise ValueError("invalid outcome totals")
        value = totals[key]
        if not _is_count(value):
            raise ValueError("invalid outcome totals")
        copied[key] = value
        total += value
    for key in totals:
        if type(key) is not str:
            raise ValueError("invalid outcome totals")
    if total != scope:
        raise ValueError("outcome totals do not sum to scope")
    return copied


def outcome_view(group, totals, *, scope, complete, mode):
    """Build a validated outcome view dict for ``group``.

    The view has exactly the keys ``group``, ``count`` (``totals[group]``),
    ``totals`` (an independent plain copy), ``unresolved`` (ERROR + PENDING +
    STALE) and ``unknown`` (UNKNOWN). ``complete`` being true requires zero
    unresolved; UNKNOWN is allowed. ``mode`` is recorded metadata only and
    never implies completeness.
    """
    _check_metadata(group, scope, complete, mode)
    checked = _checked_totals(totals, scope)
    unresolved = checked["ERROR"] + checked["PENDING"] + checked["STALE"]
    unknown = checked["UNKNOWN"]
    if complete and unresolved != 0:
        raise ValueError("complete outcome view has unresolved items")
    return {
        "group": group,
        "count": checked[group],
        "totals": checked,
        "unresolved": unresolved,
        "unknown": unknown,
    }


def check_outcome_view(view, *, group, scope, complete, mode):
    """Verify an outcome view against the given metadata.

    Returns ``None`` when ``view`` is an exact plain dict with the expected
    schema, strict types (no bool as int, no subclasses) and values that match
    recomputation from the metadata. Missing or extra keys, tampered totals or
    metadata, and type violations all raise a generic ``ValueError``.
    """
    _check_metadata(group, scope, complete, mode)
    if type(view) is not dict or len(view) != len(_VIEW_KEYS) or set(view) != _VIEW_KEYS:
        raise ValueError("invalid outcome view")
    for key in view:
        if type(key) is not str:
            raise ValueError("invalid outcome view")
    if type(view["group"]) is not str or view["group"] != group:
        raise ValueError("outcome view group mismatch")
    checked = _checked_totals(view["totals"], scope)
    if not _is_count(view["count"]) or view["count"] != checked[group]:
        raise ValueError("outcome view count mismatch")
    unresolved = checked["ERROR"] + checked["PENDING"] + checked["STALE"]
    if not _is_count(view["unresolved"]) or view["unresolved"] != unresolved:
        raise ValueError("outcome view unresolved mismatch")
    if not _is_count(view["unknown"]) or view["unknown"] != checked["UNKNOWN"]:
        raise ValueError("outcome view unknown mismatch")
    if complete and unresolved != 0:
        raise ValueError("complete outcome view has unresolved items")
    return None
