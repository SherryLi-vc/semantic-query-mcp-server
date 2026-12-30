"""Deterministic retrieval mode and candidate-budget guidance."""

_VALID_MODES = frozenset(("auto", "exhaustive", "hybrid"))


def _integer_in_range(name, value, minimum, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < minimum or (maximum is not None and value > maximum):
        upper = "" if maximum is None else f" and at most {maximum}"
        raise ValueError(f"{name} must be at least {minimum}{upper}")


def choose_search(
    mode,
    *,
    require_all,
    scope_size,
    limit,
    hybrid_available,
    call_budget,
):
    """Choose a search mode without model calls or budget-based truncation.

    Hybrid search always has recall risk, even when its candidate limit reaches scope.
    """
    if not isinstance(mode, str):
        raise TypeError("mode must be a string")
    if mode not in _VALID_MODES:
        raise ValueError("mode must be one of: auto, exhaustive, hybrid")
    if not isinstance(require_all, bool):
        raise TypeError("require_all must be a bool")
    if not isinstance(hybrid_available, bool):
        raise TypeError("hybrid_available must be a bool")
    _integer_in_range("scope_size", scope_size, 0, 10_000)
    _integer_in_range("limit", limit, 1, 1000)
    _integer_in_range("call_budget", call_budget, 0)

    forced_reason = "require_all" if require_all else "empty_scope" if scope_size == 0 else None
    if mode == "hybrid" and not hybrid_available and forced_reason is None:
        raise ValueError("hybrid search is unavailable")

    if forced_reason is not None:
        selected = "exhaustive"
        reason = forced_reason
    elif mode == "exhaustive":
        selected = "exhaustive"
        reason = "exhaustive_requested"
    elif mode == "hybrid":
        selected = "hybrid"
        reason = "hybrid_requested"
    elif hybrid_available and scope_size > limit and call_budget < scope_size:
        selected = "hybrid"
        reason = "auto_hybrid"
    else:
        selected = "exhaustive"
        reason = "auto_exhaustive"

    candidate_limit = scope_size if selected == "exhaustive" else min(limit, scope_size)
    return {
        "mode": selected,
        "candidate_limit": candidate_limit,
        "recall_risk": selected == "hybrid",
        "budget_shortfall": call_budget < candidate_limit,
        "reason": reason,
    }
