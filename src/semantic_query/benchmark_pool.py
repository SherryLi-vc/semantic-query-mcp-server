"""Validation and normalization for benchmark query pools."""

_POOL_NAMES = ("sql_like", "fts", "dense", "hybrid", "attributes")


def _is_valid_identifier(value):
    if type(value) is not str or not value or value.strip() != value:
        return False
    return not any(0xD800 <= ord(character) <= 0xDFFF for character in value)


def _validate_ids(values, allowed_ids=None):
    if type(values) is not list or any(not _is_valid_identifier(value) for value in values):
        raise ValueError("invalid input")
    value_set = set(values)
    if len(value_set) != len(values):
        raise ValueError("invalid input")
    if allowed_ids is not None and not value_set.issubset(allowed_ids):
        raise ValueError("invalid input")


def validate_pool(scope, pools, limit):
    """Return sorted pool copies after strictly validating all arguments."""
    if type(scope) is not list or not scope:
        raise ValueError("invalid input")
    _validate_ids(scope)
    scope_ids = set(scope)

    if type(pools) is not dict or any(type(key) is not str for key in pools):
        raise ValueError("invalid input")
    if set(pools) != set(_POOL_NAMES):
        raise ValueError("invalid input")
    if type(limit) is not int or limit < 1:
        raise ValueError("invalid input")

    for name in _POOL_NAMES:
        values = pools[name]
        _validate_ids(values, scope_ids)
        if name != "sql_like" and len(values) > limit:
            raise ValueError("invalid input")

    result = {name: sorted(pools[name]) for name in _POOL_NAMES}
    result["review"] = result["hybrid"].copy()
    return result
