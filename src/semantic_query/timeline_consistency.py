"""Consistency checks for time-filtered timeline projections.

The temporal engine itself is trusted here; this module only validates that a
caller-supplied projection of visible records is internally consistent.
"""

_ACTIVE = "ACTIVE"
_REVIEW_REQUIRED = "REVIEW_REQUIRED"
_EXPIRED = "EXPIRED"
_SUPERSEDED = "SUPERSEDED"

_STATUSES = frozenset({_ACTIVE, _REVIEW_REQUIRED, _EXPIRED, _SUPERSEDED})
_LIVE_STATUSES = frozenset({_ACTIVE, _REVIEW_REQUIRED})
_TERMINAL_STATUSES = frozenset({_EXPIRED, _SUPERSEDED})

_FIELD_ERROR = "observation fields must be plain non-blank trimmed UTF-8 strings"


def _check_field(value):
    """Validate one observation field without echoing its contents."""
    if type(value) is not str:
        raise ValueError(_FIELD_ERROR)
    if not value or value.strip() != value:
        raise ValueError(_FIELD_ERROR)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(_FIELD_ERROR) from None


def check_projection(observations, *, filtered):
    """Validate consistency of a time-filtered timeline projection.

    ``observations`` is a plain list of ``(id, subject, slot, value, reported,
    recomputed)`` tuples.  ``filtered`` is an exact ``bool``.  Raises a generic
    ``ValueError`` on any inconsistency or malformed input; returns ``None``.
    """
    if type(observations) is not list:
        raise ValueError("observations must be a plain list")
    if type(filtered) is not bool:
        raise ValueError("filtered must be a plain bool")

    seen_ids = set()
    live_statuses = {}
    live_values = {}

    for observation in observations:
        if type(observation) is not tuple or len(observation) != 6:
            raise ValueError("each observation must be a plain 6-tuple")
        obs_id, subject, slot, value, reported, recomputed = observation
        for field in (obs_id, subject, slot, value, reported, recomputed):
            _check_field(field)
        if reported not in _STATUSES or recomputed not in _STATUSES:
            raise ValueError("statuses must be ACTIVE, REVIEW_REQUIRED, EXPIRED or SUPERSEDED")
        if obs_id in seen_ids:
            raise ValueError("observation ids must be unique")
        seen_ids.add(obs_id)

        if not filtered:
            if reported != recomputed:
                raise ValueError("unfiltered projection must report identical statuses")
        elif reported == _SUPERSEDED:
            # Hidden events may supersede a visible record, so any
            # recomputed state is acceptable for a superseded report.
            pass
        elif recomputed in _TERMINAL_STATUSES:
            if reported != recomputed:
                raise ValueError("terminal recomputed status requires a matching report")
        elif reported == _EXPIRED:
            raise ValueError("reported EXPIRED requires recomputed EXPIRED")

        if reported in _LIVE_STATUSES and recomputed in _LIVE_STATUSES:
            key = (subject, slot)
            status = live_statuses.get(key)
            if status is None:
                live_statuses[key] = reported
                live_values[key] = {value}
            else:
                if status != reported:
                    raise ValueError("live group must share a single reported live status")
                values = live_values[key]
                values.add(value)
                if len(values) > 1 and status != _REVIEW_REQUIRED:
                    raise ValueError("conflicting live values require REVIEW_REQUIRED")

    return None
