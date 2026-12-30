"""Join separately audited hybrid outcomes with their exhaustive complement."""

_PRIMARY_STATES = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})
_REMAINDER_STATES = _PRIMARY_STATES | {"ERROR"}


def _valid_id(value):
    if type(value) is not str or not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _check_mapping(mapping, states):
    if type(mapping) is not dict:
        raise ValueError("mapping must be a plain dict")
    for key, value in mapping.items():
        if not _valid_id(key):
            raise ValueError("mapping key must be a nonblank plain string")
        if type(value) is not str or value not in states:
            raise ValueError("mapping value must be an allowed state")
    return set(mapping)


def join(scope, primary, remainder):
    """Return ``{id: state}`` for every ID in ``scope``, in scope order.

    ``primary`` holds MATCH/CONFLICT/UNKNOWN for audited candidates;
    ``remainder`` holds those or ERROR for the rest of ``scope``.
    Keys must be disjoint and together cover ``scope`` exactly.
    Raises ``ValueError`` for any malformed input.
    """
    if type(scope) is not list:
        raise ValueError("scope must be a plain list")
    ordered = []
    seen = set()
    for item in scope:
        if not _valid_id(item) or item in seen:
            raise ValueError("scope must contain unique nonblank plain string IDs")
        seen.add(item)
        ordered.append(item)

    primary_keys = _check_mapping(primary, _PRIMARY_STATES)
    if not primary_keys:
        raise ValueError("primary must be nonempty")
    remainder_keys = _check_mapping(remainder, _REMAINDER_STATES)

    if primary_keys & remainder_keys:
        raise ValueError("primary and remainder must be disjoint")
    if primary_keys | remainder_keys != seen:
        raise ValueError("primary and remainder must cover scope exactly")

    return {item: primary[item] if item in primary_keys else remainder[item] for item in ordered}
