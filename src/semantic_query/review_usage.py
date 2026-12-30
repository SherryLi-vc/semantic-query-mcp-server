"""Pure review and verification of semantic-query usage counters."""

_COUNTER_KEYS = (
    'called_ok',
    'called_error',
    'cache_hit',
    'cache_invalid',
    'deferred',
    'prior_failure',
    'busy',
)
_COUNTER_SET = frozenset(_COUNTER_KEYS)
_REPORT_KEYS = _COUNTER_SET | {'total', 'budget', 'attempts'}

_BAD_COUNTS = 'invalid usage counts'
_BAD_PARAMS = 'invalid usage parameters'
_BAD_REPORT = 'invalid usage report'
_INCONSISTENT = 'inconsistent usage report'


def _is_count(value):
    return type(value) is int and value >= 0


def _check_params(*values):
    for value in values:
        if not _is_count(value):
            raise ValueError(_BAD_PARAMS)


def review_usage(counts, *, attempts, budget, capacity):
    """Return a fresh plain usage report derived from ``counts``.

    ``counts`` must be a plain dict whose keys are a subset of the seven
    known counter names and whose values are nonnegative plain ints.
    ``called_ok + called_error`` must equal ``attempts`` and neither the
    attempts nor the summed total may exceed ``budget`` / ``capacity``.
    """
    _check_params(attempts, budget, capacity)
    if type(counts) is not dict:
        raise ValueError(_BAD_COUNTS)
    resolved = {}
    for key, value in counts.items():
        if type(key) is not str or key not in _COUNTER_SET:
            raise ValueError(_BAD_COUNTS)
        if not _is_count(value):
            raise ValueError(_BAD_COUNTS)
        resolved[key] = value
    for key in _COUNTER_KEYS:
        if key not in resolved:
            resolved[key] = 0
    if resolved['called_ok'] + resolved['called_error'] != attempts:
        raise ValueError(_INCONSISTENT)
    if attempts > budget:
        raise ValueError(_INCONSISTENT)
    total = 0
    for key in _COUNTER_KEYS:
        total += resolved[key]
    if total > capacity:
        raise ValueError(_INCONSISTENT)
    report = {key: resolved[key] for key in _COUNTER_KEYS}
    report['total'] = total
    report['budget'] = budget
    report['attempts'] = attempts
    return report


def verify_usage(report, *, attempts, capacity):
    """Validate a report produced by :func:`review_usage`.

    The report must be a plain dict carrying exactly the returned schema,
    every numeric field being a nonnegative plain int, with ``attempts``
    bound to the supplied value and the total within ``capacity``.
    Returns ``None`` on success and raises ``ValueError`` otherwise.
    """
    _check_params(attempts, capacity)
    if type(report) is not dict:
        raise ValueError(_BAD_REPORT)
    if len(report) != len(_REPORT_KEYS):
        raise ValueError(_BAD_REPORT)
    for key in report.keys():
        if type(key) is not str or key not in _REPORT_KEYS:
            raise ValueError(_BAD_REPORT)
    for key in _REPORT_KEYS:
        if not _is_count(report[key]):
            raise ValueError(_BAD_REPORT)
    if report['attempts'] != attempts:
        raise ValueError(_BAD_REPORT)
    counts = {key: report[key] for key in _COUNTER_KEYS}
    expected = review_usage(
        counts,
        attempts=attempts,
        budget=report['budget'],
        capacity=capacity,
    )
    if expected != report:
        raise ValueError(_BAD_REPORT)
    return None
