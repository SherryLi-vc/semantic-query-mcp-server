"""Replayable routing decisions. The target applies to projected inference time per page."""

import json, re
from .latency_plan import project_capacity
from .route_receipt import validate_route_request
from .retrieval_policy import choose_search


def estimate_for(target_ms, configured):
    if target_ms is None:
        return None
    if not configured or not re.fullmatch(r"[1-9][0-9]{0,7}", configured):
        raise ValueError("latency target requires SQ_CALL_ESTIMATE_MS")
    estimate = int(configured)
    project_capacity(0, False, target_ms, estimate)
    return estimate


def choose(request, count):
    validate_route_request(request)
    capacities = project_capacity(
        request["available_calls"],
        request["review"],
        request["target_ms"],
        request["estimate_ms"],
    )
    decision = choose_search(
        request["requested_mode"],
        require_all=request["require_all"],
        scope_size=count,
        limit=request["candidate_limit"],
        hybrid_available=request["hybrid_available"],
        call_budget=capacities["effective_capacity"],
    )
    return decision, capacities


def page_limits(request, count, total, offset, extra):
    decision, capacity = choose(request, count)
    if (
        type(total) is not int
        or type(offset) is not int
        or not 0 <= offset <= total <= count
        or type(extra) is not int
        or extra < 0
    ):
        raise ValueError("invalid routing scope")
    if decision["mode"] == "exhaustive":
        if total != count or extra:
            raise ValueError("invalid full scan scope")
    else:
        decision["candidate_limit"] = min(count, request["candidate_limit"] + extra)
        if total > decision["candidate_limit"]:
            raise ValueError("excess candidates")
    remaining = total - offset
    target = capacity["latency_capacity"]
    requested = min(remaining, request["requested_page_size"])
    limit = min(requested, capacity["effective_capacity"])
    decision.update(
        budget_shortfall=remaining > capacity["call_capacity"],
        latency_shortfall=target is not None and remaining > target,
        remaining=remaining,
        page_capacity=limit,
    )
    reason = capacity["limiting_reason"] if limit < requested else None
    return decision, reason


def verify_page_route(page, count):
    req = page.get("route_request")
    validate_route_request(req)
    route = page.get("retrieval", {})
    if type(route) is not dict:
        raise ValueError("invalid route")
    option = route.get("lexical_recall", {})
    if type(option) is not dict:
        raise ValueError("invalid lexical options")
    decision, reason = page_limits(
        req, count, page["total"], page["offset"], option.get("max_extra", 0)
    )
    if (
        page["mode"] != decision["mode"]
        or req["review"] != isinstance(page.get("support"), dict)
        or (
            page["mode"] == "hybrid"
            and route.get("candidate_limit") != req["candidate_limit"]
        )
        or json.dumps(page.get("decision"), sort_keys=True, allow_nan=False)
        != json.dumps(decision, sort_keys=True)
        or len(page["results"]) != decision["page_capacity"]
        or page.get("reason") != reason
    ):
        raise ValueError("routing decision mismatch")
