"""A read-only single-client stdio service. Each server instance owns its snapshots."""

import os
import secrets
from dataclasses import asdict

from pydantic import StrictInt, StrictBool
from .mcp_boundary import SemanticMCP
from mcp.server.fastmcp.server import Settings

from .adapters.lotus_adapter import LocalModel, PROMPT_VERSION, map_records
from .audit_chain import encode_event
from .page_commitment import VERSION as AUDIT_VERSION, page_digest
from .review_control import apply_reviews
from .rankings import Rankings
from .supplement import normalize_supplement
from .call_accounting import validate_accounting
from .route_control import choose, estimate_for, page_limits
from .adapters.hybrid import Embeddings
from .budget import CallBudget
import json
from .resume import Sessions
from .variants import with_variants
from .reviewer import review_page
from .model_egress import guard_text
from .benchmark import keyword_baseline
from .engine import run_page
from .empty_scope import receipt as empty_receipt
from .evaluation import evaluate_results as evaluate_ids
from .planner import analyze, require_semantic
from .scope_proof import digest, audit_snapshot
from .sources.data_source import DataSource
from .sources.boundary import data_root, PrivateRoots
from .sources.snapshot import SnapshotRoot
from .context_review import review as review_context


def create_server(root, model_factory=LocalModel, *, field_service=None):
    root = data_root(root)
    private = PrivateRoots()
    authorized = SnapshotRoot(root, protected=private)
    # Resolve the SDK 1.28 lifespan reference after FastMCP has loaded.
    Settings.model_rebuild()
    server = SemanticMCP("semantic-query", log_level="WARNING")
    snapshots = {}
    # Revalidate after opening the descriptors and before creating persistent state.
    data_root(root)
    authorized.verify()
    private.check()
    sessions = Sessions(root, private.check)
    rankings = Rankings(int(os.environ.get("SQ_RANK_CACHE_SIZE", "8")))
    assets = private.assets
    embedder = None

    def route_for(mode, candidate_limit, lexical_recall):
        nonlocal embedder
        if mode != "hybrid":
            return None
        if not assets:
            raise ValueError("hybrid unavailable")
        if not 1 <= candidate_limit <= 1000:
            raise ValueError("invalid candidate limit")
        if embedder is None:
            embedder = Embeddings(assets)
        route = dict(candidate_limit=candidate_limit, assets=embedder.version)
        if lexical_recall is not None:
            route["lexical_recall"] = lexical_recall
        return route

    def scope_digest(key):
        proof = snapshots[key].proof
        return digest(proof) if proof else None

    def scope_fields(key):
        proof = snapshots[key].proof
        return {"scope_proof": proof} if proof else {}

    budget = sessions.configure_budget(
        CallBudget(int(os.environ.get("SQ_MAX_CALLS", "1000")))
    )

    def judges(review):
        model = model_factory()
        reviewer = None
        if review:
            requested = os.environ.get("SQ_REVIEW_MODEL", "").strip()
            if not requested or requested.casefold() == model.model.strip().casefold():
                raise ValueError("configure a separate approved review model")
            reviewer = model_factory()
            reviewer.model = requested
        return model, reviewer

    def plan_request(query, model):
        if isinstance(query, dict):
            return analyze({"search_mode": "exhaustive", **query})
        guard_text(query)
        available = budget.snapshot()["available"]
        if available < 1:
            raise ValueError("model call budget exhausted before planning")
        with budget.reserve(min(2, available)) as ticket:
            model.ticket = ticket
            return dict(analyze(query, model), search_mode="exhaustive")

    def source(dataset_id):
        if dataset_id not in snapshots:
            raise ValueError("unknown snapshot")
        return snapshots[dataset_id]

    def data(dataset_id):
        return source(dataset_id).scan()

    @server.tool(structured_output=True)
    def ingest_dataset(path: str) -> dict[str, object]:
        """Snapshot one file relative to the configured data directory. No source writes."""
        sessions.check()
        if len(snapshots) >= 8:
            raise ValueError("snapshot limit; open a new session")
        snapshot = DataSource.open(authorized, path)
        sessions.check()
        key = secrets.token_hex(16)
        snapshots[key] = snapshot
        return dict(
            dataset_id=key, count=snapshot.count(), snapshot_sha256=snapshot.sha
        )

    @server.tool(structured_output=True)
    def filter_dataset(
        dataset_id: str,
        quantity: dict | None = None,
        time_range: dict | None = None,
        metadata_equals: dict | None = None,
        number: dict | None = None,
        remaining_after: dict | None = None,
    ) -> dict[str, object]:
        """Create a subset by exact quantity, half-open time range and/or typed metadata equality. For unitless numbers use number={field, op, value} with a plain decimal string and <, <=, ==, >= or >. Reject missing fields. For a separate follow-up scan, pass remaining_after alone from scripts.complete_scan. This subset does not prove full coverage."""
        if len(snapshots) >= 8:
            raise ValueError("snapshot limit")
        parent = source(dataset_id)
        child = parent.filter_by_metadata(
            quantity=quantity,
            time_range=time_range,
            metadata_equals=metadata_equals,
            number=number,
            remaining_after=remaining_after,
        )
        key = secrets.token_hex(16)
        snapshots[key] = child
        return dict(
            dataset_id=key,
            snapshot_sha256=child.sha,
            parent_sha256=parent.sha,
            parent_count=parent.count(),
            count=child.count(),
            selected_ids=[r.id for r in child.scan()],
            **scope_fields(key),
        )

    @server.tool(structured_output=True)
    def inspect_dataset(dataset_id: str) -> dict[str, object]:
        """Describe a loaded snapshot."""
        snapshot = source(dataset_id)
        rows = snapshot.scan(limit=1)
        return {
            "count": snapshot.count(),
            "fields": list(asdict(rows[0])) if rows else [],
            "source": rows[0].source if rows else None,
        }

    @server.tool(structured_output=True)
    def get_record(dataset_id: str, record_id: str) -> dict[str, object]:
        """Fetch the original record by exact ID."""
        return asdict(source(dataset_id).fetch_by_id(record_id))

    @server.tool(structured_output=True)
    def get_context(
        dataset_id: str,
        record_id: str,
        window_seconds: StrictInt = 300,
        query: dict | None = None,
        review: StrictBool = False,
    ) -> dict[str, object]:
        """Get direct same-request log context. Optional advisory review never changes scan results."""
        if query is None and not review:
            return source(dataset_id).fetch_context(record_id, window_seconds)
        sessions.check()
        rows = data(dataset_id)
        if query is not None and os.environ.get("SQ_CONTEXT_REVIEW") != "1":
            raise ValueError("context review disabled")
        return review_context(
            rows,
            source(dataset_id).sha,
            record_id,
            window_seconds,
            query,
            budget,
            model_factory,
            reviewer_id=os.environ.get("SQ_REVIEW_MODEL", "").strip()
            if review
            else None,
        )

    @server.tool(structured_output=True)
    def analyze_query(
        query: dict | str, expand_retrieval: bool = False
    ) -> dict[str, object]:
        """Validate or plan. Optional multilingual retrieval variants cost one extra call."""
        sessions.check()
        if expand_retrieval and not isinstance(query, str):
            raise ValueError("expansion requires a natural language request")
        if isinstance(query, str):
            require_semantic(query)
        model = model_factory() if isinstance(query, str) else None
        plan = plan_request(query, model)
        if not expand_retrieval:
            return plan
        with budget.reserve(1) as ticket:
            model.ticket = ticket
            return with_variants(query, plan, model)

    @server.tool(structured_output=True)
    def keyword_search(
        dataset_id: str,
        terms: list[str],
        operator: str = "AND",
        filters: dict | None = None,
        synonyms: dict | None = None,
    ) -> dict[str, object]:
        """Compare real literal SQLite, expanded and FTS5 results."""
        return keyword_baseline(
            data(dataset_id),
            terms,
            operator=operator,
            filters=filters,
            synonyms=synonyms,
        )

    @server.tool(structured_output=True)
    def semantic_search(
        dataset_id: str,
        query: dict | str,
        offset: StrictInt = 0,
        limit: StrictInt = 5,
        plan_hash: str | None = None,
        review: StrictBool = False,
        candidate_limit: StrictInt = 50,
        lexical_recall: dict | None = None,
        require_all: StrictBool = False,
        target_ms: StrictInt | None = None,
    ) -> dict[str, object]:
        """LOTUS page. Use require_all for full scans. Optional lexical_recall adds terms and max_extra to hybrid only. Set its order to fts5_bm25 for ranked additions. Use target_ms for projected page inference time only. Preserve the resolved plan, options, hash and offset."""
        sessions.check()
        estimate = estimate_for(target_ms, os.environ.get("SQ_CALL_ESTIMATE_MS"))
        records = data(dataset_id)
        if not 1 <= limit <= 20:
            raise ValueError("page size 1 to 20")
        if (offset and not plan_hash) or (
            plan_hash is not None and isinstance(query, str)
        ):
            raise ValueError("resume requires frozen plan and hash")
        lexical_recall = normalize_supplement(lexical_recall, candidate_limit)
        if isinstance(query, str):
            require_semantic(query)
        model, reviewer = judges(review) if isinstance(query, str) else (None, None)
        plan = plan_request(query, model)
        count = sum(
            all(getattr(r, k) == v for k, v in plan["metadata_filters"].items())
            for r in records
        )
        current_budget = budget.snapshot()
        request = dict(
            requested_mode=plan["search_mode"],
            require_all=require_all,
            hybrid_available=bool(assets),
            candidate_limit=candidate_limit,
            available_calls=current_budget["available"],
            review=review,
            target_ms=target_ms,
            estimate_ms=estimate,
            requested_page_size=limit,
        )
        decision, capacity = choose(request, count)
        per_record = capacity["calls_per_record"]
        mode = decision["mode"]
        plan = dict(plan, search_mode=mode)
        if not count:
            if offset or plan_hash is not None:
                raise ValueError("unknown scan")
            sessions.check()
            dataset = source(dataset_id)
            return empty_receipt(
                records, dataset.sha, plan, request, current_budget, dataset.proof
            )
        if model is None:
            model, reviewer = judges(review)
        route = route_for(mode, candidate_limit, lexical_recall)

        cache_status = "FROZEN"

        def rank():
            nonlocal cache_status
            ids, cache_status = rankings.rank(
                records,
                plan,
                embedder,
                tenant=sessions.tenant,
                session=dataset_id,
                snapshot=source(dataset_id).sha,
                model=model.model,
                prompt=PROMPT_VERSION,
                full_query=query if isinstance(query, str) else None,
                limit=candidate_limit,
            )
            return ids

        sessions.check()
        with sessions.start(
            dataset_id,
            records,
            source(dataset_id).sha,
            plan,
            model,
            plan_hash,
            offset,
            reviewer.model if review else None,
            route=route,
            rank=rank,
            scope_digest=scope_digest(dataset_id),
        ) as (scan, key, commit):
            metadata = dict(
                runtime_source_sha256=sessions.runtime_source,
                scope_total=len(scan.scope),
                route_request=request,
                **scope_fields(dataset_id),
            )
            selected = records
            decision, stop_reason = page_limits(
                request,
                count,
                len(scan.expected),
                offset,
                lexical_recall["max_extra"]
                if mode == "hybrid" and lexical_recall
                else 0,
            )
            if mode == "hybrid":
                metadata["candidate_order"] = scan.expected
                if lexical_recall is not None:
                    metadata["supplement"] = scan.supplement
                metadata["retrieval"] = dict(route, ranking_cache=cache_status)
                by_id = {r.id: r for r in records}
                selected = [by_id[rid] for rid in scan.expected]
            remaining = len(scan.expected) - offset
            if remaining and (not decision["page_capacity"] or scan.interrupted):
                if scan.interrupted:
                    metadata["interrupted_attempt"] = scan.interrupted
                return dict(
                    execution="PARTIAL",
                    reason="INTERRUPTED_PAGE" if scan.interrupted else stop_reason,
                    **metadata,
                    mode=mode,
                    decision=decision,
                    results=[],
                    query=plan,
                    plan_hash=plan_hash,
                    persistent=bool(plan_hash and sessions.store),
                    next_offset=offset,
                    coverage=scan.coverage(scan.outcomes),
                    snapshot_sha256=scan.sha,
                    budget=budget.snapshot(),
                    gates={
                        "G1": "PASS",
                        "G2": "PASS",
                        "G3": "PARTIAL",
                        "G4": "NOT_EVALUATED",
                        "G5": "NOT_EVALUATED",
                    },
                )
            limit = max(1, decision["page_capacity"])
            with budget.reserve(min(limit, remaining) * per_record) as ticket:
                commit(begin=True)
                model.ticket = ticket
                if reviewer:
                    reviewer.ticket = ticket
                page = run_page(
                    selected,
                    dict(plan, search_mode="exhaustive"),
                    lambda batch, q: map_records(batch, q, model),
                    offset=offset,
                    limit=limit,
                    model=model.model,
                    prompt_version=PROMPT_VERSION,
                )
                for result in page["results"]:
                    if result["execution_status"] == "ERROR":
                        result.update(
                            constraint_judgments=[],
                            evidence=[],
                            judgment_model=model.model,
                            prompt_version=PROMPT_VERSION,
                            metadata=get_record(dataset_id, result["record_id"])[
                                "metadata"
                            ],
                        )
                page.update(
                    query=plan, plan_hash=key, **scan.accept(records, page, limit)
                )
                page.update(mode=mode, decision=decision, **metadata)
                if mode == "hybrid":
                    page["summary"]["complete"] = False
                if review:
                    page["support"] = apply_reviews(
                        scan, page, reviewer.model, review_page(page, plan, reviewer)
                    )
            if stop_reason:
                page["reason"] = stop_reason
            page["budget"] = budget.snapshot()
            validate_accounting(page["budget"])
            page["persistent"] = sessions.store is not None
            if page["results"]:
                event = dict(
                    scan_id=key.split(".")[1],
                    snapshot_sha256=audit_snapshot(scan.sha, source(dataset_id).proof),
                    plan_sha256=key.split(".")[0],
                    offset=offset,
                    count=len(page["results"]),
                    success=len(page["audit"]["verified"]),
                    failed=len(page["audit"]["errors"]),
                )
                line = encode_event(scan.event_tail, event)
                scan.event_tail = json.loads(line)["digest"]
                page.update(
                    audit_event=line,
                    event_tail=scan.event_tail,
                    audit_version=AUDIT_VERSION,
                )
                scan.tail = page_digest(scan.tail, page)
                page["audit_tail"] = scan.tail
            commit()
            return page

    @server.tool(structured_output=True)
    def inspect_scan(
        dataset_id: str,
        query: dict,
        plan_hash: str,
        acknowledged: dict,
        review: StrictBool = False,
        candidate_limit: StrictInt = 50,
        lexical_recall: dict | None = None,
    ) -> dict[str, object]:
        """Compare a persistent scan with the last saved page. Supply acknowledged={offset: page start + result count, audit_tail, event_tail}, frozen query and original retrieval options. Only READY permits ordinary continuation. Never skip a missing page."""
        sessions.check()
        if (
            not sessions.store
            or not plan_hash
            or query.get("search_mode") not in ("hybrid", "exhaustive")
        ):
            raise ValueError("unknown scan")
        records = data(dataset_id)
        plan = analyze(query)
        model, reviewer = judges(review)
        with sessions.start(
            dataset_id,
            records,
            source(dataset_id).sha,
            plan,
            model,
            plan_hash,
            None,
            reviewer.model if review else None,
            scope_digest=scope_digest(dataset_id),
            route=route_for(
                plan["search_mode"],
                candidate_limit,
                normalize_supplement(lexical_recall, candidate_limit),
            ),
            probe=acknowledged,
        ) as verdict:
            return {"checkpoint": verdict}

    @server.tool(structured_output=True)
    def cancel_scan(
        dataset_id: str,
        query: dict,
        plan_hash: str,
        offset: StrictInt,
        review: StrictBool = False,
        candidate_limit: StrictInt = 50,
        lexical_recall: dict | None = None,
    ) -> dict[str, object]:
        """Cancel a continuation between pages. No in-flight call interruption."""
        records = data(dataset_id)
        if not plan_hash or offset < 1:
            raise ValueError("existing continuation required")
        reviewer = os.environ.get("SQ_REVIEW_MODEL", "").strip() if review else None
        if review and not reviewer:
            raise ValueError("review not configured")
        sessions.check()
        with sessions.start(
            dataset_id,
            records,
            source(dataset_id).sha,
            analyze(
                dict(query, search_mode="exhaustive")
                if query.get("search_mode", "auto") == "auto"
                else query
            ),
            model_factory(),
            plan_hash,
            offset,
            reviewer,
            scope_digest=scope_digest(dataset_id),
            route=route_for(
                query.get("search_mode"),
                candidate_limit,
                normalize_supplement(lexical_recall, candidate_limit),
            ),
        ) as (scan, key, commit):
            coverage = scan.coverage(scan.outcomes)
            scan.next_offset = None
            commit(cancelled=True)
            return dict(
                execution="CANCELLED",
                **scope_fields(dataset_id),
                coverage=coverage,
                snapshot_sha256=scan.sha,
                audit_tail=scan.tail,
            )

    @server.tool(structured_output=True)
    def compare_results(
        dataset_id: str, left: list[str], right: list[str]
    ) -> dict[str, object]:
        """Compare two ID sets within one snapshot."""
        a, b = checked(dataset_id, left), checked(dataset_id, right)
        return {
            "both": sorted(a & b),
            "left_only": sorted(a - b),
            "right_only": sorted(b - a),
        }

    def checked(dataset_id, ids):
        if len(set(ids)) != len(ids) or not set(ids) <= {
            r.id for r in data(dataset_id)
        }:
            raise ValueError("duplicate or foreign id")
        return set(ids)

    @server.tool(structured_output=True)
    def evaluate_results(
        dataset_id: str, gold: list[str], candidates: list[str], predicted: list[str]
    ) -> dict[str, object]:
        """Evaluate predictions against independently supplied positive IDs."""
        return evaluate_ids(
            *(checked(dataset_id, x) for x in (gold, candidates, predicted))
        )

    if field_service is not None:
        from .field_api import register
        from .sources.boundary import _contains

        for protected in (field_service.store.root, field_service.store.file.folder):
            if _contains(root, protected) or _contains(protected, root):
                raise ValueError("indexed sources require separate private roots")

        register(server, field_service)
    server.configure_inputs()
    return server


if __name__ == "__main__":
    create_server(os.environ["SQ_DATA_ROOT"]).run(transport="stdio")
