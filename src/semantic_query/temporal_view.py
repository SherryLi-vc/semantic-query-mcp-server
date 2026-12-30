"""Offline temporal projection of authorized event streams."""

_MODES = ("current", "as_of", "history")
_KEYS = frozenset(
    ("id", "subject", "slot", "value", "occurred", "recorded", "until", "replaces")
)
_INVALID = "invalid temporal view input"


def _is_int(value):
    return type(value) is int


def _is_text(value):
    return type(value) is str and value.strip() != "" and value == value.strip()


def _validate(events, mode, at, known_at):
    if type(mode) is not str or mode not in _MODES:
        raise ValueError(_INVALID)
    if not _is_int(at) or not _is_int(known_at):
        raise ValueError(_INVALID)
    if type(events) is not list:
        raise ValueError(_INVALID)
    seen = set()
    for event in events:
        if type(event) is not dict:
            raise ValueError(_INVALID)
        if set(event) != _KEYS or any(type(key) is not str for key in event):
            raise ValueError(_INVALID)
        for name in ("id", "subject", "slot", "value"):
            if not _is_text(event[name]):
                raise ValueError(_INVALID)
        if not _is_int(event["occurred"]) or not _is_int(event["recorded"]):
            raise ValueError(_INVALID)
        until = event["until"]
        if until is not None and (not _is_int(until) or until <= event["occurred"]):
            raise ValueError(_INVALID)
        replaces = event["replaces"]
        if replaces is not None and not _is_text(replaces):
            raise ValueError(_INVALID)
        identifier = event["id"]
        if identifier in seen:
            raise ValueError(_INVALID)
        seen.add(identifier)


def project(events, *, mode, at, known_at):
    """Project visible events onto statuses at a point in time."""
    _validate(events, mode, at, known_at)

    visible = [
        event
        for event in events
        if event["occurred"] <= at and event["recorded"] <= known_at
    ]
    by_id = {event["id"]: event for event in visible}

    superseded = set()
    for event in visible:
        target_id = event["replaces"]
        if target_id is None:
            continue
        target = by_id.get(target_id)
        if target is None:
            continue
        if (
            target is event
            or target["subject"] != event["subject"]
            or target["slot"] != event["slot"]
            or target["occurred"] >= event["occurred"]
        ):
            raise ValueError(_INVALID)
        if event["until"] is None or at < event["until"]:
            superseded.add(target_id)

    status = {}
    groups = {}
    for event in visible:
        identifier = event["id"]
        if identifier in superseded:
            status[identifier] = "SUPERSEDED"
        elif event["until"] is not None and at >= event["until"]:
            status[identifier] = "EXPIRED"
        else:
            status[identifier] = "ACTIVE"
        groups.setdefault((event["subject"], event["slot"]), []).append(event)

    for group in groups.values():
        values = {
            event["value"] for event in group if status[event["id"]] == "ACTIVE"
        }
        if len(values) > 1:
            for event in group:
                if status[event["id"]] == "ACTIVE":
                    status[event["id"]] = "REVIEW_REQUIRED"

    if mode == "history":
        return {identifier: status[identifier] for identifier in sorted(status)}
    return {
        identifier: status[identifier]
        for identifier in sorted(status)
        if status[identifier] in ("ACTIVE", "REVIEW_REQUIRED")
    }
