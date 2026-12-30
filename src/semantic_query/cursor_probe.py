from hmac import compare_digest


_PROBE_KEYS = {"offset", "audit_tail", "event_tail"}
_HEX = frozenset("0123456789abcdef")


def _is_digest(value):
    return (
        type(value) is str
        and len(value) == 64
        and value != "0" * 64
        and set(value) <= _HEX
    )


def reconcile(probe, *, cursor, tail, event_tail, interrupted, terminal):
    if (
        type(probe) is not dict
        or not all(type(key) is str for key in probe)
        or set(probe) != _PROBE_KEYS
    ):
        raise ValueError("invalid reconcile input")
    offset = probe["offset"]
    audit_tail = probe["audit_tail"]
    probe_event_tail = probe["event_tail"]
    if type(offset) is not int or offset <= 0 or type(cursor) is not int or cursor <= 0:
        raise ValueError("invalid reconcile input")
    if not all(map(_is_digest, (audit_tail, probe_event_tail, tail, event_tail))):
        raise ValueError("invalid reconcile input")
    if type(interrupted) is not bool:
        raise ValueError("invalid reconcile input")
    if terminal is not None and (
        type(terminal) is not str or terminal not in {"CLOSED", "CANCELLED"}
    ):
        raise ValueError("invalid reconcile input")
    if terminal is not None and interrupted:
        raise ValueError("invalid reconcile input")

    if offset < cursor:
        return "GAP"
    if offset > cursor:
        return "AHEAD"
    audit_matches = compare_digest(audit_tail, tail)
    event_matches = compare_digest(probe_event_tail, event_tail)
    if not audit_matches or not event_matches:
        return "DIVERGED"
    if terminal is not None:
        return terminal
    if interrupted:
        return "INTERRUPTED"
    return "READY"
