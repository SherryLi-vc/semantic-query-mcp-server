"""Pure, trusted-settings helper for the recall policy.

Forwarded settings are read from an already-validated plain ``dict``; this
module performs no I/O, mutation, or interpretation beyond the rules below.
"""

_FLAG_KEY = "SQ_REQUIRE_RECALL"
_HEX_DIGITS = frozenset("0123456789abcdef")
_PIN_LENGTH = 64
_ERROR_MESSAGE = "invalid recall policy settings"


def _reject_subclass_or_surrogate_keys(env):
    for key in env:
        if type(key) is not str:
            raise ValueError(_ERROR_MESSAGE)
        try:
            key.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError(_ERROR_MESSAGE) from None


def _is_valid_pin(pin):
    if type(pin) is not str:
        return False
    if pin == "":
        return True
    if len(pin) != _PIN_LENGTH:
        return False
    return all(char in _HEX_DIGITS for char in pin)


def policy_env(env):
    """Return ``{}`` or ``{"SQ_REQUIRE_RECALL": "0" | "1"}`` from ``env``.

    ``env`` must be a plain ``dict`` with plain ``str`` keys (no surrogates).
    Entries other than ``SQ_REQUIRE_RECALL`` are ignored and never echoed.
    Raises ``ValueError`` for anything malformed.
    """
    if type(env) is not dict:
        raise ValueError(_ERROR_MESSAGE)
    _reject_subclass_or_surrogate_keys(env)
    if _FLAG_KEY not in env:
        return {}
    value = env[_FLAG_KEY]
    if type(value) is not str or value not in ("0", "1"):
        raise ValueError(_ERROR_MESSAGE)
    return {_FLAG_KEY: value}


def enforce_recall(env, *, vector, pin):
    """Enforce the recall pin policy for a profile; returns ``None``.

    ``vector`` must be an exact ``bool``; ``pin`` must be a plain ``str``
    that is empty or exactly 64 lowercase hex characters. A pin is required
    when ``vector`` is true and ``SQ_REQUIRE_RECALL`` is ``"1"``; a nonempty
    pin is rejected for a nonvector profile. Invalid pins are always
    rejected. Raises ``ValueError`` for anything malformed.
    """
    settings = policy_env(env)
    if type(vector) is not bool:
        raise ValueError(_ERROR_MESSAGE)
    if not _is_valid_pin(pin):
        raise ValueError(_ERROR_MESSAGE)
    require_pin = settings.get(_FLAG_KEY, "0") == "1"
    if vector:
        if require_pin and pin == "":
            raise ValueError(_ERROR_MESSAGE)
    elif pin != "":
        raise ValueError(_ERROR_MESSAGE)
    return None
