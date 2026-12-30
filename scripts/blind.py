"""Freeze predictions offline without opening labels or contacting a model."""

import argparse, hashlib, json, sys
from pathlib import Path
from contextlib import ExitStack
from .review_snapshot import review_roots, track_distinct
from src.semantic_query.sources.snapshot import snapshot_bytes
from .audit_pages import audit_against_source, source_rows, load_archive
from src.semantic_query.sources.records import (
    _object_without_duplicate_keys,
    _reject_constant,
)
from src.semantic_query.planner import analyze
from .audit_pages import verify_runtime
from src.semantic_query.blind_predictions import collect_predictions
from src.semantic_query.gates import fingerprint


def decode(raw):
    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_object_without_duplicate_keys,
        parse_constant=_reject_constant,
    )


def sha(data):
    return hashlib.sha256(data).hexdigest()


def plan_digest(normalized):
    return sha(
        json.dumps(
            normalized, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    )


def freeze(rows, plan, raw, *, tail, pages_sha256):
    if not raw or not pages_sha256:
        raise ValueError("missing page archive or digest")
    pages = load_archive(raw, pages_sha256)
    normalized = analyze(plan)
    if normalized["metadata_filters"] or normalized["search_mode"] != "exhaustive":
        raise ValueError("require explicit full dataset plan")
    results = collect_predictions([r.id for r in rows], pages)
    verify_runtime(pages, results["prompt_version"])
    audit = audit_against_source(rows, normalized, pages, tail)
    if not audit["complete"] or audit["failed"] or audit["evaluated"] != len(rows):
        raise ValueError("incomplete audit")
    return dict(
        **results,
        snapshot=fingerprint(rows),
        audit_tail=tail,
        pages_sha256=pages_sha256,
        plan_sha256=plan_digest(normalized),
    )


def freeze_files(args, *, operation=None):
    if operation is None:
        operation = freeze
    # Keep input directories open and track file signatures until audit finishes.
    with ExitStack() as stack:

        def bind(path):
            return stack.enter_context(review_roots(path, cohorts=False))["vault"]

        data = bind(args.root)
        archive = bind(args.pages.parent)
        plan = bind(args.plan.parent)
        if data.path.is_relative_to(archive.path) or archive.path.is_relative_to(
            data.path
        ):
            raise ValueError("overlapping data and output")
        files = (
            (data, args.dataset),
            (archive, args.pages.name),
            (plan, args.plan.name),
        )
        track_distinct(files)
        return operation(
            source_rows(data, args.dataset),
            decode(snapshot_bytes(plan, args.plan.name)),
            snapshot_bytes(archive, args.pages.name, max_bytes=64 * 1024 * 1024),
            tail=args.tail,
            pages_sha256=args.pages_sha256,
        )


def main(*, review_operation=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("pages", type=Path)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--tail", required=True)
    parser.add_argument("--pages-sha256", required=True)
    if review_operation is not None:
        parser.add_argument("--reviewer", required=True)
    args = parser.parse_args()
    try:
        if review_operation is not None:
            from functools import partial

            result = freeze_files(
                args, operation=partial(review_operation, reviewer=args.reviewer)
            )
        else:
            result = freeze_files(args)
        encoded = json.dumps(result, sort_keys=True, allow_nan=False) + "\n"
    except (
        ValueError,
        KeyError,
        AttributeError,
        TypeError,
        OSError,
        OverflowError,
        RuntimeError,
        IndexError,
    ):
        parser.error("rejected plan, dataset or page archive")
    sys.stdout.buffer.write(encoded.encode())
    print(
        ("support_sha256=" if review_operation is not None else "run_sha256=")
        + sha(encoded.encode()),
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
