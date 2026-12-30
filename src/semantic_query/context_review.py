"""Read-only supplemental log judgments. Never mutate a scan or promote a result."""

import json
import re
from hashlib import sha256
from dataclasses import asdict

from .adapters.lotus_adapter import sem_map, FORMAT, SYSTEM
from .context_scope import context_ids
from .gates import fingerprint
from .judgment import adjudicate
from .model_io import _decode_evidence, _object_without_duplicates, _reject_constant
from .model_egress import guard_text
from .review_audit import validate_review
from .reviewer import support_for
from .schemas import validate_query
from .planner import semantic_plan

VERSION = "direct-log-1"
POLICY = (
    SYSTEM
    + """
The record contains an anchor and direct context entries. Return the anchor id as record_id.
Judge only the anchor event. A shared request or nearby time does not prove causation.
Require explicit support for causal claims. For each MATCH or CONFLICT cite BOTH the anchor
and at least one context entry, each with its own source_id and verbatim quote.
If the relationship or attribution is unclear return UNKNOWN."""
)
GROUPS = ("required_constraints", "optional_constraints", "exclusion_constraints")
# Only the first two structured fields count. No keys from messages or stack traces.
HEADER = re.compile(
    r"^\[?\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)\]?[ \t]+(\S+)[ \t]+(\S+)(?=[ \t\r\n]|$)"
)


def structured(row):
    match = HEADER.match(row.text)
    return bool(
        match
        and set(match.groups())
        == {
            f"{k}={row.metadata[k]}"
            for k in ("trace_id", "request_id")
            if k in row.metadata
        }
        and len(row.metadata) == 2
        and len(set(match.groups())) == 2
    )


def collect(rows, snapshot, anchor, window):
    if fingerprint(rows) != snapshot:
        raise ValueError("snapshot drift")
    by_id = {r.id: r for r in rows}
    if anchor not in by_id:
        raise ValueError("unknown anchor")
    original = by_id[anchor]
    ids = context_ids(rows, anchor, window)
    if not original.source.lower().endswith(".log") or not structured(original):
        ids = []
    ids = [i for i in ids if structured(by_id[i])]
    sources = {i: by_id[i].text for i in [anchor, *ids[:20]]}
    return dict(
        snapshot_sha256=snapshot,
        record_id=anchor,
        window_seconds=window,
        relationship="DIRECT_REQUEST_ONLY",
        total=len(ids),
        truncated=len(ids) > 20,
        records=[asdict(by_id[i]) for i in ids[:20]],
        source_sha256={i: sha256(t.encode()).hexdigest() for i, t in sources.items()},
    ), sources


def decode(raw, anchor, sources, plan):
    if not isinstance(raw, str):
        raise ValueError("invalid response")
    obj = json.loads(
        raw,
        object_pairs_hook=_object_without_duplicates,
        parse_constant=_reject_constant,
    )
    if (
        type(obj) != dict
        or set(obj) != {"record_id", "judgments"}
        or obj["record_id"] != anchor
        or type(obj["judgments"]) != list
    ):
        raise ValueError("invalid envelope")
    for item in obj["judgments"]:
        if type(item) != dict or type(item.get("evidence")) != list:
            raise ValueError("invalid judgment")
        checked = []
        for ev in item["evidence"]:
            sid = ev.get("source_id") if type(ev) == dict else None
            if not isinstance(sid, str) or sid not in sources:
                raise ValueError("outside context")
            checked.append(_decode_evidence(ev, "context", sid, sources[sid]))
        cited = {e["source_id"] for e in checked}
        if item.get("status") != "UNKNOWN" and (anchor not in cited or len(cited) < 2):
            raise ValueError("incomplete attribution")
        item["evidence"] = checked
    return adjudicate(
        anchor,
        plan["logical_expression"],
        [c["id"] for c in plan["exclusion_constraints"]],
        [c["id"] for k in GROUPS for c in plan[k]],
        obj["judgments"],
        sources,
    )


def review(rows, snapshot, anchor, window, query, budget, factory, *, reviewer_id=None):
    report, sources = collect(rows, snapshot, anchor, window)
    if reviewer_id is not None and (
        not isinstance(reviewer_id, str) or not reviewer_id.strip() or query is None
    ):
        raise ValueError("supply an approved reviewer and explicit plan")
    if query is None:
        return report
    plan = semantic_plan(validate_query(query))
    if plan["metadata_filters"] or plan["query_variants"]:
        raise ValueError("use a scoped dataset and a predicate-only plan")
    report.update(
        query=plan,
        prompt_version=VERSION,
        review_status="REVIEW_REQUIRED",
        judgment=None,
        execution_status="NOT_EVALUATED",
    )
    if not report["total"] or report["truncated"]:
        return report
    conditions = [item for k in GROUPS for item in plan[k]]
    doc = json.dumps(
        dict(
            id=anchor,
            text=sources[anchor],
            context=[dict(id=i, text=t) for i, t in sources.items() if i != anchor],
        ),
        ensure_ascii=False,
    )
    instruction = FORMAT + json.dumps(conditions, ensure_ascii=False)
    for text in [
        *sources,
        *sources.values(),
        doc,
        instruction,
        *(v for c in conditions for v in c.values()),
    ]:
        guard_text(text)
    with budget.reserve(2 if reviewer_id else 1) as ticket:
        model = factory()
        model.ticket = ticket
        report["model"] = model.model
        if reviewer_id:
            if reviewer_id.strip().casefold() == model.model.strip().casefold():
                raise ValueError("distinct reviewer required")
            reviewer = factory()
            if reviewer is model:
                raise ValueError("distinct reviewer instance required")
            reviewer.model = reviewer_id.strip()
            reviewer.ticket = ticket
            report.update(reviewer=reviewer.model, support={"status": "NOT_EVALUATED"})
        try:
            (raw,) = sem_map(
                [{"text": doc}], model, instruction, system_prompt=POLICY
            ).outputs
            report["judgment"] = decode(raw, anchor, sources, plan)
            report["execution_status"] = "SUCCESS"
        except Exception:
            report["execution_status"] = "ERROR"
        if reviewer_id and report["execution_status"] == "SUCCESS":
            primary = dict(report["judgment"], judgment_model=model.model)
            try:
                report["support"] = support_for(primary, plan, reviewer)
            except Exception:
                report["support"] = {
                    "status": "REVIEW_REQUIRED",
                    "execution_status": "ERROR",
                }
    report["budget"] = budget.snapshot()
    return report


def verify_advisory(rows, snapshot, anchor, window, query, report, *, reviewer_id=None):
    """Recompute source membership, quotes and logic. No claim about semantic support."""
    original, sources = collect(rows, snapshot, anchor, window)
    plan = semantic_plan(validate_query(query))
    if (
        plan["metadata_filters"]
        or plan["query_variants"]
        or not original["total"]
        or original["truncated"]
    ):
        raise ValueError("not eligible")
    if not isinstance(report, dict) or not isinstance(report.get("judgment"), dict):
        raise ValueError("no completed judgment")
    judgment = report["judgment"]
    raw = json.dumps(
        dict(record_id=anchor, judgments=judgment.get("constraint_judgments")),
        allow_nan=False,
    )
    expected = decode(raw, anchor, sources, plan)
    original.update(
        query=plan,
        prompt_version=VERSION,
        review_status="REVIEW_REQUIRED",
        execution_status="SUCCESS",
        judgment=expected,
    )
    if reviewer_id is not None:
        validate_review(
            dict(expected, judgment_model=report.get("model")),
            plan,
            report.get("support"),
            reviewer_id,
        )
        original.update(reviewer=reviewer_id, support=report["support"])
    # Model identity and billing require separate runtime receipts.
    checked = {k: v for k, v in report.items() if k not in ("model", "budget")}
    if json.dumps(checked, sort_keys=True, allow_nan=False) != json.dumps(
        original, sort_keys=True, allow_nan=False
    ):
        raise ValueError("inconsistent context review")
