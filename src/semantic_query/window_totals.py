"""Validate progressive search window accounting across steps."""

__all__ = ["window_totals"]

_COUNT_KEYS = frozenset({"MATCH", "CONFLICT", "UNKNOWN", "ERROR", "STALE", "PENDING"})
_SUCCESS_KEYS = ("MATCH", "CONFLICT", "UNKNOWN")
_EXPANSION_KEYS = ("added", "resolved", "outstanding", "remaining", "attempts_left")
_STEP_KEYS = ("candidates", "judged", "judgment_attempts", "expansion", "counts")


def _fail():
    raise ValueError("invalid window accounting")


def _require_nonnegative_int(value):
    if type(value) is not int or value < 0:
        _fail()


def _require_exact_str_keys(mapping):
    for key in mapping:
        if type(key) is not str:
            _fail()


def window_totals(steps, scope):
    """Validate ``steps`` against ``scope`` and return total judgment attempts.

    ``steps`` is a nonempty list of at most 33 step dicts. Each step carries
    ``candidates``, ``judged``, ``judgment_attempts``, an ``expansion`` dict and
    a ``counts`` dict. The function raises a generic ``ValueError`` for any
    invalid input and never echoes input values.
    """
    if type(steps) is not list or type(scope) is not int:
        _fail()
    if not steps or len(steps) > 33 or scope < 0:
        _fail()

    total_attempts = 0
    previous_candidates = 0
    previous_judged = 0
    previous_outstanding = 0
    previous_attempts_left = None
    previous_success = {key: 0 for key in _SUCCESS_KEYS}

    for step in steps:
        if type(step) is not dict:
            _fail()
        _require_exact_str_keys(step)
        for key in _STEP_KEYS:
            if key not in step:
                _fail()

        candidates = step["candidates"]
        judged = step["judged"]
        judgment_attempts = step["judgment_attempts"]
        for value in (candidates, judged, judgment_attempts):
            _require_nonnegative_int(value)

        expansion = step["expansion"]
        if type(expansion) is not dict:
            _fail()
        _require_exact_str_keys(expansion)
        for key in _EXPANSION_KEYS:
            if key not in expansion:
                _fail()
        added = expansion["added"]
        resolved = expansion["resolved"]
        outstanding = expansion["outstanding"]
        remaining = expansion["remaining"]
        attempts_left = expansion["attempts_left"]
        for value in (added, resolved, outstanding, remaining, attempts_left):
            _require_nonnegative_int(value)

        counts = step["counts"]
        if type(counts) is not dict or set(counts) != _COUNT_KEYS:
            _fail()
        _require_exact_str_keys(counts)
        for value in counts.values():
            _require_nonnegative_int(value)

        if candidates > scope:
            _fail()
        if remaining != scope - candidates:
            _fail()
        if judged != candidates - outstanding:
            _fail()
        if added != candidates - previous_candidates:
            _fail()
        if resolved > previous_outstanding:
            _fail()
        if not resolved <= judged - previous_judged <= resolved + added:
            _fail()
        if previous_attempts_left is not None:
            if judgment_attempts + attempts_left != previous_attempts_left:
                _fail()
        if sum(counts.values()) != scope:
            _fail()
        if sum(counts[key] for key in _SUCCESS_KEYS) != judged:
            _fail()
        for key in _SUCCESS_KEYS:
            if counts[key] < previous_success[key]:
                _fail()

        total_attempts += judgment_attempts
        previous_candidates = candidates
        previous_judged = judged
        previous_outstanding = outstanding
        previous_attempts_left = attempts_left
        previous_success = {key: counts[key] for key in _SUCCESS_KEYS}

    return total_attempts
