"""Audit the state of one part in a job ledger."""

_MAX_REVISION = 2**63 - 1
_HEX_DIGITS = frozenset("0123456789abcdef")
_STATUSES = frozenset(("SUCCESS", "EMPTY", "FAILED", "PENDING", "RUNNING"))
_ERROR = "invalid part_state input"


def _is_revision(value):
    return type(value) is int and 0 <= value <= _MAX_REVISION


def _is_signature(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(character in _HEX_DIGITS for character in value)
    )


def part_state(expected_rev, expected_sig, stored, *, valid=False) -> str:
    """Return the audited ledger state without modifying any input."""
    if not _is_revision(expected_rev) or not _is_signature(expected_sig):
        raise ValueError(_ERROR)
    if type(valid) is not bool:
        raise ValueError(_ERROR)

    if stored is None:
        if valid:
            raise ValueError(_ERROR)
        return "MISSING"

    if type(stored) is not tuple or len(stored) != 3:
        raise ValueError(_ERROR)

    revision, signature, status = stored
    if not _is_revision(revision) or not _is_signature(signature):
        raise ValueError(_ERROR)
    if type(status) is not str or status not in _STATUSES:
        raise ValueError(_ERROR)

    if revision != expected_rev or signature != expected_sig:
        if valid:
            raise ValueError(_ERROR)
        return "STALE"

    if status in ("SUCCESS", "EMPTY"):
        return status if valid else "INVALID"

    if valid:
        raise ValueError(_ERROR)
    return status
