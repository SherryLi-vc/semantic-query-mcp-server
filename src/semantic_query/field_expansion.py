"""One-way expansion of a fixed query on the same authorized index."""

from .dataset_profile import check
from .expansion_delta import expansion_delta
from .expansion_limits import validate_limits
from .rank_boundary import rank_boundary
from .scope_proof import digest


def contract(request):
    check(type(request["plan"]) in (dict, str))
    mode = request.get("mode", "complete")
    check(mode in ("fast", "complete"))
    if mode == "fast":
        validate_limits([request["limit"]])
    else:
        check("limit" not in request)
    return digest({k: v for k, v in request.items() if k not in ("mode", "limit")})


def take(previous, request, binding):
    # Called under the service lock. A failed continuation cannot spend again.
    window = previous.get("_window")
    check(window and window["binding"] == binding)
    if request.get("mode") == "fast":
        validate_limits([window["limit"], request["limit"]])
    return previous.pop("_window")


def outcomes(result):
    return {
        r["id"]: (r["status"] or r["execution"]) if r["candidate"] else None
        for r in result["results"]
    }


def finish(request, result, binding, prior, remaining):
    rows = result["results"]
    ranking = digest(
        [[r["id"], r["revision"], r["score"], r["temporal"]] for r in rows]
    )
    plan_pin = digest(result["planning"]["plan"]) if "planning" in result else None
    if prior is not None:
        check(prior["plan_sha256"] == plan_pin)
        check(prior["ranking"] == ranking)
        for r in rows:
            if r["id"] in prior["verified"]:
                check(prior["verified"][r["id"]] == digest(r))
    current = outcomes(result)
    check(len(current) == len(rows) == result["scope"])
    counts = expansion_delta(prior["outcomes"] if prior else None, current)
    remaining -= result["judgment_attempts"]
    check(remaining >= 0)
    boundary = None
    if result["mode"] == "fast":
        limit = request["limit"]
        boundary = (
            rank_boundary(rows, limit=limit)
            if rows
            else {"eligible": 0, "selected": 0, "tied_in": 0, "tied_out": 0}
        )
        result["_window"] = {
            "binding": binding,
            "plan_sha256": plan_pin,
            "ranking": ranking,
            "limit": limit,
            "remaining": remaining,
            "outcomes": current,
            "verified": {
                r["id"]: digest(r) for r in rows if r["execution"] == "SUCCESS"
            },
        }
    else:
        check(not counts["remaining"])
    result["expansion"] = {**counts, "boundary": boundary, "attempts_left": remaining}
