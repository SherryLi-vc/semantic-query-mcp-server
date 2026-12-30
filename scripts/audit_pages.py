"""Check saved MCP page receipts against a separately retained final checksum."""

import argparse, json, hashlib, io
from pathlib import Path
from src.semantic_query.page_commitment import verify_pages
from src.semantic_query.review_control import apply_reviews
from src.semantic_query.supplement import restore
from src.semantic_query.partition import partition
from src.semantic_query.scope_proof import replay, audit_snapshot
from src.semantic_query.coverage import summarize
from src.semantic_query.call_accounting import validate_accounting
from src.semantic_query.route_control import verify_page_route
from src.semantic_query.gates import Scan, canonical, fingerprint, validate_window
from src.semantic_query.empty_scope import (
    VERSION as EMPTY_VERSION,
    receipt as empty_receipt,
)
from src.semantic_query.planner import analyze
from src.semantic_query.sources.data_source import DataSource
from src.semantic_query.sources.records import (
    _object_without_duplicate_keys,
    _reject_constant,
)


from src.semantic_query.adapters.lotus_adapter import PROMPT_VERSION
from src.semantic_query.runtime_source import (
    SOURCE,
    RUNTIME_SOURCE_SHA256,
    source_digest,
)


def verify_runtime(pages, prompt_version):
    """Both arms of a paired evaluation must use the current implementation."""
    if (
        prompt_version != PROMPT_VERSION
        or source_digest(SOURCE) != RUNTIME_SOURCE_SHA256
        or any(p.get("runtime_source_sha256") != RUNTIME_SOURCE_SHA256 for p in pages)
    ):
        raise ValueError("incompatible evaluation source or prompt")


def check_pages(pages, tail):
    events = verify_pages(pages, tail)
    expected = pages[0]["coverage"]["expected_ids"]
    if len(set(expected)) != len(expected):
        raise ValueError("duplicate scope")
    mode = pages[0]["mode"]
    candidates = pages[0].get("candidate_order", expected)
    if mode == "hybrid" and type(pages[0].get("candidate_order")) is not list:
        raise ValueError("missing candidate ranking")
    plan = canonical(pages[0]["query"])
    runtime = pages[0].get("runtime_source_sha256")
    frozen_route = canonical(ranking_route(pages[0]))
    identities = set()
    outcomes = {}
    for p, event in zip(pages, events, strict=True):
        if (
            ("candidate_order" in p) != (mode == "hybrid")
            or canonical(p.get("query")) != plan
            or p.get("runtime_source_sha256") != runtime
            or p.get("mode") != mode
            or canonical(ranking_route(p)) != frozen_route
        ):
            raise ValueError("inconsistent scan context")
        validate_window(p, len(candidates))
        verify_page_route(p, len(expected))
        validate_accounting(p.get("budget"))
        if (
            event["snapshot_sha256"]
            != audit_snapshot(p["snapshot_sha256"], p.get("scope_proof"))
            or event["offset"] != p["offset"]
            or event["count"] != len(p["results"])
            or p.get("candidate_order", expected) != candidates
        ):
            raise ValueError("inconsistent page")
        if p["event_tail"] != json.loads(p["audit_event"])["digest"]:
            raise ValueError("incorrect page tail")
        if p["plan_hash"] != event["plan_sha256"] + "." + event["scan_id"]:
            raise ValueError("scan mismatch")
        successes = 0
        for row in p["results"]:
            identity = (row.get("judgment_model"), row.get("prompt_version"))
            if any(type(v) is not str or not v.strip() for v in identity):
                raise ValueError("missing model identity")
            identities.add(identity)
            if len(identities) != 1:
                raise ValueError("model changed")
            rid = row["record_id"]
            if rid in outcomes:
                raise ValueError("duplicate result")
            if row["execution_status"] == "SUCCESS" and row["overall_status"] in (
                "MATCH",
                "CONFLICT",
                "UNKNOWN",
            ):
                outcomes[rid] = row["overall_status"]
                successes += 1
            elif row["execution_status"] == "ERROR" and row["overall_status"] is None:
                outcomes[rid] = "ERROR"
            else:
                raise ValueError("invalid result state")
        if successes != event["success"]:
            raise ValueError("inconsistent count")
        if mode == "hybrid":
            from src.semantic_query.candidate_page import summarize_candidates

            coverage = summarize_candidates(
                expected,
                candidates,
                [
                    dict(
                        record_id=rid,
                        execution_status="ERROR" if label == "ERROR" else "SUCCESS",
                        overall_status=None if label == "ERROR" else label,
                    )
                    for rid, label in outcomes.items()
                ],
            )
        elif mode == "exhaustive":
            coverage = partition(expected, expected, outcomes)
        else:
            raise ValueError("invalid mode")
        page_ids = [row["record_id"] for row in p["results"]]
        summary = summarize(
            page_ids, page_ids, {rid: outcomes[rid] for rid in page_ids}
        )
        summary["complete"] = bool(
            summary["complete"]
            and mode == "exhaustive"
            and p["offset"] == 0
            and p["next_offset"] is None
        )
        if (
            type(p.get("scope_total")) is not int
            or p["scope_total"] != len(expected)
            or canonical(summary) != canonical(p.get("summary"))
        ):
            raise ValueError("page summary mismatch")
        if canonical(coverage) != canonical(p["coverage"]):
            raise ValueError("coverage mismatch")
        if p["execution"] != ("COMPLETE" if coverage["complete"] else "PARTIAL"):
            raise ValueError("execution mismatch")
    return dict(
        pages=len(pages),
        expected=len(expected),
        evaluated=len(coverage["evaluated_ids"]),
        failed=len(coverage["failed_ids"]),
        complete=coverage["complete"],
    )


def ranking_route(page):
    if page["mode"] != "hybrid":
        if "retrieval" in page or "supplement" in page:
            raise ValueError("unexpected retrieval metadata")
        return None
    info = page.get("retrieval")
    if not isinstance(info, dict):
        raise ValueError("missing retrieval metadata")
    route = info.copy()
    if route.pop("ranking_cache", None) not in ("DISABLED", "HIT", "MISS", "FROZEN"):
        raise ValueError("invalid ranking cache status")
    limit = route.get("candidate_limit")
    assets = route.get("assets")
    if (
        set(route) - {"candidate_limit", "assets", "lexical_recall"}
        or type(limit) is not int
        or not 1 <= limit <= 1000
        or not isinstance(assets, str)
        or len(assets) != 64
        or any(c not in "0123456789abcdef" for c in assets)
    ):
        raise ValueError("invalid ranking configuration")
    if "lexical_recall" not in route and len(page["candidate_order"]) > limit:
        raise ValueError("candidate limit exceeded")
    if ("lexical_recall" in route) != ("supplement" in page) or not isinstance(
        page.get("supplement", {}), dict
    ):
        raise ValueError("invalid supplement")
    return route


def audit_against_source(
    rows, plan, pages, tail, *, expected_reviewer=None, scope_steps=None
):
    if not pages or not isinstance(pages[0], dict):
        raise ValueError("missing result page")
    empty = pages[0].get("audit_version") == EMPTY_VERSION
    result = {} if empty else check_pages(pages, tail)
    proof = None
    if scope_steps is not None:
        rows, proof = replay(rows, scope_steps)
        if any(canonical(p.get("scope_proof")) != canonical(proof) for p in pages):
            raise ValueError("scope history mismatch")
        result.update(scope_proof=proof)
    elif any("scope_proof" in p for p in pages):
        raise ValueError("explicit scope operations required")
    if empty and type(plan) is dict:
        plan = {"search_mode": "exhaustive", **plan}
    plan = analyze(plan)
    if empty:
        page = pages[0]
        if (
            len(pages) != 1
            or expected_reviewer is not None
            or page.get("audit_tail") != tail
        ):
            raise ValueError("invalid empty receipt")
        request = page.get("route_request")
        budget = page.get("budget")
        if (
            type(request) != dict
            or type(budget) != dict
            or plan["search_mode"] not in (request.get("requested_mode"), "exhaustive")
            or type(budget.get("available")) != int
            or request.get("available_calls") != budget["available"]
        ):
            raise ValueError("invalid empty request")
        expected = empty_receipt(
            rows,
            fingerprint(rows),
            dict(plan, search_mode="exhaustive"),
            request,
            budget,
            proof,
        )
        if canonical(page) != canonical(expected):
            raise ValueError("empty receipt mismatch")
        return dict(result, pages=1, expected=0, evaluated=0, failed=0, complete=True)
    if plan["search_mode"] == "auto" or (
        plan["search_mode"] == "hybrid" and pages[0]["mode"] == "exhaustive"
    ):
        plan = dict(plan, search_mode=pages[0]["mode"])
    if plan["search_mode"] != pages[0]["mode"]:
        raise ValueError("unexpected mode")
    scan = Scan(rows, fingerprint(rows), plan)
    scan.review_states = {}
    first = pages[0].get("support")
    reviewer = first.get("model") if isinstance(first, dict) else None
    if expected_reviewer is not None and reviewer != expected_reviewer:
        raise ValueError("expected reviewer absent")
    if isinstance(first, dict) and (
        not isinstance(reviewer, str) or not reviewer.strip()
    ):
        raise ValueError("missing review model")
    detail = None
    if pages[0]["mode"] == "hybrid":
        scan.freeze_candidates(pages[0]["candidate_order"])
        frozen_route = ranking_route(pages[0])
        if "lexical_recall" in frozen_route:
            detail = restore(
                rows,
                scan.scope,
                scan.expected,
                frozen_route,
                pages[0].get("supplement", {}).get("base_count"),
            )
    for page in pages:
        if canonical(page.get("supplement")) != canonical(detail):
            raise ValueError("retrieval metadata changed")
        if (
            canonical(scan.plan) != canonical(page["query"])
            or scan.sha != page["snapshot_sha256"]
        ):
            raise ValueError("source or plan changed")
        validated = scan.accept(rows, page, len(page["results"]))
        expected_support = "NOT_EVALUATED"
        if reviewer is not None:
            expected_support = apply_reviews(scan, page, reviewer, page.get("support"))
        if canonical(expected_support) != canonical(page.get("support")):
            raise ValueError("review summary mismatch")
        for field in ("audit", "coverage", "execution", "gates"):
            if canonical(validated[field]) != canonical(page[field]):
                raise ValueError("invalid recorded field")
    return result


def source_rows(root, dataset):
    return DataSource.open(root, dataset).scan()


def load_archive(payload, expected_sha256=None):
    if (
        expected_sha256 is not None
        and hashlib.sha256(payload).hexdigest() != expected_sha256
    ):
        raise ValueError("page archive hash mismatch")
    return [
        json.loads(
            line,
            object_pairs_hook=_object_without_duplicate_keys,
            parse_constant=_reject_constant,
        )
        for line in io.StringIO(payload.decode("utf-8"))
    ]


def main(*, pinned=False):
    parser = argparse.ArgumentParser(allow_abbrev=not pinned)
    parser.add_argument("pages", type=Path)
    parser.add_argument("--tail", required=True)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--reviewer")
    parser.add_argument("--scope", type=Path)
    parser.add_argument("--pages-sha256", required=pinned)
    args = parser.parse_args()
    pages = load_archive(args.pages.read_bytes(), args.pages_sha256)
    if pinned:
        verify_runtime(pages, PROMPT_VERSION)
    rows = source_rows(args.root, args.dataset)
    plan = json.loads(
        args.plan.read_text(), object_pairs_hook=_object_without_duplicate_keys,
        parse_constant=_reject_constant,
    )
    print(
        json.dumps(
            audit_against_source(
                rows,
                plan,
                pages,
                args.tail,
                expected_reviewer=args.reviewer,
                scope_steps=json.loads(
                    args.scope.read_text(),
                    object_pairs_hook=_object_without_duplicate_keys,
                    parse_constant=_reject_constant,
                )
                if args.scope
                else None,
            )
        )
    )


if __name__ == "__main__":
    main()
