"""Single terminal receipt for a deterministically empty semantic scope."""

from .engine import run_page
from .call_accounting import validate_accounting
from .gates import Scan
from .route_control import page_limits
from .runtime_source import RUNTIME_SOURCE_SHA256
from .scope_proof import digest

VERSION = "semantic-query-empty-1"


def receipt(records, snapshot, plan, request, budget, proof):
    validate_accounting(budget)
    decision, reason = page_limits(request, 0, 0, 0, 0)
    if (
        reason is not None
        or decision["mode"] != "exhaustive"
        or plan["search_mode"] != "exhaustive"
    ):
        raise ValueError("invalid empty scope route")
    scan = Scan(records, snapshot, plan)
    if scan.scope:
        raise ValueError("scope is not empty")
    # An empty record selection must never reach the inference callback.
    page = run_page(records, plan, None)
    if page["results"] or page["total"]:
        raise ValueError("inconsistent empty selection")
    page.update(scan.accept(records, page, 1))
    page["gates"].update(G4="NOT_EVALUATED", G5="NOT_EVALUATED")
    page.update(
        query=plan,
        plan_hash=None,
        scope_total=0,
        route_request=request,
        decision=decision,
        budget=budget,
        persistent=False,
        audit_version=VERSION,
        runtime_source_sha256=RUNTIME_SOURCE_SHA256,
    )
    if proof is not None:
        page["scope_proof"] = proof
    page["audit_tail"] = digest([VERSION, page])
    return page
