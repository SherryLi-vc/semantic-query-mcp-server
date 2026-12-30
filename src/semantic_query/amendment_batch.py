"""Offline batch planning for amendment edits (validation only, no writes)."""

_MAX_ITEMS = 256
_MAX_REVISION = 10 ** 18 - 1
_OPTIONAL_KEYS = frozenset({"revision"})
_REQUIRED_KEYS = frozenset({"rid", "field", "items"})


def _is_plain_str(value):
    return type(value) is str


def _has_surrogate(value):
    return any(0xD800 <= ord(ch) <= 0xDFFF for ch in value)


def _is_valid_name(value):
    return (
        _is_plain_str(value)
        and value != ""
        and value == value.strip()
        and not _has_surrogate(value)
    )


def _is_exact_int(value):
    return type(value) is int


def _fail():
    raise ValueError("invalid amendment batch")


def _validate_revisions(revisions):
    if type(revisions) is not dict:
        _fail()
    for key, value in revisions.items():
        if not _is_valid_name(key):
            _fail()
        if not _is_exact_int(value):
            _fail()
        if value < 1 or value > _MAX_REVISION:
            _fail()


def _validate_fields(fields):
    if type(fields) is not list or len(fields) == 0:
        _fail()
    seen = set()
    for name in fields:
        if not _is_valid_name(name):
            _fail()
        if name in seen:
            _fail()
        seen.add(name)


def _validate_record(record, revisions, fields, seen_pairs):
    if type(record) is not dict:
        _fail()
    for key in record.keys():
        if type(key) is not str:
            _fail()
    keys = set(record.keys())
    if not _REQUIRED_KEYS <= keys or not keys <= (_REQUIRED_KEYS | _OPTIONAL_KEYS):
        _fail()
    rid = record["rid"]
    field = record["field"]
    items = record["items"]
    if not _is_valid_name(rid) or rid not in revisions:
        _fail()
    if not _is_valid_name(field) or field not in fields:
        _fail()
    if "revision" in record:
        revision = record["revision"]
        if not _is_exact_int(revision) or revision != revisions[rid]:
            _fail()
    if type(items) is not list or len(items) > _MAX_ITEMS:
        _fail()
    for item in items:
        if type(item) is not dict:
            _fail()
    pair = (rid, field)
    if pair in seen_pairs:
        _fail()
    seen_pairs.add(pair)
    return (rid, field, revisions[rid], [dict(item) for item in items])


def plan_amendments(data, revisions, fields):
    """Validate a batch of offline edits and return fresh plan tuples.

    Returns a list of ``(rid, field, revision, items)`` tuples in input
    order. Raises a generic ``ValueError`` on any invalid input.
    """
    _validate_revisions(revisions)
    _validate_fields(fields)
    if type(data) is not list or len(data) == 0:
        _fail()
    fields_set = frozenset(fields)
    seen_pairs = set()
    plan = []
    for record in data:
        plan.append(_validate_record(record, revisions, fields_set, seen_pairs))
    return plan
