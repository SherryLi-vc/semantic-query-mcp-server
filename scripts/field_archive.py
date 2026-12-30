"""Run or recheck a multi-field export against one authorized local index."""

import argparse
import asyncio
import io
import json
import os
import socket
import sys
from pathlib import Path

if __name__ == "__main__":
    if not (sys.flags.isolated and sys.dont_write_bytecode):
        sys.exit("Use -I -B")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.offline_guard import guard

    sys.addaudithook(guard)
    socket.has_ipv6 = False
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", SQ_QDRANT_MODE="memory")
    from scripts.offline_loop import OfflinePolicy

    asyncio.set_event_loop_policy(OfflinePolicy())

from scripts.field_audit import freeze
from scripts.field_client import expand, pages
from src.semantic_query.dataset_profile import check, decode
from src.semantic_query.expansion_limits import validate_limits
from src.semantic_query.field_host import local_client, pinned_store
from src.semantic_query.scope_proof import digest
from src.semantic_query.window_request import window_request
from src.semantic_query.window_totals import window_totals

MAX = 128 * 1024 * 1024


def certify(store, request, archive):
    check(type(archive) is dict and set(archive) == {"steps", "export", "release_authorized"})
    check(archive["release_authorized"] is False)
    check(type(request) is dict and "expand_from" not in request)
    check(set(request) <= {"plan", "filters", "mode", "limit", "time_view",
                           "lanes", "trace_routes", "timeline"})
    steps, export = archive["steps"], archive["export"]
    check(type(steps) is list and bool(steps) == ("expansion" in export))
    check(type(export) is dict)
    if steps:
        request = window_request(request, steps, export, validate_limits=validate_limits)
        attempts = window_totals(steps, export["scope"])
        keys = {"mode", "query_id", "candidates", "judged", "judgment_attempts", "counts",
                "complete", "recall_risk", "expansion", "coverage_sha256"}
        if "candidate_gaps" in export:
            keys.add("candidate_gaps")
        check(set(steps[-1]) == keys | {"limit"})
        check(digest({k: steps[-1][k] for k in keys}) == digest({k: export[k] for k in keys}))
    else:
        attempts = export["judgment_attempts"]
    check(type(attempts) is int and attempts >= 0)
    receipt = freeze(export, store=store, request=request)
    return dict(receipt=receipt, receipt_sha256=digest(receipt), windows=len(steps) or 1,
                judgment_attempts=attempts, release_authorized=False)


async def collect(server, store, request, args):
    check(type(request) is dict and "expand_from" not in request)
    options = dict(store=store, dataset=store.p.dataset, event_keys=store.p.event_keys,
                   paged_export=True)
    if args.expand:
        start, ceiling = args.expand
        return await expand(server, request, args.page_size, start=start, ceiling=ceiling,
                            complete=args.finish_complete, adaptive=args.adaptive,
                            record_ids=True, **options)
    check(not args.finish_complete and not args.adaptive)
    export = await pages(server, request, args.page_size, **options)
    return dict(steps=[], export=export, release_authorized=False)


def prepare_output(result, verify, *, limit):
    """Bound serialized UTF-8 before release. Never stream unverified fragments."""
    encoder = json.JSONEncoder(allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    with io.BytesIO() as buffer:
        for fragment in encoder.iterencode(result):
            chunk = fragment.encode("utf-8")
            check(buffer.tell() + len(chunk) + 1 <= limit)
            buffer.write(chunk)
        buffer.write(b"\n")
        payload = buffer.getvalue()
    verify(source=True)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    query = commands.add_parser("query", allow_abbrev=False)
    query.add_argument("--page-size", type=int, default=50)
    query.add_argument("--expand", type=int, nargs=2)
    query.add_argument("--finish-complete", action="store_true")
    query.add_argument("--adaptive", action="store_true")
    audit = commands.add_parser("audit", allow_abbrev=False)
    audit.add_argument("--archive-sha256", required=True)
    audit.add_argument("--request-sha256", required=True)
    args = parser.parse_args()
    limit = MAX if args.action == "audit" else 65536
    raw = sys.stdin.buffer.read(limit + 1)
    check(len(raw) <= limit)
    data = decode(raw)
    if args.action == "audit":
        check(type(data) is dict and set(data) == {"request", "archive"})
        check(digest(data["request"]) == args.request_sha256)
        check(digest(data["archive"]) == args.archive_sha256)
        with pinned_store(dict(os.environ)) as (store, verify, _):
            result = certify(store, **data)
            payload = prepare_output(result, verify, limit=MAX)
    else:
        with local_client(dict(os.environ)) as (server, store, verify):
            archive = asyncio.run(collect(server, store, data, args))
            certify(store, data, archive)
            result = dict(archive=archive, request_sha256=digest(data), archive_sha256=digest(archive))
            payload = prepare_output(result, verify, limit=MAX - len(raw) - 64)
    check(sys.stdout.buffer.write(payload) == len(payload))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("Offline field operation rejected")
