"""Validation for untrusted route search receipts."""

_MODES = frozenset({"auto", "exhaustive", "hybrid"})
_BOOLS = ("require_all", "hybrid_available", "review")
_INTS = {  # name -> (low, high or None)
    "candidate_limit": (1, 1000),
    "available_calls": (0, None),
    "requested_page_size": (1, 20),
}
_FIELDS = frozenset({"requested_mode", "target_ms", "estimate_ms", *_BOOLS, *_INTS})


def _fail():
    raise ValueError("invalid route request")


def _is_int(value):
    return type(value) is int


def _check_int(value, low, high):
    if not _is_int(value) or value < low or (high is not None and value > high):
        _fail()


def validate_route_request(value) -> None:
    """Validate a route receipt dict; raise ValueError without echoing values."""
    if type(value) is not dict or set(value) != _FIELDS:
        _fail()

    mode = value["requested_mode"]
    if type(mode) is not str or mode not in _MODES:
        _fail()

    for name in _BOOLS:
        if type(value[name]) is not bool:
            _fail()

    for name, (low, high) in _INTS.items():
        _check_int(value[name], low, high)

    target_ms = value["target_ms"]
    estimate_ms = value["estimate_ms"]
    if target_ms is None or estimate_ms is None:
        if target_ms is not None or estimate_ms is not None:
            _fail()
    else:
        _check_int(target_ms, 1, 86400000)
        _check_int(estimate_ms, 1, 86400000)
