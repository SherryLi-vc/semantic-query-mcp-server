"""Check saved reviewer labels and expose conservative, separate decision sets."""

from dataclasses import asdict
from .review_audit import validate_review
from .review_partition import reviewed_outcomes
from .review_summary import summarize_reviews


def apply_reviews(scan, page, reviewer, support):
    if not isinstance(support, dict) or support.get("model") != reviewer:
        raise ValueError("review model changed")
    records = support.get("records")
    if not isinstance(records, dict) or set(records) != {
        r["record_id"] for r in page["results"]
    }:
        raise ValueError("review and page IDs differ")
    states = scan.review_states.copy()
    for result in page["results"]:
        rid = result["record_id"]
        item = records[rid]
        if rid in states:
            raise ValueError("repeated review")
        validate_review(result, scan.plan, item, reviewer)
        states[rid] = {k: item[k] for k in ("status", "execution_status") if k in item}
    summary = asdict(summarize_reviews(scan.scope, states))
    decision = reviewed_outcomes(scan.outcomes, states)
    scan.review_states = states
    return dict(
        model=reviewer,
        records=records,
        review_required_ids=sorted(
            k for k, v in records.items() if v["status"] == "REVIEW_REQUIRED"
        ),
        cumulative=summary,
        decisions=decision,
    )
