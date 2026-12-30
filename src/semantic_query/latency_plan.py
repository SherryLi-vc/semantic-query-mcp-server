def project_capacity(available_calls, review, target_ms=None, estimate_ms=None):
    """Return deterministic per-record call and latency capacity projections."""
    if type(available_calls) is not int or available_calls < 0:
        raise ValueError("available_calls must be a nonnegative integer")
    if type(review) is not bool:
        raise ValueError("review must be a boolean")
    if (target_ms is None) != (estimate_ms is None):
        raise ValueError("target_ms and estimate_ms must be supplied together")

    latency_capacity = None
    if target_ms is not None:
        for value in (target_ms, estimate_ms):
            if type(value) is not int or not 1 <= value <= 86400000:
                raise ValueError("latency values must be integers from 1 to 86400000")
        calls_per_record = 2 if review else 1
        latency_capacity = target_ms // (estimate_ms * calls_per_record)
    else:
        calls_per_record = 2 if review else 1

    call_capacity = available_calls // calls_per_record
    if latency_capacity is None:
        effective_capacity = call_capacity
        limiting_reason = "CALL_BUDGET"
    else:
        effective_capacity = min(call_capacity, latency_capacity)
        limiting_reason = (
            "LATENCY_TARGET"
            if latency_capacity < call_capacity
            else "CALL_BUDGET"
        )

    return {
        "calls_per_record": calls_per_record,
        "call_capacity": call_capacity,
        "latency_capacity": latency_capacity,
        "effective_capacity": effective_capacity,
        "limiting_reason": limiting_reason,
    }
