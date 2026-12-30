"""Read-only local MCP client. Example with streaming pages and no full-scan claims on error."""

import argparse, asyncio, json, sys, os
from pathlib import Path
from src.semantic_query.sources.records import (
    _object_without_duplicate_keys,
    _reject_constant,
)
from src.semantic_query.scope_proof import replay, digest
from .audit_pages import source_rows, audit_against_source
from src.semantic_query.sources.boundary import data_root
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def page_agrees(page, reviewer):
    from src.semantic_query.review_audit import validate_review

    support = page.get("support")
    if (
        not reviewer
        or not isinstance(support, dict)
        or support.get("model") != reviewer
    ):
        return False
    records = support["records"]
    if (
        not records
        or support["review_required_ids"]
        or set(records) != {r["record_id"] for r in page["results"]}
    ):
        return False
    for row in page["results"]:
        record = records[row["record_id"]]
        validate_review(row, page["query"], record, reviewer)
        if record["status"] != "AGREEMENT":
            return False
    return len(records) == len(page["results"])


def review_complete(page):
    """Cross-check final summary against the full primary partition, including resumed IDs."""
    from dataclasses import asdict
    from src.semantic_query.partition import partition
    from src.semantic_query.review_partition import reviewed_outcomes
    from src.semantic_query.review_summary import summarize_reviews

    coverage = page["coverage"]
    ids = coverage["expected_ids"]
    support = page["support"]
    agreed = support["cumulative"]["agreed_ids"]
    if not ids or agreed != sorted(set(ids)) or coverage["complete"] is not True:
        return False
    outcomes = {
        rid: status
        for field, status in (
            ("matched_ids", "MATCH"),
            ("conflicted_ids", "CONFLICT"),
            ("unknown_ids", "UNKNOWN"),
        )
        for rid in coverage[field]
    }
    if digest(partition(ids, ids, outcomes)) != digest(coverage):
        return False
    states = {rid: {"status": "AGREEMENT"} for rid in agreed}
    return digest(support["cumulative"]) == digest(
        asdict(summarize_reviews(ids, states))
    ) and digest(support["decisions"]) == digest(reviewed_outcomes(outcomes, states))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("relative_path")
    parser.add_argument(
        "--context",
        help="Fetch direct context of a log record ID, optionally with --plan",
    )
    parser.add_argument("--window-seconds", type=int)
    parser.add_argument(
        "--scope", type=Path, help="Ordered exact filter operations, JSON array"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--scope-only",
        action="store_true",
        help="Verify and return the selected IDs without model calls",
    )
    group.add_argument("--terms", nargs="+")
    group.add_argument("--plan", type=Path)
    group.add_argument("--query")
    parser.add_argument("--limit", type=int, default=5, choices=range(1, 21))
    parser.add_argument("--max-pages", type=int, default=1)
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--resume")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--require-all", action="store_true")
    parser.add_argument(
        "--target-ms",
        type=int,
        help="Soft per-page judgment time projection. Requires SQ_CALL_ESTIMATE_MS",
    )
    parser.add_argument("--candidate-limit", type=int, default=50)
    parser.add_argument(
        "--lexical-recall",
        type=Path,
        help="JSON terms and bounded max_extra for hybrid mode",
    )
    args = parser.parse_args()
    if args.scope_only:
        if (
            not args.scope
            or args.context is not None
            or args.review
            or args.lexical_recall
            or args.require_all
            or args.resume
            or args.offset
            or args.target_ms is not None
            or args.window_seconds is not None
        ):
            parser.error("--scope-only needs --scope and no semantic options")
    elif args.context is not None:
        if (
            not args.context.strip()
            or args.terms
            or args.query is not None
            or args.require_all
            or args.target_ms is not None
            or args.resume
            or args.offset
            or args.lexical_recall
            or args.review
            and not args.plan
            or Path(args.relative_path).suffix.lower() != ".log"
            or args.window_seconds is not None
            and not 1 <= args.window_seconds <= 3600
        ):
            parser.error(
                "--context requires a log record ID and accepts an optional plan and time window"
            )
    elif args.window_seconds is not None or not (args.terms or args.plan or args.query):
        parser.error("provide search terms, a plan, a query or --context")
    if args.target_ms is not None and (
        args.terms or not 1 <= args.target_ms <= 86400000
    ):
        parser.error(
            "--target-ms requires semantic search and 1..86400000 milliseconds"
        )
    if args.terms and (args.review or args.require_all):
        parser.error("--review and --require-all require semantic judgment")
    if args.terms and args.lexical_recall:
        parser.error("lexical supplements apply to semantic searches")
    option = (
        json.loads(
            args.lexical_recall.read_text(),
            object_pairs_hook=_object_without_duplicate_keys,
        )
        if args.lexical_recall
        else None
    )
    if not 1 <= args.max_pages <= 10000:
        parser.error("invalid page budget")
    if (args.resume or args.offset) and not (args.resume and args.offset and args.plan):
        parser.error("resume requires --plan --offset --resume")
    env = {
        k: os.environ[k]
        for k in (
            "SQ_DATA_ROOT",
            "SQ_HYBRID_ROOT",
            "SQ_ENDPOINT",
            "SQ_MODEL",
            "SQ_MODEL_TIMEOUT_MS",
            "SQ_LOCAL_TOKEN",
            "SQ_REVIEW_MODEL",
            "SQ_CONTEXT_REVIEW",
            "SQ_STATE_DIR",
            "SQ_TENANT",
            "SQ_MAX_CALLS",
            "SQ_CALL_ESTIMATE_MS",
            "SQ_BUDGET_WINDOW",
            "SQ_TENANT_MAX_CALLS",
            "SQ_RETRY_INTERRUPTED",
            "SQ_RANK_CACHE_SIZE",
        )
        if k in os.environ
    }
    if not env.get("SQ_DATA_ROOT"):
        parser.error("set SQ_DATA_ROOT to a dedicated authorized directory")
    env["SQ_DATA_ROOT"] = str(data_root(env["SQ_DATA_ROOT"]))
    if "SQ_HYBRID_ROOT" in env:
        env["SQ_HYBRID_ROOT"] = str(Path(env["SQ_HYBRID_ROOT"]).resolve(strict=True))
        env["HF_HUB_OFFLINE"] = "1"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", "-m", "src.semantic_query.mcp_server"],
        cwd=str(Path(__file__).resolve().parents[1]),
        env=env,
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(name, **kwargs):
            reply = await client.call_tool(name, kwargs)
            if reply.isError:
                raise ValueError(name + " failed; verify scope, endpoint and arguments")
            return reply.structuredContent

        snap = await call("ingest_dataset", path=args.relative_path)
        scoped_rows = None
        proof = None
        if args.scope:
            steps = json.loads(
                args.scope.read_bytes(),
                object_pairs_hook=_object_without_duplicate_keys,
                parse_constant=_reject_constant,
            )
            scoped_rows, proof = replay(
                source_rows(Path(env["SQ_DATA_ROOT"]), args.relative_path), steps
            )
            if snap["snapshot_sha256"] != proof["steps"][0]["parent_sha256"]:
                raise ValueError("source changed during scoping")
            for i, step in enumerate(steps):
                snap = await call(
                    "filter_dataset", dataset_id=snap["dataset_id"], **step
                )
                partial = dict(proof, steps=proof["steps"][: i + 1])
                if (
                    digest(snap["scope_proof"]) != digest(partial)
                    or snap["snapshot_sha256"]
                    != partial["steps"][-1]["snapshot_sha256"]
                ):
                    raise ValueError("scope step mismatch")
            if snap["selected_ids"] != [row.id for row in scoped_rows] or snap[
                "count"
            ] != len(scoped_rows):
                raise ValueError("selected IDs changed")
            if args.scope_only:
                print(
                    json.dumps(
                        {k: v for k, v in snap.items() if k != "dataset_id"},
                        ensure_ascii=False,
                    )
                )
                return 0
        if args.terms:
            print(
                json.dumps(
                    await call(
                        "keyword_search",
                        dataset_id=snap["dataset_id"],
                        terms=args.terms,
                    ),
                    ensure_ascii=False,
                )
            )
            return 0
        query = (
            json.loads(
                args.plan.read_text(), object_pairs_hook=_object_without_duplicate_keys
            )
            if args.plan
            else args.query
        )
        if args.context:
            from src.semantic_query.context_review import collect, verify_advisory

            if args.plan and type(query) != dict:
                parser.error("context plan must be a JSON object")
            window = args.window_seconds or 300
            report = await call(
                "get_context",
                dataset_id=snap["dataset_id"],
                record_id=args.context,
                window_seconds=window,
                query=query,
                review=args.review,
            )
            rows = (
                scoped_rows
                if scoped_rows is not None
                else source_rows(Path(env["SQ_DATA_ROOT"]), args.relative_path)
            )
            scope = (rows, snap["snapshot_sha256"], args.context, window)
            original, _ = collect(*scope)
            if any(report.get(k) != v for k, v in original.items()):
                raise ValueError("context snapshot mismatch")
            if query is not None and report["execution_status"] == "SUCCESS":
                if report.get("model") != env.get("SQ_MODEL"):
                    raise ValueError("context model mismatch")
                verify_advisory(
                    *scope,
                    query,
                    report,
                    reviewer_id=env["SQ_REVIEW_MODEL"].strip() if args.review else None,
                )
            print(json.dumps(report, ensure_ascii=False), flush=True)
            incomplete = (
                report["truncated"]
                or query is not None
                and report["execution_status"] != "SUCCESS"
                or args.review
                and report.get("support", {}).get("status") != "AGREEMENT"
            )
            return 2 if incomplete else 0
        offset, key = args.offset, args.resume
        pages_agree = True
        for _ in range(args.max_pages):
            page = await call(
                "semantic_search",
                dataset_id=snap["dataset_id"],
                query=query,
                offset=offset,
                plan_hash=key,
                limit=args.limit,
                review=args.review,
                require_all=args.require_all,
                candidate_limit=args.candidate_limit,
                target_ms=args.target_ms,
                lexical_recall=option,
            )
            if proof is not None and digest(page.get("scope_proof")) != digest(proof):
                raise ValueError("unexpected scope")
            if page.get("execution") == "COMPLETE" and not page.get("results"):
                if offset or page["snapshot_sha256"] != snap["snapshot_sha256"]:
                    raise ValueError("unexpected empty scope")
                audit_against_source(
                    source_rows(Path(env["SQ_DATA_ROOT"]), args.relative_path),
                    query if isinstance(query, dict) else page["query"],
                    [page],
                    page["audit_tail"],
                    scope_steps=steps if args.scope else None,
                )
            print(json.dumps(page, ensure_ascii=False), flush=True)
            if args.review and not page_agrees(
                page, env.get("SQ_REVIEW_MODEL", "").strip()
            ):
                pages_agree = False
            offset, key, query = page["next_offset"], page["plan_hash"], page["query"]
            if page.get("reason") in (
                "CALL_BUDGET",
                "INTERRUPTED_PAGE",
                "LATENCY_TARGET",
            ):
                return 2
            if offset is None:
                if page["execution"] != "COMPLETE":
                    return 2
                if args.review and (not pages_agree or not review_complete(page)):
                    return 2
                return 0
        return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
