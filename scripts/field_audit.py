"""Offline field evaluation. Freeze an export first, then score separately pinned labels."""

import argparse
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from src.semantic_query.candidate_gaps import fast_gaps
from src.semantic_query.dataset_profile import check, decode, same_snapshot
from src.semantic_query.event_columns import bind_events
from src.semantic_query.evidence import validate_evidence
from src.semantic_query.review_usage import verify_usage
from src.semantic_query.field_claims import validate_claims
from src.semantic_query.field_coverage import audit_scope
from src.semantic_query.field_lineage import group_proofs
from src.semantic_query.field_pipeline import approved_status, assess, stage_key
from src.semantic_query.field_plan import validate_plan
from src.semantic_query.field_recall import check_receipt
from src.semantic_query.field_review import inspect_record
from src.semantic_query.field_routes import span, verify_export
from src.semantic_query.field_scores import score_labels
from src.semantic_query.field_search import (
    DEFAULT_LANES,
    DEFAULT_LIMIT,
    common_subject,
    form,
    matches,
    project_scope,
    request_hash,
    truth,
    verify_binding,
)
from src.semantic_query.field_store import review_schema, scope_digest
from src.semantic_query.field_timeline import verify_timeline
from src.semantic_query.predicate_scope import restricted_predicates
from src.semantic_query.ranking_proof import check_ranking
from src.semantic_query.review_reasons import expected_reasons
from src.semantic_query.scope_proof import digest
from src.semantic_query.vector_proof import check_vectors

from .offline_guard import guard


def check_quotes(row, version, provenance, *, dataset=None, predicates=None):
    hits = row["evidence"]
    labels = row["labels"]
    check(type(labels) is dict)
    groups = group_proofs(
        hits, rid=row["id"], revision=row["revision"], version=version, dataset=dataset
    )
    if predicates is not None:
        check(labels.keys() <= predicates.keys() and groups.keys() <= predicates.keys())
        if row["execution"] == "SUCCESS":
            check(labels.keys() == predicates.keys())
    for key, indexes in groups.items():
        items = [hits[i] for i in indexes]
        first = items[0]
        field = first["field"]
        review = first["review"]
        if predicates is not None:
            check(predicates[key]["field"] == field)
            if "subject" in predicates[key]:
                check(
                    all(
                        e["subject"] == predicates[key]["subject"]
                        for e in items
                        if "subject" in e
                    )
                )
        check(review == "PENDING" or key in labels)
        spans = [
            {"source_id": field, **{k: e[k] for k in ("quote", "start", "end")}}
            for e in items
        ]
        validate_evidence(
            labels.get(key, "UNKNOWN"), spans, {field: row["original"][field]}
        )
        if review == "APPROVED":
            names = {e["name"] for e in items}
            values = {e["value"] for e in items}
            check(len(names) == len(values) == 1)
            if predicates is not None:
                pred = predicates[key]
                check(names == {pred.get("name")} and values == {pred.get("value")})
                if "subject" in pred:
                    check(all(e["subject"] == pred["subject"] for e in items))
            claims = [
                {
                    k: e[k]
                    for k in (
                        "field",
                        "name",
                        "value",
                        "state",
                        "subject",
                        "quote",
                        "start",
                        "end",
                    )
                }
                for e in items
            ]
            validate_claims(
                claims,
                field=field,
                text=row["original"][field],
                offset=0,
                allowed=list(names),
            )
            check(approved_status(items) == labels[key])
        if review == "OFFLINE_REVIEW":
            check(
                provenance is not None
                and first["reviewer"] == provenance["reviewer"]
                and first["review_sha256"] == provenance["review_sha256"]
            )
    for key, status in labels.items():
        check(
            status == "UNKNOWN"
            or (
                status in ("MATCH", "CONFLICT")
                and key in groups
                and hits[groups[key][0]]["review"] != "PENDING"
            )
        )


def checked_plan(plan):
    check(
        type(plan) is dict
        and type(plan["predicates"]) is list
        and 1 <= len(plan["predicates"]) <= 32
    )
    fields = {}
    for pred in plan["predicates"]:
        names = fields.setdefault(pred["field"], [])
        if "name" in pred and pred["name"] not in names:
            names.append(pred["name"])
    return validate_plan(plan, fields)


def verify_sources(export, profile, request=None):
    """Check the returned source projection against the configured single scope."""
    originals = []
    names = set(profile.names)
    scope = None
    for row in export["results"]:
        original = row["original"]
        check(type(original) is dict and set(original) == names)
        owner = original[profile.scope]
        check(type(owner) is str and owner and owner.strip() == owner)
        if scope is None:
            scope = owner
        check(
            owner == scope
            and original[profile.key] == row["id"]
            and type(original[profile.revision]) is int
            and type(row["revision"]) is int
            and original[profile.revision] == row["revision"] > 0
            and original[profile.withdrawn] is False
        )
        originals.append(original)
    verify_timeline(export, profile=profile, request=request)
    return originals


def verify_proofs(export, plan=None, dataset=None, *, profile=None):
    """Recompute row decisions and review reasons independently of the producer."""
    predicates = None
    if plan is not None:
        plan = checked_plan(plan)
        predicates = {p["id"]: p for p in plan["predicates"]}
        conditions = {k: (v["field"], v.get("subject")) for k, v in predicates.items()}
        clock = (
            profile.temporal.model_dump()
            if profile and profile.temporal
            else export.get("timeline", {}).get("clock")
        )
        columns = export.get("event_binding", {}).get("columns")
    for row in export["results"]:
        evidence = row["evidence"]
        if dataset is None and evidence:
            dataset = evidence[0]["source_id"]
        check_quotes(
            row,
            export["index_version"],
            export.get("offline_review"),
            dataset=dataset,
            predicates=predicates,
        )
        if plan is None:
            continue
        review = row["review"]
        labels = row["labels"]
        check(type(review) is list and all(type(k) is str for k in review))
        success = row["execution"] == "SUCCESS"
        if not success:
            # Index failures or skipped rows carry no predicate decisions.
            if not (labels or evidence or review):
                continue
            check(
                row["candidate"]
                and row["execution"] in ("PENDING", "ERROR")
                and labels.keys() < predicates.keys()
            )
        events = bind_events(columns, row["original"]) if columns else None
        subject = row["original"][clock["subject"]] if clock else None
        blocked = restricted_predicates(conditions, subject, events)
        check(all(labels.get(k) == "UNKNOWN" for k in blocked))
        check(all(hit["predicate"] not in blocked for hit in evidence))
        missing = {k for k, reason in blocked.items() if reason == "MISSING_EVENT"}
        ambiguity = None
        required = False
        if success:
            expected = truth(plan["expression"], labels)
            if expected == "MATCH" and not common_subject(plan, labels, evidence):
                ambiguity = "AMBIGUOUS_SUBJECT"
                expected = "UNKNOWN"
            if (
                expected == "MATCH"
                and events is not None
                and not common_subject(plan, labels, evidence, events)
            ):
                ambiguity = "AMBIGUOUS_EVENT"
                expected = "UNKNOWN"
            # Only snapshot verification can authenticate a stale amendment.
            required = review.count("REVIEW_REQUIRED") > int(
                labels.get("REVIEW_REQUIRED") == "UNKNOWN"
            )
            if required:
                expected = "UNKNOWN"
            check(row["status"] == expected)
        # Missing decisions have a review reason but never contribute a truth value.
        unresolved = {k: labels.get(k, "UNKNOWN") for k in predicates}
        check(
            review
            == expected_reasons(
                list(predicates), unresolved, missing, ambiguity, required
            )
        )


def verify_claim_paths(result, store, row, predicates, edits, stale, stages, attribute, lag):
    """Rebuild attribute paths before selection, pending evidence after selection."""
    p = store.p
    rid = result["id"]
    if (lag and result["execution"] != "SUCCESS" and not result["routes"]
            and not result["labels"] and not result["evidence"]):
        # An unavailable row has no stage payload to attest.
        return
    routes = []
    traces = {}
    pending = []
    events = bind_events(p.event_keys, row) if p.event_keys else None
    temporal = p.temporal
    subject = row[temporal.subject] if temporal else None
    proposals = {}
    for pred in predicates:
        field, key = pred["field"], pred["id"]
        if not pred.get("name"):
            continue
        approved = edits.get((rid, field))
        needs_pending = (
            result["candidate"] and approved is None
            and (key not in result["labels"] or rid in stale)
            and (events is None or events[field] is not None)
            and (subject is None or pred.get("subject", subject) == subject)
        )
        if not (attribute or needs_pending):
            continue
        if approved is None:
            if field not in proposals:
                proposals[field] = (
                    inspect_record(store, row, field, 0, stages[field])["proposals"]
                    if field in stages else []
                )
            claims = proposals[field]
        else:
            claims = [dict(item, review="APPROVED") for item in approved]
        hits = assess(p, row, pred, claims)[1]
        if hits and attribute:
            routes.append([key, field, "attribute"])
            if "route_evidence" in result:
                locations = dict.fromkeys((h["start"], h["end"]) for h in hits)
                traces[key] = [
                    span(row[field], a, b, p.fields[field].chunk) for a, b in locations
                ]
        if needs_pending:
            for hit in hits:
                if subject is not None and hit["subject"] != subject:
                    continue
                item = dict(hit, predicate=key, revision=row[p.revision],
                            source_id=p.dataset, record_id=rid, index_version=p.index_version)
                if events is not None:
                    item["event_id"] = events[field]
                if temporal:
                    item["time"] = {
                        k: row[getattr(temporal, k)] for k in ("occurred", "recorded", "until")
                    }
                pending.append(item)
    check(routes == [r for r in result["routes"] if r[2] == "attribute"])
    check(digest(traces) == digest({
        t["predicate"]: t["spans"] for t in result.get("route_evidence", [])
        if t["lane"] == "attribute"
    }))
    check(digest(pending) == digest([h for h in result["evidence"] if h["review"] == "PENDING"]))


def verify_amendments(export, store, plan, rows, states, lanes):
    """Check manual decisions against the current sealed edits, never the export alone."""
    p = store.p
    predicates = plan["predicates"]
    fields = {pred["field"] for pred in predicates}
    schemas = {f: review_schema(p, f) for f in fields}
    stages = {f: stage_key(p, f, "extract") for f in fields if "extract" in p.fields[f].stages}
    edits = {}
    stale = set()
    corrupt = set()
    for edit in store.db.execute("select * from edits"):
        rid, field = edit["id"], edit["field"]
        if rid not in rows or field not in fields:
            continue
        try:
            claims = store.read_amendment(edit, rows[rid], schemas[field])
        except (ValueError, TypeError, RecursionError):
            corrupt.add(rid)
            continue
        if claims is None:
            stale.add(rid)
        else:
            edits[rid, field] = claims
    for result in export["results"]:
        rid = result["id"]
        row = rows[rid]
        labels = result["labels"]
        success = result["execution"] == "SUCCESS"
        if rid in corrupt:
            check(
                result["execution"] == "ERROR" and not result["evidence"] and not labels
            )
            continue
        verify_claim_paths(result, store, row, predicates, edits, stale, stages,
                           "attribute" in lanes, export["lag"])
        if success:
            # A predicate can itself be named REVIEW_REQUIRED.
            required = rid in stale or states.get(rid) == "REVIEW_REQUIRED"
            check(
                result["review"].count("REVIEW_REQUIRED")
                == int(required) + int(labels.get("REVIEW_REQUIRED") == "UNKNOWN")
            )
        observed = {}
        for hit in result["evidence"]:
            observed.setdefault(hit["predicate"], []).append(hit)
        events = bind_events(p.event_keys, row) if p.event_keys else None
        subject = row[p.temporal.subject] if p.temporal else None
        for pred in predicates:
            field, key = pred["field"], pred["id"]
            hits = observed.get(key, [])
            claims = edits.get((rid, field))
            if claims is None or not pred.get("name"):
                check(not any(h["review"] == "APPROVED" for h in hits))
                if rid in stale and key in labels:
                    check(
                        labels[key] == "UNKNOWN"
                        and all(h["review"] == "PENDING" for h in hits)
                    )
                continue
            if not success and key not in labels:
                check(not hits)
                continue
            if (
                events is not None
                and events[field] is None
                or subject is not None
                and pred.get("subject", subject) != subject
            ):
                check(labels[key] == "UNKNOWN" and not hits)
                continue
            if subject is not None:
                claims = [c for c in claims if c["subject"] == subject]
            approved = [
                dict(
                    c,
                    review="APPROVED",
                    model="manual",
                    review_revision=row[p.revision],
                    revision=row[p.revision],
                    predicate=key,
                    source_id=p.dataset,
                    record_id=rid,
                    index_version=p.index_version,
                )
                for c in claims
            ]
            label, expected = assess(p, row, pred, approved)
            for hit in expected:
                if events is not None:
                    hit["event_id"] = events[field]
                if p.temporal:
                    hit["time"] = {
                        k: row[getattr(p.temporal, k)]
                        for k in ("occurred", "recorded", "until")
                    }
            check(labels[key] == label and digest(hits) == digest(expected))


def verify_snapshot(export, store, request):
    with store.read_window():
        _verify_snapshot(export, store, request)


def _verify_snapshot(export, store, request):
    """Re-enumerate the trusted live snapshot without retrieval or model calls."""
    p = store.p
    stamps = []
    live, snap, _, _ = store.current(on_image=stamps.append)
    check(
        export["snapshot"] == snap
        and store.meta("active") == export["index_version"] == p.index_version
    )
    version = store.db.execute(
        "select config,snap,verified from versions where v=?", (p.index_version,)
    ).fetchone()
    check(
        version is not None
        and digest(decode(version["config"])) == digest(p.model_dump())
    )
    if p.recall_sha256:
        check_receipt(store, snap)
    if export["lag"] is False:
        check(
            version["snap"] == version["verified"] == snap and store.completed_job(snap)
        )
    filters = request.get("filters")
    view = request.get("time_view")
    expected, states = project_scope(
        p, live, form(p, [] if filters is None else filters), view
    )
    check(
        len(expected) == len(export["results"])
        and expected.keys() == {r["id"] for r in export["results"]}
    )
    for row in export["results"]:
        rid = row["id"]
        check(
            digest(expected[rid]) == digest(row["original"])
            and states.get(rid) == row["temporal"]
        )
    verify_query_hash(export, p, request, store.scope)
    verify_amendments(export, store, resolved_plan(export, request), expected, states,
                      request.get("lanes") or DEFAULT_LANES)
    check(same_snapshot(store.root, p, store.principal, snap, stamps))


def resolved_plan(export, request):
    """Validate the intent envelope without calling or trusting the planner."""
    if request is not None:
        check(type(request["plan"]) in (dict, str))
        check(("planning" in export) == (type(request["plan"]) is str))
    if "planning" not in export:
        return request["plan"] if request is not None else None
    receipt = export["planning"]
    check(
        type(receipt) is dict
        and set(receipt) == {"schema", "request_sha256", "execution_sha256", "plan"}
    )
    check(
        receipt["schema"] == "field-intent-v1"
        and digest(receipt) == export["query_sha256"]
    )
    for key in ("request_sha256", "execution_sha256"):
        check(type(receipt[key]) is str and re.fullmatch("[a-f0-9]{64}", receipt[key]))
    if request is not None:
        if "expand_from" in request:
            parent = request["expand_from"]
            check((parent is None and request.get("mode") == "fast")
                  or (type(parent) is str and re.fullmatch("[0-9a-f]{40}", parent)))
        check(
            ("expand_from" in request) == ("expansion" in export)
            and digest(request) == receipt["request_sha256"]
        )
    return checked_plan(receipt["plan"])


def verify_query_hash(export, p, request, scope):
    filters = request.get("filters")
    view = request.get("time_view")
    plan = validate_plan(
        resolved_plan(export, request), {k: c.attributes for k, c in p.fields.items()}
    )
    execution = (
        export["planning"]["execution_sha256"]
        if "planning" in export
        else export["query_sha256"]
    )
    lanes = request.get("lanes")
    if lanes is None:
        lanes = list(DEFAULT_LANES)
    check(
        execution
        == request_hash(
            scope,
            p,
            plan,
            filters,
            request.get("mode", "complete"),
            request.get("limit", DEFAULT_LIMIT),
            view,
            lanes,
            request.get("trace_routes", False),
            request.get("timeline", False),
            export.get("route_widths", {}),
            export.get("embed_contexts", {}),
        )
    )


def page_guard(first, profile, request, expected_principal=None):
    """Bind visible rows to a structured request without claiming whole-source coverage."""
    check(first["index_version"] == profile.index_version)
    owner = expected_principal
    if owner is None and first["results"]:
        owner = first["results"][0]["original"][profile.scope]
    if owner is not None:
        check(type(owner) is str and owner and owner == owner.strip())
        verify_query_hash(first, profile, request, scope_digest(profile, owner))
    filters = request.get("filters")
    conditions = form(profile, [] if filters is None else filters)
    if profile.temporal:
        # A filtered timeline may hide the target of a replacement link.
        conditions = [c for c in conditions if c[0] != profile.temporal.replaces]
    else:
        check(request.get("time_view") is None)

    def validate(rows):
        for item in rows:
            row = item["original"]
            check(
                owner is not None
                and row[profile.scope] == owner
                and matches(row, conditions)
            )

    return validate


def verify_retrieval(export, plan, profile, request):
    """Bind lane membership, vector intersections and ordered candidate prefix."""
    limit = None
    lanes = set(DEFAULT_LANES)
    if request is not None:
        check(request.get("mode", "complete") == export["mode"])
        check(request.get("trace_routes", False) is ("route_widths" in export))
        check(request.get("timeline", False) is ("timeline" in export))
        limit = request.get("limit", DEFAULT_LIMIT)
        if request.get("lanes") is not None:
            check(
                type(request["lanes"]) is list
                and request["lanes"]
                and set(request["lanes"]) <= lanes
                and len(set(request["lanes"])) == len(request["lanes"])
            )
            lanes = set(request["lanes"])
    fields = None
    expected = None
    if plan is not None:
        fields = {
            pred["id"]: pred["field"] for pred in checked_plan(plan)["predicates"]
        }
        if profile is not None and request is not None:
            expected = {
                k: f
                for k, f in fields.items()
                if "embed" in lanes and "embed" in profile.fields[f].stages
            }
    ranks = []
    vectors = []
    for row in export["results"]:
        routes = row["routes"]
        check(type(routes) is list)
        ranks.append((row["id"], row["score"], bool(routes), row["candidate"]))
        record = []
        for route in routes:
            check(
                type(route) is list
                and len(route) == 3
                and all(type(x) is str and x for x in route)
            )
            pred, field, lane = route
            check(lane in lanes and (fields is None or fields.get(pred) == field))
            if lane == "embed":
                check(
                    type(row["original"].get(field)) is str
                    and row["original"][field].strip()
                )
                record.append((pred, field))
        if expected is not None and export["lag"] is False:
            required = {
                pid for pid, f in expected.items() if (row["original"][f] or "").strip()
            }
            check(required == {pid for pid, _ in record})
        vectors.append(record)
    check_ranking(
        ranks, mode=export["mode"], limit=limit, truncated=export["truncated"]
    )
    # Retain compatibility with historical exports that predate candidate_gaps.
    if "candidate_gaps" in export:
        check(export["mode"] == "fast")
        expected_gaps = fast_gaps(
            len(ranks), sum(r[2] for r in ranks), sum(r[3] for r in ranks)
        )
        check(digest(export["candidate_gaps"]) == digest(expected_gaps))
    check_vectors(
        vectors,
        counts=export["vector_counts"],
        scored=export["scored"],
        expected=expected,
    )


def freeze(
    export,
    *,
    plan=None,
    dataset=None,
    event_keys=None,
    request=None,
    profile=None,
    store=None,
    expected_principal=None,
):
    check(
        type(export) is dict and export["state"] == "DONE" and export["cursor"] is None
    )
    check(
        export["mode"] in ("complete", "fast") and export["release_authorized"] is False
    )
    for key in ("snapshot", "query_sha256", "coverage_sha256"):
        check(re.fullmatch("[a-f0-9]{64}", export[key]))
    rows = export["results"]
    check(
        type(rows) is list
        and type(export["scope"]) is int
        and len(rows) == export["scope"]
    )
    check(all(type(row["candidate"]) is bool for row in rows))
    if store is not None:
        check(request is not None and (profile is None or store.p == profile))
        profile = store.p
        check(expected_principal is None or expected_principal == store.principal)
        original_request = request
    if expected_principal is not None:
        check(
            profile is not None
            and request is not None
            and type(expected_principal) is str
        )
    if profile is not None:
        check(dataset is None or dataset == profile.dataset)
        dataset = profile.dataset
        if event_keys is None:
            event_keys = profile.event_keys
        verify_sources(export, profile, request)
        if store is None and request is not None:
            page_guard(export, profile, request, expected_principal)(rows)
    else:
        verify_timeline(export, request=request)
    resolved = resolved_plan(export, request)
    if resolved is not None:
        check(plan is None or plan == resolved)
        plan = resolved
        if request is not None and "planning" in export:
            request = dict(request, plan=resolved)
    verify_export(
        export, profile=profile, plan=plan if "route_widths" in export else None
    )
    verify_retrieval(export, plan, profile, request)
    if (
        profile is not None
        and request is not None
        and type(request["plan"]) is dict
        and "route_widths" in export
    ):
        from .route_replay import replay

        replay(export, profile, request)
    verify_binding(export, requested_plan=plan, expected_columns=event_keys)
    provenance = export.get("offline_review")
    if "offline_review" in export:
        check(
            type(provenance) is dict
            and set(provenance)
            == {"review_sha256", "retrieval_receipt_sha256", "reviewer", "decisions"}
        )
        check(
            type(provenance["reviewer"]) is str
            and provenance["reviewer"].strip()
            and len(provenance["reviewer"]) <= 128
        )
        check(type(provenance["decisions"]) is int and provenance["decisions"] >= 0)
        check(
            all(
                re.fullmatch("[a-f0-9]{64}", provenance[k])
                for k in ("review_sha256", "retrieval_receipt_sha256")
            )
        )
        check(export["complete"] is True and export["lag"] is False)
    verify_proofs(export, plan, dataset, profile=profile)
    check(all(type(export[k]) is int for k in ("judged", "unprocessed", "candidates")))
    items = [{k: r[k] for k in ("id", "execution", "status")} for r in rows]
    ids = [r["id"] for r in rows]
    candidates = [r["id"] for r in rows if r["candidate"]]
    coverage = audit_scope(ids, candidates, items)
    check(digest(coverage) == export["coverage_sha256"] == digest(export["coverage"]))
    check(export["mode"] != "complete" or len(candidates) == len(ids))
    check(
        export["complete"] is (export["mode"] == "complete" and coverage["full_scan"])
    )
    check(
        export["judged"] == len(coverage["evaluated_ids"])
        and export["candidates"] == len(candidates)
    )
    if "review_usage" in export:
        width = len(plan["predicates"]) if plan is not None else 32
        verify_usage(
            export["review_usage"], attempts=export["judgment_attempts"],
            capacity=len(candidates) * width,
        )
    outcomes = {r["id"]: r["status"] or r["execution"] for r in items}
    check(
        type(export["lag"]) is bool
        and export["recall_risk"] is (export["mode"] == "fast")
    )
    for key in ("candidate_coverage", "evaluation_coverage"):
        check(digest(export[key]) == digest(coverage[key]))
    counts = Counter(outcomes.values())
    check(
        digest(export["counts"])
        == digest(
            {
                k: counts[k]
                for k in ("MATCH", "CONFLICT", "UNKNOWN", "ERROR", "STALE", "PENDING")
            }
        )
    )
    check(export["unprocessed"] == counts["PENDING"] + counts["STALE"])
    if store is not None:
        verify_snapshot(export, store, original_request)
    return {
        **{
            k: export[k]
            for k in (
                "snapshot",
                "query_sha256",
                "index_version",
                "mode",
                "lag",
                "coverage_sha256",
            )
        },
        "export_sha256": digest(export),
        "candidates": sorted(candidates),
        "outcomes": outcomes,
    }


def score(receipt, labels, receipt_pin, label_pin):
    check(digest(receipt) == receipt_pin and digest(labels) == label_pin)
    check(
        type(receipt) is dict
        and type(labels) is dict
        and type(receipt["outcomes"]) is dict
    )
    rows = [
        {
            "id": rid,
            "execution": "SUCCESS"
            if status in ("MATCH", "CONFLICT", "UNKNOWN")
            else status,
            "status": status if status in ("MATCH", "CONFLICT", "UNKNOWN") else None,
        }
        for rid, status in receipt["outcomes"].items()
    ]
    coverage = audit_scope(list(receipt["outcomes"]), receipt["candidates"], rows)
    check(digest(coverage) == receipt["coverage_sha256"])
    check(set(labels) == {"snapshot", "query_sha256", "gold"})
    check(all(labels[k] == receipt[k] for k in ("snapshot", "query_sha256")))
    return {
        "release_authorized": False,
        "independence_verified": False,
        "receipt_sha256": receipt_pin,
        "labels_sha256": label_pin,
        "lag": receipt["lag"],
        "metrics": score_labels(
            labels["gold"], receipt["outcomes"], receipt["candidates"]
        ),
    }


def _annotations(export):
    labels, spans = {}, {}
    for row in export["results"]:
        rid = row["id"]
        labels[rid] = row["labels"]
        positions = {key: set() for key in labels[rid]}
        for hit in row["evidence"]:
            if hit["review"] != "PENDING":
                positions[hit["predicate"]].add(
                    (hit["field"], hit["start"], hit["end"])
                )
        spans[rid] = {key: sorted(value) for key, value in positions.items()}
    return labels, spans


def compare_snapshot(store, request, left, right):
    """Compare two complete runs. Agreement provides no proof of accuracy."""
    from src.semantic_query import ballot_overlap, predicate_drift, span_drift
    from src.semantic_query.review_disagreement import disagreement

    with store.read_window():
        a, b = [freeze(x, request=request, store=store) for x in (left, right)]
        for x in (left, right):
            check(
                x["complete"] is True
                and x["mode"] == "complete"
                and x["lag"] is False
                and x["scope"] > 0
            )
            check(type(x["query_id"]) is str and x["query_id"].strip())
        check(left["query_id"] != right["query_id"])
        check(all(a[k] == b[k] for k in ("snapshot", "index_version", "query_sha256")))
        plan = resolved_plan(left, request)
        check(digest(plan) == digest(resolved_plan(right, request)))
        check(store.current()[1] == a["snapshot"])
    labels, spans = _annotations(left)
    other, refs = _annotations(right)
    drift = predicate_drift.compare(labels, other)
    positions = span_drift.compare(spans, refs)
    verdict = disagreement(a["outcomes"], b["outcomes"])
    overlap = Counter()
    for pred in plan["predicates"]:
        key = pred["id"]
        overlap.update(
            ballot_overlap.summarize(
                {i: (v[key], tuple(spans[i][key])) for i, v in labels.items()},
                {i: (v[key], tuple(refs[i][key])) for i, v in other.items()},
            )
        )
    check(
        overlap["total"] == positions["pairs"] == drift["predicates"]
        and overlap["agreed"] == drift["unchanged"]
    )
    return {
        "release_authorized": False,
        "independence_verified": False,
        "verdict": verdict,
        "predicates": drift,
        "positions": positions,
        "overlap": dict(overlap),
        "same_verdict_changed_predicates": sum(
            labels[i] != other[i] and a["outcomes"][i] == b["outcomes"][i]
            for i in labels
        ),
    }


def freeze_snapshot(data, profile, *, pins=None):
    """Only host settings select the source, principal and read-only index."""
    from src.semantic_query.field_store import Store

    from .sq import settings

    keys = {"request", "export"} if pins is None else {"request", "left", "right"}
    check(type(data) is dict and set(data) == keys)
    if pins is not None:
        check(pins == (digest(data["left"]), digest(data["right"])))
    request = data["request"]
    check(
        type(request) is dict
        and type(request["plan"]) in (dict, str)
        and set(request)
        <= {
            "plan",
            "filters",
            "mode",
            "limit",
            "lanes",
            "trace_routes",
            "timeline",
            "time_view",
            "expand_from",
        }
    )
    p, root, principal = settings(profile)
    with closing(
        Store(root, Path(os.environ["SQ_INDEX_HOME"]), p, principal, readonly=True)
    ) as store:
        if pins is not None:
            return compare_snapshot(store, request, data["left"], data["right"])
        return freeze(data["export"], request=request, store=store)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "freeze",
            "freeze-bound",
            "freeze-snapshot",
            "compare-snapshot",
            "pin-labels",
            "score",
        ],
    )
    parser.add_argument("--profile")
    parser.add_argument("--left-pin")
    parser.add_argument("--right-pin")
    parser.add_argument("--receipt-pin")
    parser.add_argument("--label-pin")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(128 * 1024 * 1024 + 1)
        check(len(raw) <= 128 * 1024 * 1024)
        data = decode(raw)
        check(
            (args.action in ("freeze-snapshot", "compare-snapshot"))
            is (args.profile is not None)
        )
        if args.action == "compare-snapshot":
            result = freeze_snapshot(
                data, args.profile, pins=(args.left_pin, args.right_pin)
            )
        elif args.action == "freeze-snapshot":
            receipt = freeze_snapshot(data, args.profile)
            result = {"receipt": receipt, "receipt_sha256": digest(receipt)}
        elif args.action in ("freeze", "freeze-bound"):
            if args.action == "freeze-bound":
                check(type(data) is dict and set(data) == {"export", "plan", "dataset"})
                check(
                    type(data["plan"]) is dict
                    and type(data["dataset"]) is str
                    and data["dataset"].strip()
                    and data["dataset"].strip() == data["dataset"]
                )
                receipt = freeze(**data)
            else:
                receipt = freeze(data)
            result = {"receipt": receipt, "receipt_sha256": digest(receipt)}
        elif args.action == "pin-labels":
            result = {"labels_sha256": digest(data)}
        else:
            check(set(data) == {"receipt", "labels"})
            result = score(
                data["receipt"], data["labels"], args.receipt_pin, args.label_pin
            )
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return 0
    except (
        KeyError,
        ValueError,
        TypeError,
        RecursionError,
        OverflowError,
        sqlite3.Error,
        OSError,
        AttributeError,
    ):
        print("Rejected evaluation input", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.addaudithook(guard)
    sys.exit(main())
