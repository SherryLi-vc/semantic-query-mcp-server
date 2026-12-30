"""Adaptive fast-window limit selection.

Pure arithmetic on exact built-in ``int`` values only; no allocations depend
on the size of ``eligible``.
"""

_MAX_CEILING = 100000
_ERROR = "invalid adaptive limit arguments"


def next_limit(current, ceiling, *, eligible, tied_out, outstanding):
    """Return the next fast-window limit, or ``None`` to stop fast mode.

    ``current`` is the active window limit and ``ceiling`` its upper bound.
    ``eligible`` is the total number of positively ranked records, including
    those already selected. ``tied_out`` is the number of unselected records
    tied with the last selected score. ``outstanding`` is the number of
    selected records still lacking a successful judgment (not in-flight
    requests).

    All arguments must be exact ``int`` values satisfying::

        1 <= current <= ceiling <= 100000
        eligible >= 0
        0 <= tied_out <= max(eligible - current, 0)
        0 <= outstanding <= min(current, eligible)

    Raises a generic ``ValueError`` (no argument echo) otherwise.
    """
    for value in (current, ceiling, eligible, tied_out, outstanding):
        if type(value) is not int:
            raise ValueError(_ERROR)
    if not 1 <= current <= ceiling <= _MAX_CEILING:
        raise ValueError(_ERROR)
    if eligible < 0:
        raise ValueError(_ERROR)
    if not 0 <= tied_out <= max(eligible - current, 0):
        raise ValueError(_ERROR)
    if not 0 <= outstanding <= min(current, eligible):
        raise ValueError(_ERROR)

    if current == ceiling:
        return None

    base_step = min(ceiling, 2 * current)

    if outstanding > 0:
        return base_step

    if current >= eligible:
        return None

    return min(max(base_step, current + tied_out), ceiling, eligible)
