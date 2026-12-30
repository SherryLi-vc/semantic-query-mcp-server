"""Pure authorization check for a `sq-gateway-v1` gateway policy document."""

import re

SCHEMA = "sq-gateway-v1"
SCOPES = frozenset({"local", "company"})
KEYS = frozenset({"schema", "scope", "not_before", "expires", "models"})
MAX_UNIX = 253402300799
_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,126}")


def _fail():
    raise ValueError("invalid gateway policy")


def _valid_model_name(value):
    if type(value) is not str or not value.isascii():
        return False
    if _MODEL_RE.fullmatch(value) is None:
        return False
    return all(part not in ("", ".", "..") for part in value.split("/"))


def authorize(policy, model, now):
    """Return the policy scope if ``model`` is authorized at ``now``.

    Raises ValueError for any malformed or unauthorized input; the message
    never echoes input values.
    """
    if type(policy) is not dict or set(policy) != KEYS:
        _fail()
    if any(type(key) is not str for key in policy):
        _fail()

    schema = policy["schema"]
    scope = policy["scope"]
    not_before = policy["not_before"]
    expires = policy["expires"]
    models = policy["models"]

    if type(schema) is not str or schema != SCHEMA:
        _fail()
    if type(scope) is not str or scope not in SCOPES:
        _fail()
    if type(not_before) is not int or type(expires) is not int:
        _fail()
    if not (0 <= not_before < expires <= MAX_UNIX):
        _fail()
    if type(models) is not list or not 1 <= len(models) <= 2:
        _fail()
    if any(not _valid_model_name(name) for name in models):
        _fail()
    folded = [name.casefold() for name in models]
    if len(set(folded)) != len(folded):
        _fail()
    if not _valid_model_name(model) or model not in models:
        _fail()
    if type(now) is not int or not not_before <= now < expires:
        _fail()
    return scope
