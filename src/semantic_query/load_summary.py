"""Independent recomputation of metrics from two-client load test evidence."""

import math
import statistics

_SAMPLE_KEYS = frozenset(
    {
        "mode",
        "paged_rows",
        "pages",
        "admission_and_queue_s",
        "execution_s",
        "first_page_s",
        "end_to_end_s",
        "paging_during_other_execution_s",
    }
)
_TIME_KEYS = (
    "admission_and_queue_s",
    "execution_s",
    "first_page_s",
    "end_to_end_s",
    "paging_during_other_execution_s",
)
_LATENCY_KEYS = ("admission_and_queue_s", "first_page_s", "end_to_end_s")
_PAIR_MODES = ("complete", "fast")
_SLACK = 1e-8
_MAX_TIME = 1e9


def _reject():
    raise ValueError("invalid paired load evidence")


def _is_time(value):
    if type(value) is int:
        return 0 <= value <= _MAX_TIME
    if type(value) is float:
        return math.isfinite(value) and 0.0 <= value <= _MAX_TIME
    return False


def _is_result_number(value):
    if type(value) is int:
        return True
    return type(value) is float and math.isfinite(value)


def paired_load(samples, walls, *, scope, page_size):
    """Recompute load metrics from paired two-client evidence.

    ``samples`` is a plain list of 2..20 plain dicts arranged in
    consecutive pairs (mode ``complete`` then mode ``fast``). ``walls``
    holds one strictly positive duration per pair. Returns a plain dict
    with latency percentiles, verified query and row rates, and whether
    any cross-client overlap was observed.
    """
    if type(samples) is not list or type(walls) is not list:
        _reject()
    if type(scope) is not int or type(page_size) is not int:
        _reject()
    if scope < 1 or page_size < 1:
        _reject()
    count = len(samples)
    if count < 2 or count > 20 or count % 2 != 0:
        _reject()
    if len(walls) != count // 2:
        _reject()
    expected_pages = -(-scope // page_size)

    for index, sample in enumerate(samples):
        if type(sample) is not dict:
            _reject()
        if any(type(key) is not str for key in sample):
            _reject()
        if frozenset(sample) != _SAMPLE_KEYS:
            _reject()
        if type(sample["mode"]) is not str:
            _reject()
        if sample["mode"] != _PAIR_MODES[index % 2]:
            _reject()
        if type(sample["paged_rows"]) is not int or sample["paged_rows"] != scope:
            _reject()
        if type(sample["pages"]) is not int or sample["pages"] != expected_pages:
            _reject()
        for key in _TIME_KEYS:
            if not _is_time(sample[key]):
                _reject()

    for index, wall in enumerate(walls):
        if not _is_time(wall) or wall <= 0:
            _reject()
        first = samples[2 * index]
        second = samples[2 * index + 1]
        for sample, peer in ((first, second), (second, first)):
            if (
                sample["admission_and_queue_s"] + sample["execution_s"]
                > sample["first_page_s"] + _SLACK
            ):
                _reject()
            if sample["first_page_s"] > sample["end_to_end_s"] + _SLACK:
                _reject()
            if sample["end_to_end_s"] > wall + _SLACK:
                _reject()
            if (
                sample["paging_during_other_execution_s"]
                > sample["end_to_end_s"] - sample["first_page_s"] + _SLACK
            ):
                _reject()
            if sample["paging_during_other_execution_s"] > peer["execution_s"] + _SLACK:
                _reject()
        if first["execution_s"] + second["execution_s"] > wall + _SLACK:
            _reject()

    total_wall = 0
    for wall in walls:
        total_wall += wall

    try:
        queries_per_s = count / total_wall
        rows_per_s = queries_per_s * scope
    except (OverflowError, ZeroDivisionError):
        _reject()
    if not _is_result_number(queries_per_s) or not _is_result_number(rows_per_s):
        _reject()

    latency = {}
    for key in _LATENCY_KEYS:
        values = [sample[key] for sample in samples]
        p50 = statistics.median(values)
        p95 = statistics.quantiles(values, n=100, method="inclusive")[94]
        if not _is_result_number(p50) or not _is_result_number(p95):
            _reject()
        latency[key] = {"p50": p50, "p95": p95}

    overlap_observed = any(sample["paging_during_other_execution_s"] > 0 for sample in samples)

    return {
        "latency": latency,
        "verified_queries_per_s": queries_per_s,
        "verified_rows_per_s": rows_per_s,
        "overlap_observed": overlap_observed,
    }
