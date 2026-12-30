"""Authorized correction links between visible timeline events.

The public entry point is :func:`visible_links`.
"""

_EVENT_KEYS = frozenset(("id", "subject", "slot", "occurred", "replaces"))


def _is_clean_text(value):
    """Exact str, nonblank, trimmed, and free of surrogate code points."""
    if type(value) is not str:
        return False
    if not value or value != value.strip():
        return False
    for char in value:
        if "\ud800" <= char <= "\udfff":
            return False
    return True


def _fail():
    raise ValueError("invalid timeline links input")


def visible_links(events, visible_ids):
    """Map each visible event id to its authorized correction target.

    ``events`` is a plain list of plain dicts with exactly the keys
    ``id``, ``subject``, ``slot``, ``occurred`` and ``replaces``.  Text
    fields are nonblank trimmed ``str`` values without surrogates,
    ``occurred`` is an exact ``int`` (``bool`` excluded) and ``replaces``
    is ``None`` or a nonblank trimmed ``str``.  Event ids are unique.

    ``visible_ids`` is a plain list of unique nonblank trimmed ids that
    are a subset of the event ids, in arbitrary order.

    The result is a fresh plain ``dict`` keyed by every visible id in
    ``visible_ids`` order.  A key maps to the referenced target id only
    when the target is itself visible; otherwise the value is ``None``.
    References to absent or invisible targets are redacted rather than
    rejected, and no transitive links are inferred.

    Whenever both the source and the referenced target are visible the
    link must be authorized: it must not be a self reference, the
    subject and slot must match, and the target must have occurred
    strictly before the source.  A link failing that check raises
    ``ValueError`` instead of being redacted.

    Raises ``ValueError`` for any malformed input without echoing it.
    """
    if type(events) is not list or type(visible_ids) is not list:
        _fail()

    by_id = {}
    for event in events:
        if type(event) is not dict or len(event) != 5:
            _fail()
        for key in event:
            if type(key) is not str or key not in _EVENT_KEYS:
                _fail()
        if not _is_clean_text(event["id"]):
            _fail()
        if not _is_clean_text(event["subject"]):
            _fail()
        if not _is_clean_text(event["slot"]):
            _fail()
        if type(event["occurred"]) is not int:
            _fail()
        replaces = event["replaces"]
        if replaces is not None and not _is_clean_text(replaces):
            _fail()
        event_id = event["id"]
        if event_id in by_id:
            _fail()
        by_id[event_id] = event

    visible = set()
    for visible_id in visible_ids:
        if not _is_clean_text(visible_id):
            _fail()
        if visible_id in visible or visible_id not in by_id:
            _fail()
        visible.add(visible_id)

    links = {}
    for visible_id in visible_ids:
        event = by_id[visible_id]
        target_id = event["replaces"]
        link = None
        if target_id is not None and target_id in visible:
            if target_id == visible_id:
                _fail()
            target = by_id[target_id]
            if (
                target["subject"] != event["subject"]
                or target["slot"] != event["slot"]
                or target["occurred"] >= event["occurred"]
            ):
                _fail()
            link = target_id
        links[visible_id] = link
    return links
