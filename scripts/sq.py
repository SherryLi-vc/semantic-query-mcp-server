"""Local administrator only. Source/profile/state locations are host configuration."""

import json
import os
import sys
from contextlib import closing
from pathlib import Path

from src.semantic_query.dataset_profile import check, decode, load_profile, snapshot
from src.semantic_query.field_api import FieldService
from src.semantic_query.field_commands import field_run
from src.semantic_query.field_options import FieldParser, control_flags
from src.semantic_query.field_preview import parse_rate
from src.semantic_query.field_store import Store, inspect
from src.semantic_query.sources.snapshot import snapshot_bytes


def settings(profile):
    p = load_profile(Path(os.environ["SQ_PROFILES"]), profile)
    root = Path(os.environ["SQ_TABLES"])
    principal = os.environ["SQ_PRINCIPAL"]
    return p, root, principal


def configured(profile, *, readonly=False):
    return _open(*settings(profile), readonly=readonly)


def _open(p, root, principal, *, readonly, index=None):
    return Store(
        root,
        Path(os.environ["SQ_INDEX_HOME"]) if index is None else index,
        p,
        principal,
        assets=os.environ.get("SQ_FIELD_ASSETS"),
        readonly=readonly,
    )


def run(args):
    p, root, principal = settings(args.profile)
    op = args.op
    if getattr(args, "failures", False):
        check(
            op == "status"
            and args.job
            and not any(
                (
                    args.claims,
                    args.coverage,
                    args.approved_gateway,
                    args.dry_run,
                    args.tokenizer_preflight,
                    args.sync_report,
                    args.export,
                    args.snapshot,
                    args.index_version,
                    args.since,
                )
            )
        )
        raw = sys.stdin.buffer.read(65537)
        check(len(raw) <= 65536)
        with closing(
            Store(root, Path(os.environ["SQ_INDEX_HOME"]), p, principal, readonly=True)
        ) as store:
            return store.failure_page(args.job, decode(raw))
    if getattr(args, "claims", False):
        from src.semantic_query.field_review import review_page

        check(
            op == "inspect"
            and not any(
                (
                    args.approved_gateway,
                    args.coverage,
                    args.dry_run,
                    args.tokenizer_preflight,
                    args.sync_report,
                    args.export,
                    args.snapshot,
                    args.job,
                    args.index_version,
                    args.since,
                )
            )
        )
        raw = sys.stdin.buffer.read(65537)
        check(len(raw) <= 65536)
        with closing(
            Store(root, Path(os.environ["SQ_INDEX_HOME"]), p, principal, readonly=True)
        ) as store:
            return review_page(store, decode(raw))
    if getattr(args, "coverage", False):
        check(
            op == "status"
            and args.job
            and not any(
                (
                    args.approved_gateway,
                    args.dry_run,
                    args.tokenizer_preflight,
                    args.sync_report,
                    args.export,
                )
            )
        )
        with closing(
            Store(root, Path(os.environ["SQ_INDEX_HOME"]), p, principal, readonly=True)
        ) as store:
            return store.job_coverage(args.job)
    report = getattr(args, "sync_report", False)
    check(not report or (op in ("sync", "backfill") and not args.dry_run))
    check(
        not getattr(args, "tokenizer_preflight", False)
        or op == "inspect"
        or args.dry_run
    )
    if op == "inspect" or args.dry_run:
        proof = {}
        rows, snap = snapshot(root, p, principal, receipt=proof)
        result = dict(
            inspect(
                p,
                rows,
                args.batch_size,
                stages=getattr(args, "stages", "lexical,embed,extract").split(","),
                tokens=getattr(args, "max_tokens", 8192),
                rate=getattr(args, "rate", 0),
                stop_after=getattr(args, "stop_after", None),
                rules=getattr(args, "rule_preflight", False),
                tokenize=getattr(args, "tokenizer_preflight", False),
                assets=os.environ.get("SQ_FIELD_ASSETS"),
            ),
            snapshot=snap,
            version=p.index_version,
        )
        if proof:
            result["source_window"] = proof
        return result
    # Only approved judgment calls need to publish cache entries during a query.
    readonly = op == "status" or (
        op == "query" and not (args.approved_gateway and args.judge_limit > 0)
    )
    with closing(_open(p, root, principal, readonly=readonly)) as store:
        if args.approved_gateway:
            from src.semantic_query.adapters.lotus_adapter import LocalModel

            check(os.environ.get("SQ_GATEWAY_POLICY"))
            store.model = LocalModel()
        recall = None
        if op in ("promote", "rollback", "verify"):
            check(p == store.p)
            if p.recall_sha256:
                recall = snapshot_bytes(
                    Path(os.environ["SQ_PROFILES"]), args.profile + ".recall.json"
                )
        if op in ("promote", "rollback"):
            check(p.index_version == args.index_version)
            return store.verify(True, recall=recall, all_vectors=args.all_vectors)
        if op == "cancel":
            check(p == store.p)
            return store.cancel(args.job)
        if op in ("resume", "retry-failed"):
            # run validates the checkpoint under the writer lock.
            check(args.job and p == store.p)
        if op in ("status", "verify"):
            status = store.status(args.job)
            check(status["v"] == p.index_version)
            if op == "verify":
                check(
                    status["snap"] == store.current()[1]
                    and status["status"] == "SUCCESS"
                )
                return store.verify(recall=recall, all_vectors=args.all_vectors)
            return status
        if op in ("query", "amend"):
            raw = sys.stdin.buffer.read(65537)
            check(len(raw) <= 65536)
            data = decode(raw)
            if op == "query":
                svc = FieldService(
                    store,
                    planner=store.model,
                    judge_model=store.model,
                    judge_limit=args.judge_limit,
                )
                try:
                    result = svc.begin(data)
                    return (
                        svc.page(result["query_id"], export=True)
                        if args.export
                        else result
                    )
                finally:
                    svc.close()
            check(args.snapshot)
            if type(data) is dict:
                return store.amend_page(data, expected=args.snapshot)
            return {"reviewed": store.amend_batch(data, expected=args.snapshot)}
        if op == "sync":
            check(args.since)
        if op == "reconcile":
            check(args.snapshot)
        operation = store.catch_up if op in ("backfill", "sync") else store.run
        return operation(
            **({"sync_report": True} if report else {}),
            stages=args.stages.split(","),
            batch=args.batch_size,
            tokens=args.max_tokens,
            rate=args.rate,
            stop_after=args.stop_after,
            retry_failed=op == "retry-failed",
            job=args.job if op in ("resume", "retry-failed") else None,
            expected=args.snapshot if op == "reconcile" else None,
            since=args.since if op == "sync" else None,
        )


def validate_command(args, supplied):
    """Reject ambiguous scope, ignored controls and malformed checkpoint tokens."""
    op = args.op
    if op == "query":
        check(supplied <= {"profile", "export", "judge_limit", "approved_gateway"})
        check(args.judge_limit >= 0 and (not args.judge_limit or args.approved_gateway))
        return

    tokens = supplied & {"job", "snapshot", "since", "index_version"}
    check(len(tokens) <= 1)
    key = next(iter(tokens), None)
    # Reuse the validated admin token contract, without executing any command.
    argv = field_run(op, args.profile, getattr(args, key) if key else None)
    if key:
        check(argv[-2] == "--" + key.replace("_", "-"))
    if args.approved_gateway:
        check(op in {"backfill", "sync", "reconcile", "resume", "retry-failed"})
        check(not args.dry_run and "extract" in args.stages.split(","))
    options = supplied - tokens - {"profile", "approved_gateway"}
    control_flags(op, **{k: getattr(args, k) for k in options})


def main():
    parser = FieldParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "op",
        choices=[
            "inspect",
            "backfill",
            "sync",
            "reconcile",
            "resume",
            "retry-failed",
            "cancel",
            "verify",
            "status",
            "promote",
            "rollback",
            "query",
            "amend",
        ],
    )
    parser.add_argument("--profile", required=True)
    parser.add_argument(
        "--claims",
        action="store_true",
        help="inspect a verified offline extraction page from stdin",
    )
    parser.add_argument(
        "--coverage",
        action="store_true",
        help="status only: reconcile expected field chunks against the read-only ledger",
    )
    parser.add_argument(
        "--failures",
        action="store_true",
        help="status only: read a verified failure page using a JSON request on stdin",
    )
    parser.add_argument("--sync-report", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--tokenizer-preflight", action="store_true")
    parser.add_argument("--all-vectors", action="store_true")
    parser.add_argument("--rule-preflight", action="store_true")
    parser.add_argument("--stages", default="lexical,embed,extract")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--max-tokens", type=int, default=8192)
    parser.add_argument("--rate", type=parse_rate, default=0)
    parser.add_argument("--stop-after", type=int)
    parser.add_argument("--approved-gateway", action="store_true")
    parser.add_argument("--judge-limit", type=int, default=0)
    parser.add_argument("--export", action="store_true")
    for k in ("job", "snapshot", "since", "index-version"):
        parser.add_argument("--" + k)
    try:
        args, supplied = parser.parse_explicit(sys.argv[1:])
        validate_command(args, supplied)
        result = run(args)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return int(
            result.get("status", "SUCCESS") != "SUCCESS"
            or result.get("ledger_complete") is False
            or result.get("source_changed") is True
            or result.get("state") == "FAILED"
        )
    except Exception as error:  # noqa: BLE001 - sanitize failures at the public boundary
        print(
            json.dumps({"status": "REJECTED", "reason": type(error).__name__}),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
