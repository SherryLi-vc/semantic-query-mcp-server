"""In-process MCP client for an already promoted local index. No listener."""

import argparse
import asyncio
import json
import sys
import tempfile
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from src.semantic_query.adaptive_limit import next_limit
from src.semantic_query.dataset_profile import check, decode
from src.semantic_query.expansion_limits import expansion_limits
from src.semantic_query.export_receipt import check_export
from src.semantic_query.field_api import FieldService
from src.semantic_query.field_coverage import audit_scope
from src.semantic_query.field_expansion import contract, finish
from src.semantic_query.field_fingerprint import ResultFingerprint
from src.semantic_query.mcp_server import create_server
from src.semantic_query.scope_proof import digest
from src.semantic_query.view_prefix import verify_prefix

from .field_audit import freeze, page_guard, resolved_plan
from .offline_loop import OfflinePolicy
from .offline_guard import guard
from .sq import configured


def _coverage(rows):
    check(all(type(r["candidate"]) is bool for r in rows))
    return audit_scope(
        [r["id"] for r in rows],
        [r["id"] for r in rows if r["candidate"]],
        [{k: r[k] for k in ("id", "execution", "status")} for r in rows],
    )


def _references(rows):
    refs = []
    for row in rows:
        execution, status = row["execution"], row["status"]
        if execution == "SUCCESS":
            check(status in ("MATCH", "UNKNOWN", "CONFLICT"))
        else:
            check(execution in ("PENDING", "ERROR", "STALE") and status is None)
        refs.append((row["id"], row["score"], status or execution, digest(row)))
    return refs


async def group_pages(server, first, group, size=50):
    """Verify an outcome partition of a completed query, without fetching other groups."""
    from src.semantic_query.outcome_view import check_outcome_view

    check(type(size) is int and 1 <= size <= 200)
    check(first["state"] == "DONE" and "view" not in first)
    parent = {
        k: v for k, v in first.items() if k not in ("results", "cursor", "coverage")
    }
    totals = first["counts"]
    check(type(group) is str and group in totals)
    key = first["query_id"]
    known = first["results"]
    scope = first["scope"]
    check(type(known) is list and type(scope) is int and 0 <= len(known) <= scope)
    if len(known) == scope:
        check(first["cursor"] is None)
        check(digest(_coverage(known)) == first["coverage_sha256"])
        if "coverage" in first:
            check(digest(first["coverage"]) == first["coverage_sha256"])
    else:
        check(
            type(first["cursor"]) is str and first["cursor"] and "coverage" not in first
        )
    prefix = _references(known)

    async def call(**kwargs):
        return (
            await server.call_tool(
                "field_page", dict(query_id=key, group=group, **kwargs)
            )
        )[1]

    rows = []
    proof = ResultFingerprint()
    seen = set()
    cursor = None
    while True:
        page = await call(cursor=cursor, size=size)
        view = page["view"]
        check_outcome_view(
            view,
            group=group,
            scope=parent["scope"],
            complete=parent["complete"],
            mode=parent["mode"],
        )
        check(view["totals"] == totals)
        header = dict(parent, view=view)
        check(set(page) == set(header) | {"results", "cursor"})
        check(digest(header) == digest({k: page[k] for k in header}))
        batch = page["results"]
        count = view["count"]
        check(type(batch) is list and len(batch) == min(size, count - len(rows)))
        proof.update(batch)
        for row in batch:
            if group in ("MATCH", "UNKNOWN", "CONFLICT"):
                check(row["execution"] == "SUCCESS" and row["status"] == group)
            else:
                check(row["execution"] == group and row["status"] is None)
        rows.extend(batch)
        cursor = page["cursor"]
        if len(rows) == count:
            check(cursor is None)
            break
        check(type(cursor) is str and cursor and cursor not in seen)
        seen.add(cursor)
    envelope = await call(proof_only=True)
    check(
        type(envelope) is dict
        and set(envelope)
        == {"schema", "group", "scope", "proof", "state", "query_id", "snapshot"}
        and envelope["state"] == "DONE"
        and envelope["snapshot"] == parent["snapshot"]
        and envelope["query_id"] == key
        and envelope["schema"] == "field-view-v1"
        and envelope["group"] == group
        and type(envelope["scope"]) is int
        and envelope["scope"] == parent["scope"]
    )
    check_export(
        envelope["proof"],
        query_id=key,
        snapshot=parent["snapshot"],
        scope=count,
        header_sha256=digest(header),
        rows_sha256=proof.finish(count),
    )
    # An internally consistent group receipt must also agree with the caller's
    # known parent rows. Unseen rows remain outside this comparison.
    verify_prefix(prefix, _references(rows), scope=scope, group=group)
    return dict(header, results=rows, cursor=None)


async def pages(
    server,
    request,
    size,
    *,
    event_keys=None,
    dataset=None,
    profile=None,
    store=None,
    expected_principal=None,
    paged_export=False,
):
    async def call(tool, **args):
        return (await server.call_tool(tool, args))[1]

    def header(page):
        return digest(
            {
                k: v
                for k, v in page.items()
                if k not in ("results", "cursor", "coverage")
            }
        )

    check(type(paged_export) is bool)
    check(type(size) is int and 1 <= size <= 200)
    if store is not None:
        check(profile is None or profile == store.p)
        check(expected_principal is None or expected_principal == store.principal)
        profile, expected_principal = store.p, store.principal
    check(expected_principal is None or profile is not None)
    request = deepcopy(request)
    first = await call("field_search", request=deepcopy(request), size=size)
    key = first["query_id"]
    identity = header(first)

    def verify(page, offset=0, *, export=False):
        length = first["scope"] if export else min(size, first["scope"] - offset)
        check(
            ("coverage" in page) is export
            and page["state"] == "DONE"
            and type(key) is str
            and key
            and header(page) == identity
            and ("timeline" in page) == request.get("timeline", False)
            and ("route_widths" in page) == request.get("trace_routes", False)
            and type(page["results"]) is list
            and len(page["results"]) == length
            and (page["cursor"] is None) == (offset + length == first["scope"])
        )

    check(type(first["scope"]) is int and first["scope"] >= 0)
    pages_hash = ResultFingerprint()
    verify(first)
    resolved_plan(first, request)
    validate = (
        page_guard(first, profile, request, expected_principal)
        if profile is not None
        else None
    )
    if validate:
        validate(first["results"])
    pages_hash.update(first["results"])
    collected = list(first["results"]) if paged_export else None
    cursor = first["cursor"]
    seen = set()
    count = len(first["results"])
    while cursor is not None:
        check(
            type(cursor) is str
            and cursor
            and cursor not in seen
            and count < first["scope"]
        )
        seen.add(cursor)
        page = await call("field_page", query_id=key, cursor=cursor, size=size)
        verify(page, count)
        if validate:
            validate(page["results"])
        count += len(page["results"])
        check(page["results"] and count <= first["scope"])
        pages_hash.update(page["results"])
        if collected is not None:
            collected.extend(page["results"])
        cursor = page["cursor"]
    proof = pages_hash.finish(first["scope"])
    if collected is None:
        export = await call("field_page", query_id=key, export=True)
    else:
        receipt = await call("field_page", query_id=key, proof_only=True)
        check_export(
            receipt,
            query_id=key,
            snapshot=first["snapshot"],
            scope=first["scope"],
            header_sha256=identity,
            rows_sha256=proof,
        )
        coverage = _coverage(collected)
        export = dict(first, results=collected, coverage=coverage, cursor=None)
    verify(export, export=True)
    check(digest(export["coverage"]) == first["coverage_sha256"])
    export_hash = ResultFingerprint()
    export_hash.update(export["results"])
    check(export_hash.finish(first["scope"]) == proof and export["cursor"] is None)
    freeze(
        export,
        request=request,
        profile=profile,
        store=store,
        expected_principal=expected_principal,
        dataset=dataset,
        event_keys=event_keys,
    )
    return export


async def expand(
    server,
    request,
    size,
    *,
    start,
    ceiling,
    complete=False,
    adaptive=False,
    record_ids=False,
    event_keys=None,
    dataset=None,
    profile=None,
    store=None,
    expected_principal=None,
    paged_export=False,
):
    """Verify each window, returning only the last export and per-step totals."""

    check(
        type(request) is dict and not {"mode", "limit", "expand_from"} & request.keys()
    )
    check(type(complete) is bool and type(adaptive) is bool)
    request = decode(json.dumps(request, allow_nan=False).encode())
    limits = iter(expansion_limits(start, ceiling))
    limit = next(limits)
    initial = None
    steps = []
    prior = None
    parent = None
    seen = set()
    while True:
        req = (
            dict(request, mode="fast", limit=limit)
            if limit
            else dict(request, mode="complete")
        )
        export = await pages(
            server,
            dict(req, expand_from=parent),
            size,
            event_keys=event_keys,
            dataset=dataset,
            profile=profile,
            store=store,
            expected_principal=expected_principal,
            paged_export=paged_export,
        )
        check(export["mode"] == req["mode"] and export["query_id"] not in seen)
        seen.add(export["query_id"])
        parent = export["query_id"]
        scope = [
            export[k]
            for k in (
                "snapshot",
                "index_version",
                "scope",
                "scored",
                "vector_counts",
                "lag",
            )
        ]
        if steps:
            check(scope == initial)
        else:
            initial = scope
        attempts = export["judgment_attempts"]
        left = export["expansion"]["attempts_left"]
        check(
            type(attempts) is int and attempts >= 0 and type(left) is int and left >= 0
        )
        shadow = export.copy()
        finish(
            req,
            shadow,
            contract(req),
            prior,
            prior["remaining"] if prior else attempts + left,
        )
        check(digest(shadow["expansion"]) == digest(export["expansion"]))
        prior = shadow.get("_window")
        steps.append(
            {
                "limit": limit,
                **({"query_id": parent} if record_ids or "planning" in export else {}),
                **(
                    {"candidate_gaps": export["candidate_gaps"]}
                    if "candidate_gaps" in export
                    else {}
                ),
                **{
                    k: export[k]
                    for k in (
                        "mode",
                        "candidates",
                        "judged",
                        "judgment_attempts",
                        "counts",
                        "complete",
                        "recall_risk",
                        "expansion",
                        "coverage_sha256",
                    )
                },
            }
        )
        if limit is None:
            break
        # Never skip an opportunity for an authorized model call or retry.
        if adaptive and not export["lag"] and not left:
            detail = export["expansion"]
            boundary = detail["boundary"]
            check("candidate_gaps" in export)
            limit = next_limit(
                limit,
                ceiling,
                eligible=boundary["eligible"],
                tied_out=boundary["tied_out"],
                outstanding=detail["outstanding"],
            )
        else:
            limit = next(limits, None)
        if limit is None and not complete:
            break
    return {"steps": steps, "export": export, "release_authorized": False}


if __name__ == "__main__":
    sys.addaudithook(guard)
    asyncio.set_event_loop_policy(OfflinePolicy())
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--expand", type=int, nargs=2, metavar=("START", "CEILING"))
    parser.add_argument("--adaptive", action="store_true")
    parser.add_argument("--finish-complete", action="store_true")
    parser.add_argument("--paged-export", action="store_true")
    parser.add_argument(
        "--page-size", type=int, choices=range(1, 201), metavar="1..200"
    )
    args = parser.parse_args()
    if args.adaptive and not args.expand:
        parser.error("--adaptive requires --expand")
    if args.finish_complete and not args.expand:
        parser.error("--finish-complete requires --expand")
    options = (
        {}
        if not args.expand
        else {
            "start": args.expand[0],
            "ceiling": args.expand[1],
            "complete": args.finish_complete,
            "adaptive": args.adaptive,
        }
    )
    execute = expand if args.expand else pages
    raw = sys.stdin.buffer.read(65537)
    check(len(raw) <= 65536)
    with (
        tempfile.TemporaryDirectory() as legacy,
        closing(configured(args.profile, readonly=True)) as store,
        closing(FieldService(store)) as service,
    ):
        server = create_server(Path(legacy).resolve(), field_service=service)
        print(
            json.dumps(
                asyncio.run(
                    execute(
                        server,
                        decode(raw),
                        args.page_size
                        or (50 if args.expand or args.paged_export else 2),
                        paged_export=args.paged_export,
                        **options,
                        event_keys=store.p.event_keys,
                        dataset=store.p.dataset,
                        profile=store.p,
                        store=store,
                    )
                ),
                ensure_ascii=False,
            )
        )
