"""Hash-chained audit log for scan pages (accidental-corruption detection).

Not a signing scheme: anyone who can rewrite the file can recompute digests.
"""

import hashlib
import json
import re

GENESIS = "0" * 64

_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_EVENT_KEYS = frozenset(
    {"scan_id", "snapshot_sha256", "plan_sha256", "offset", "count", "success", "failed"}
)
_ENVELOPE_KEYS = frozenset({"previous", "event", "digest"})
_SCOPE_KEYS = ("scan_id", "snapshot_sha256", "plan_sha256")
_INT_KEYS = ("offset", "count", "success", "failed")


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _check_hex(value, length, name):
    pattern = _HEX32 if length == 32 else _HEX64
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise ValueError(f"{name} must be {length} lowercase hex chars")
    return value


def _validate_event(event):
    if not isinstance(event, dict) or set(event) != _EVENT_KEYS:
        raise ValueError("event must have exactly the keys " + ", ".join(sorted(_EVENT_KEYS)))
    _check_hex(event["scan_id"], 32, "scan_id")
    _check_hex(event["snapshot_sha256"], 64, "snapshot_sha256")
    _check_hex(event["plan_sha256"], 64, "plan_sha256")
    for key in _INT_KEYS:
        if not _is_int(event[key]):
            raise ValueError(f"{key} must be an int")
    if event["offset"] < 0:
        raise ValueError("offset must be nonnegative")
    if event["count"] <= 0:
        raise ValueError("count must be positive")
    if not 0 <= event["success"] <= event["count"]:
        raise ValueError("success must be within 0..count")
    if event["success"] + event["failed"] != event["count"]:
        raise ValueError("success + failed must equal count")
    return dict(event)


def _check_previous(previous):
    _check_hex(previous, 64, "previous")


def _digest(previous, event):
    body = _canonical({"previous": previous, "event": event})
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def encode_event(previous, event):
    """Return canonical JSON envelope {"previous", "event", "digest"}.

    digest = sha256 of canonical sort_keys/compact JSON of {"previous", "event"}.
    """
    _check_previous(previous)
    event = _validate_event(event)
    return _canonical({"previous": previous, "event": event,
                       "digest": _digest(previous, event)})


def _reject_constant(name):
    raise ValueError(f"non-finite JSON constant {name}")


def _object_no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


def _parse_line(line):
    if not isinstance(line, str):
        raise ValueError("chain line must be a str")
    try:
        return json.loads(line, object_pairs_hook=_object_no_duplicates,
                          parse_constant=_reject_constant)
    except ValueError as exc:
        raise ValueError(f"invalid JSON line: {exc}") from None


def verify_chain(lines, expected_tail):
    """Validate chain lines; return the list of event dicts.

    Rules: exact envelope/event keys, genesis start, contiguous digests,
    recomputed digests, constant scan scope, contiguous page offsets,
    and final digest == expected_tail.
    """
    _check_previous(expected_tail)
    events = []
    previous = GENESIS
    scope = None
    next_offset = 0
    for line in lines:
        envelope = _parse_line(line)
        if not isinstance(envelope, dict) or set(envelope) != _ENVELOPE_KEYS:
            raise ValueError("envelope must have exactly previous, event, digest")
        _check_previous(envelope["previous"])
        if envelope["previous"] != previous:
            raise ValueError("chain link broken: previous does not match prior digest")
        _check_hex(envelope["digest"], 64, "digest")
        event = _validate_event(envelope["event"])
        if _digest(previous, event) != envelope["digest"]:
            raise ValueError("digest mismatch: event altered")
        current_scope = tuple(event[k] for k in _SCOPE_KEYS)
        if scope is None:
            scope = current_scope
        elif scope != current_scope:
            raise ValueError("scan scope changed within chain")
        if event["offset"] != next_offset:
            raise ValueError("page gap or repeated page")
        next_offset = event["offset"] + event["count"]
        events.append(event)
        previous = envelope["digest"]
    if not events:
        raise ValueError("chain is empty")
    if previous != expected_tail:
        raise ValueError("tail digest mismatch: tail altered or removed")
    return events