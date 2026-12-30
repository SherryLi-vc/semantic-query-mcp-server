"""Prepare an exhaustive remainder or verify a two-stage scan against its source."""

import argparse, json
from pathlib import Path
from scripts.audit_pages import audit_against_source, load_archive, source_rows
from src.semantic_query.gates import Scan, fingerprint
from datetime import datetime, timezone, timedelta
from src.semantic_query.scope_proof import replay, digest
from src.semantic_query.context_review import structured
from src.semantic_query.context_scope import _parse_instant, _correlation_key
from src.semantic_query.cross_window import count_peers
from src.semantic_query.context_triage import summarize
from src.semantic_query.partition import partition
from src.semantic_query.completion_union import join
from src.semantic_query.review_partition import reviewed_outcomes
from scripts.audit_pages import verify_runtime
from src.semantic_query.adapters.lotus_adapter import PROMPT_VERSION
from src.semantic_query.sources.records import (
    _object_without_duplicate_keys,
    _reject_constant,
)


def outcomes(pages):
    return {
        r["record_id"]: r["overall_status"]
        if r["execution_status"] == "SUCCESS"
        else "ERROR"
        for p in pages
        for r in p["results"]
    }


def split_context(selected, primary, rest, window):
    # Identify links lost on the remainder handle, without exposing log content.
    if not selected or any(not row.source.lower().endswith(".log") for row in selected):
        raise ValueError("log scope required")
    join([r.id for r in selected], primary, rest)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    events = []
    for row in selected:
        stamp = _parse_instant(row.timestamp)
        key = _correlation_key(row.metadata)
        if stamp is not None and key and structured(row):
            micros = (stamp - epoch) // timedelta(microseconds=1)
            events.append((row.id, row.source, *key, micros, row.id in primary))
    return dict(
        summarize(count_peers(events, window), rest),
        snapshot_sha256=fingerprint(selected),
        window_seconds=window,
        relationship="DIRECT_REQUEST_ONLY",
        review_status="REVIEW_REQUIRED",
    )


def complete(
    rows,
    plan,
    hybrid,
    tail,
    *,
    scope=None,
    reviewer=None,
    follow=None,
    context_window=None,
):
    if scope is not None and (
        type(scope) != list
        or not 1 <= len(scope) <= 6
        or any("remaining_after" in step for step in scope)
    ):
        raise ValueError("invalid original scope")
    audit_against_source(
        rows, plan, hybrid, tail, scope_steps=scope, expected_reviewer=reviewer
    )
    first, last = hybrid[0], hybrid[-1]
    if (
        first["mode"] != "hybrid"
        or last["next_offset"] is not None
        or not last["coverage"]["candidates_complete"]
        or not first["results"]
    ):
        raise ValueError("finish successful hybrid evaluation before complement")
    selected = replay(rows, scope)[0] if scope else rows
    expected = Scan(selected, fingerprint(selected), first["query"]).scope
    primary = outcomes(hybrid)
    step = {
        "remaining_after": dict(
            snapshot_sha256=first["snapshot_sha256"],
            audit_tail=tail,
            evaluated_ids=sorted(primary),
        )
    }
    steps = [*(scope or []), step]
    replay(rows, steps)
    query = dict(first["query"], search_mode="exhaustive")
    check_identity(hybrid, reviewer)
    if context_window is not None and (follow is None or query.get("metadata_filters")):
        raise ValueError("context requires both archives and dataset-level scoping")
    if follow is None:
        return dict(
            filter_dataset=step,
            semantic_search=dict(
                query=query, require_all=True, review=reviewer is not None
            ),
            remaining_count=len(expected) - len(primary),
            complete=False,
        )
    pages, end = follow
    audit_against_source(
        rows,
        query,
        pages,
        end,
        scope_steps=steps,
        expected_reviewer=reviewer if len(expected) > len(primary) else None,
    )
    if pages[-1]["next_offset"] is not None or pages[0]["mode"] != "exhaustive":
        raise ValueError("unfinished remainder")
    if (
        pages[0]["plan_hash"]
        and pages[0]["plan_hash"].split(".")[-1] == first["plan_hash"].split(".")[-1]
    ):
        raise ValueError("reused scan")
    check_identity(pages, reviewer)
    identities = {
        (r["judgment_model"], r["prompt_version"])
        for page in hybrid + pages
        for r in page["results"]
    }
    if len(identities) != 1:
        raise ValueError("changed judgment configuration")
    rest = outcomes(pages)
    labels = join(expected, primary, rest)
    coverage = partition(expected, expected, labels)
    support = "NOT_EVALUATED"
    if reviewer is not None:
        states = {
            rid: {k: item[k] for k in ("status", "execution_status") if k in item}
            for page in hybrid + pages
            if page["results"]
            for rid, item in page["support"]["records"].items()
        }
        support = reviewed_outcomes(labels, states)
    result = dict(
        complete=coverage["complete"],
        coverage=coverage,
        primary_count=len(primary),
        remaining_count=len(rest),
        hybrid_tail=tail,
        remainder_tail=end,
        hybrid_recall_risk=True,
        support=support,
        scope_total=len(expected),
        original_count=len(rows),
        reviewer=reviewer,
    )
    if context_window is not None:
        result["context"] = dict(
            split_context(selected, primary, rest, context_window),
            parent_scope_sha256=digest(first.get("scope_proof")),
        )
    return result


def check_identity(pages, reviewer):
    verify_runtime(pages, PROMPT_VERSION)
    for page in pages:
        review = page["support"]
        if not page["results"]:
            continue
        if (review.get("model") if type(review) == dict else None) != reviewer or any(
            row["prompt_version"] != PROMPT_VERSION
            or (
                reviewer is not None
                and reviewer.strip().casefold()
                == row["judgment_model"].strip().casefold()
            )
            for row in page["results"]
        ):
            raise ValueError("unexpected prompt or reviewer")


def main(*, pinned=False):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=not pinned)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--scope", type=Path)
    parser.add_argument("--reviewer")
    parser.add_argument("--hybrid", nargs=2, metavar=("ARCHIVE", "TAIL"), required=True)
    parser.add_argument("--remainder", nargs=2, metavar=("ARCHIVE", "TAIL"))
    parser.add_argument(
        "--context-window",
        type=int,
        help="Audit split log links after both phases (1–3600 seconds)",
    )
    parser.add_argument("--hybrid-sha256", required=pinned)
    parser.add_argument("--remainder-sha256")
    args = parser.parse_args()
    if (pinned and args.remainder and args.remainder_sha256 is None) or (
        args.remainder_sha256 is not None and not args.remainder
    ):
        parser.error("remainder archive and digest must be paired")

    def read(path):
        return json.loads(
            path.read_bytes(),
            object_pairs_hook=_object_without_duplicate_keys,
            parse_constant=_reject_constant,
        )

    def side(pair, digest):
        return load_archive(Path(pair[0]).read_bytes(), digest), pair[1]

    try:
        result = complete(
            source_rows(args.root, args.dataset),
            read(args.plan),
            *side(args.hybrid, args.hybrid_sha256),
            scope=read(args.scope) if args.scope else None,
            reviewer=args.reviewer,
            context_window=args.context_window,
            follow=side(args.remainder, args.remainder_sha256) if args.remainder else None,
        )
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        AttributeError,
        RecursionError,
        IndexError,
        OverflowError,
    ):
        parser.error("invalid source, plan, scope or scan archives")
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0 if not args.remainder or result["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
