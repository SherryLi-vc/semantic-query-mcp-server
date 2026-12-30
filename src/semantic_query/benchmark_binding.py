"""Validation of restricted benchmark bindings."""

_MESSAGE = "invalid benchmark binding"

_HEX_DIGITS = frozenset("0123456789abcdef")

_BINDING_KEYS = frozenset(("dataset", "sources_sha256", "plan", "event_keys"))
_PLAN_KEYS = frozenset(("predicates", "expression"))
_PREDICATE_REQUIRED = frozenset(("id", "field", "text"))
_PREDICATE_ALLOWED = frozenset(("id", "field", "text", "name", "value", "subject"))
_EXPRESSION_KEYS = frozenset(("and",))


def _fail():
    raise ValueError(_MESSAGE)


def _plain_str(value):
    """Require an exact str without surrogate code points."""
    if type(value) is not str:
        _fail()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        _fail()
    return value


def _text(value, trimmed):
    _plain_str(value)
    if value.strip() == "":
        _fail()
    if trimmed and value != value.strip():
        _fail()


def _exact_keys(mapping, expected):
    for key in mapping:
        _plain_str(key)
    if set(mapping) != expected:
        _fail()


def _validate_predicate(predicate, ids, fields):
    if type(predicate) is not dict:
        _fail()
    for key in predicate:
        _plain_str(key)
    keys = set(predicate)
    if not _PREDICATE_REQUIRED <= keys <= _PREDICATE_ALLOWED:
        _fail()
    if ("name" in predicate) != ("value" in predicate):
        _fail()
    for key in ("id", "field"):
        _text(predicate[key], True)
    _text(predicate["text"], False)
    for key in ("name", "value", "subject"):
        if key in predicate:
            _text(predicate[key], False)
    identifier = predicate["id"]
    if identifier in ids:
        _fail()
    ids.append(identifier)
    fields.append(predicate["field"])


def _validate_expression(expression, ids):
    if len(ids) == 1:
        _plain_str(expression)
        if expression != ids[0]:
            _fail()
        return
    if type(expression) is not dict:
        _fail()
    _exact_keys(expression, _EXPRESSION_KEYS)
    sequence = expression["and"]
    if type(sequence) is not list:
        _fail()
    if len(sequence) != len(ids):
        _fail()
    for item in sequence:
        _plain_str(item)
    if sequence != ids:
        _fail()


def _validate_event_keys(event_keys, fields):
    if type(event_keys) is not dict:
        _fail()
    for key, value in event_keys.items():
        _text(key, True)
        _text(value, True)
    if event_keys and not set(fields) <= set(event_keys):
        _fail()


def validate_binding(binding):
    """Validate a restricted benchmark binding; return None on success."""
    if type(binding) is not dict:
        _fail()
    _exact_keys(binding, _BINDING_KEYS)

    _text(binding["dataset"], True)

    digest = binding["sources_sha256"]
    _plain_str(digest)
    if len(digest) != 64:
        _fail()
    for char in digest:
        if char not in _HEX_DIGITS:
            _fail()

    plan = binding["plan"]
    if type(plan) is not dict:
        _fail()
    _exact_keys(plan, _PLAN_KEYS)

    predicates = plan["predicates"]
    if type(predicates) is not list:
        _fail()
    if not 1 <= len(predicates) <= 32:
        _fail()

    ids = []
    fields = []
    for predicate in predicates:
        _validate_predicate(predicate, ids, fields)

    _validate_expression(plan["expression"], ids)
    _validate_event_keys(binding["event_keys"], fields)
    return None
