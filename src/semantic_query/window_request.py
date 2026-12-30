"""Reconstruct the final request in a progressive field-export window."""


_HEX_DIGITS = frozenset("0123456789abcdef")
_ERROR = "invalid window request"


def _invalid():
    raise ValueError(_ERROR)


def _has_exact_string_keys(mapping):
    return all(type(key) is str for key in mapping)


def window_request(request, steps, export, *, validate_limits):
    """Return the request represented by the last step of an export window."""
    if type(request) is not dict or not _has_exact_string_keys(request):
        _invalid()
    if any(key in request for key in ("mode", "limit", "expand_from")):
        _invalid()
    if "plan" not in request:
        _invalid()

    plan = request["plan"]
    if type(plan) is dict:
        if not plan:
            _invalid()
    elif type(plan) is str:
        if not plan.strip():
            _invalid()
    else:
        _invalid()

    if type(steps) is not list or not 1 <= len(steps) <= 33:
        _invalid()

    query_ids = set()
    fast_limits = []
    complete_seen = False

    for index, step in enumerate(steps):
        if type(step) is not dict or not _has_exact_string_keys(step):
            _invalid()
        if not all(key in step for key in ("mode", "limit", "query_id")):
            _invalid()

        mode = step["mode"]
        limit = step["limit"]
        query_id = step["query_id"]

        if type(query_id) is not str or len(query_id) != 40:
            _invalid()
        if any(character not in _HEX_DIGITS for character in query_id):
            _invalid()
        if query_id in query_ids:
            _invalid()
        query_ids.add(query_id)

        if type(mode) is not str:
            _invalid()
        if mode == "fast":
            if complete_seen or type(limit) is not int:
                _invalid()
            fast_limits.append(limit)
        elif mode == "complete":
            if (
                complete_seen
                or not fast_limits
                or index != len(steps) - 1
                or limit is not None
            ):
                _invalid()
            complete_seen = True
        else:
            _invalid()

    if type(export) is not dict or not _has_exact_string_keys(export):
        _invalid()
    if not all(key in export for key in ("mode", "query_id")):
        _invalid()
    if type(export["mode"]) is not str or type(export["query_id"]) is not str:
        _invalid()

    last = steps[-1]
    if export["mode"] != last["mode"] or export["query_id"] != last["query_id"]:
        _invalid()
    if not callable(validate_limits):
        _invalid()

    try:
        validate_limits(fast_limits)
    except ValueError:
        raise ValueError(_ERROR) from None

    result = request.copy()
    result["mode"] = last["mode"]
    if last["mode"] == "fast":
        result["limit"] = last["limit"]
    result["expand_from"] = steps[-2]["query_id"] if len(steps) > 1 else None
    return result
