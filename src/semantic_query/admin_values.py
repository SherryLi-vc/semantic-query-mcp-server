"""Build CLI admin option/value pairs from a plain options mapping."""

import math

_OPTION_KEYS = frozenset({"stages", "batch_size", "max_tokens", "rate", "stop_after"})
_INT_KEYS = ("batch_size", "max_tokens", "stop_after")

_DEFAULT_BATCH_SIZE = 64
_DEFAULT_MAX_TOKENS = 8192
_DEFAULT_RATE = 0
_DEFAULT_STOP_AFTER = None


def _reject():
    raise ValueError("invalid admin options") from None


def _invoke(callback, *args):
    """Call a trusted callback, redacting any ValueError/OverflowError."""
    try:
        return callback(*args)
    except (ValueError, OverflowError):
        _reject()


def _format_rate(rate):
    try:
        value = float(rate)
    except (ValueError, OverflowError):
        _reject()
    if not math.isfinite(value):
        _reject()
    return repr(value)


def admin_values(options, *, validate_limits, stage_manifest):
    """Return alternating CLI option and string value pairs in fixed order.

    Only supplied keys appear, in the order ``--stages``, ``--batch-size``,
    ``--max-tokens``, ``--rate``, ``--stop-after``.  Invalid input raises a
    generic ``ValueError`` that never echoes the rejected value.
    """
    if type(options) is not dict:
        _reject()
    for key in options:
        if type(key) is not str or key not in _OPTION_KEYS:
            _reject()

    has_stages = "stages" in options
    if has_stages and type(options["stages"]) is not str:
        _reject()
    for name in _INT_KEYS:
        if name in options and type(options[name]) is not int:
            _reject()
    has_rate = "rate" in options
    if has_rate and type(options["rate"]) not in (int, float):
        _reject()

    batch_size = options.get("batch_size", _DEFAULT_BATCH_SIZE)
    max_tokens = options.get("max_tokens", _DEFAULT_MAX_TOKENS)
    rate = options["rate"] if has_rate else _DEFAULT_RATE
    stop_after = options.get("stop_after", _DEFAULT_STOP_AFTER)

    if has_stages:
        allowed_stages = _invoke(stage_manifest, options["stages"].split(","))
        if type(allowed_stages) is not list or not allowed_stages:
            _reject()
        for stage in allowed_stages:
            if type(stage) is not str:
                _reject()

    _invoke(validate_limits, batch_size, max_tokens, rate, stop_after)

    pairs = []
    if has_stages:
        pairs.extend(("--stages", ",".join(allowed_stages)))
    if "batch_size" in options:
        pairs.extend(("--batch-size", str(batch_size)))
    if "max_tokens" in options:
        pairs.extend(("--max-tokens", str(max_tokens)))
    if has_rate:
        pairs.extend(("--rate", _format_rate(rate)))
    if "stop_after" in options:
        pairs.extend(("--stop-after", str(stop_after)))
    return tuple(pairs)
