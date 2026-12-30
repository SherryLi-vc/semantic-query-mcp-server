"""Synthetic capacity only. The expected hits are injected control data, never gold."""

import argparse
import hashlib
import json
import math
import os
import platform
import resource
import statistics
import tempfile
import time
from contextlib import closing
from pathlib import Path

from src.semantic_query.dataset_profile import load_profile
from src.semantic_query.export_receipt import check_export
from src.semantic_query.field_api import FieldService
from src.semantic_query.field_fingerprint import ResultFingerprint
from src.semantic_query.field_search import search
from src.semantic_query.field_store import Store
from src.semantic_query.scope_proof import digest

from .offline_guard import guard


def record_hash(items):
    result = hashlib.sha256()
    for item in items:
        result.update(
            json.dumps(
                item, sort_keys=True, allow_nan=False, separators=(",", ":")
            ).encode()
            + b"\n"
        )
    return result.hexdigest()


def page_proof(api, first, full, size):
    page = first
    seen = set()
    offset = 0
    durations = []
    fingerprint = ResultFingerprint()
    while True:
        items = page["results"]
        end = offset + len(items)
        if (
            not items
            or len(items) > size
            or items != full["results"][offset:end]
            or any(
                page.get(k) != full.get(k)
                for k in (
                    "snapshot",
                    "query_id",
                    "index_version",
                    "query_sha256",
                    "coverage_sha256",
                    "counts",
                    "scope",
                    "route_widths",
                    "embed_contexts",
                )
            )
        ):
            raise ValueError("page drift")
        fingerprint.update(items)
        cursor = page["cursor"]
        offset = end
        if cursor is None:
            if offset != full["scope"] or offset != len(full["results"]):
                raise ValueError("missing final page")
            break
        if cursor in seen or len(items) != size or offset >= full["scope"]:
            raise ValueError("invalid page sequence")
        seen.add(cursor)
        start = time.perf_counter()
        page = api.page(full["query_id"], cursor=cursor, size=size)
        durations.append(time.perf_counter() - start)
    start = time.perf_counter()
    proof = api.page(full["query_id"], proof_only=True)
    proof_s = time.perf_counter() - start
    check_export(
        proof,
        query_id=first["query_id"],
        snapshot=first["snapshot"],
        scope=offset,
        header_sha256=digest(
            {
                k: v
                for k, v in first.items()
                if k not in ("results", "cursor", "coverage")
            }
        ),
        rows_sha256=fingerprint.finish(offset),
    )
    return {
        "proof_s": proof_s,
        "proof_bytes": len(
            json.dumps(proof, sort_keys=True, separators=(",", ":")).encode()
        ),
        "ordered_rows_sha256": proof["rows_sha256"],
        "page_size": size,
        "pages": 1 + len(seen),
        "paged_rows": offset,
        "continuation_s": sum(durations),
        "continuation_p50_s": statistics.median(durations) if durations else None,
        "continuation_p95_s": statistics.quantiles(
            durations, n=100, method="inclusive"
        )[94]
        if len(durations) > 1
        else None,
    }


def paired_readers(api, q, full, size):
    """Submit two jobs then traverse both cursors concurrently against a known export."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    start = time.perf_counter()
    keys = [api.begin(q, size=size, background=True)["query_id"] for _ in range(2)]
    if len(set(keys)) != 2:
        raise ValueError("duplicate job")
    first = {}
    observed = [[], []]
    ready = [0.0, 0.0]
    while len(first) < 2:
        if time.perf_counter() - start > 600:
            raise TimeoutError("background query did not finish")
        for i, key in enumerate(keys):
            if key in first:
                continue
            page = api.page(key, size=size)
            if page["state"] == "DONE":
                first[key] = page
                ready[i] = time.perf_counter() - start
            elif page["state"] in ("RUNNING", "QUEUED"):
                phase = page["progress"]["phase"]
                if not observed[i] or observed[i][-1] != phase:
                    observed[i].append(phase)
            else:
                raise ValueError("unexpected query state")
        if len(first) < 2:
            time.sleep(0.05)
    barrier = Barrier(2, timeout=30)

    def verify(key):
        barrier.wait()
        return page_proof(api, first[key], dict(full, query_id=key), size)

    paging_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = list(pool.map(verify, keys))
    return {
        "submitted": 2,
        "worker_threads": 1,
        "page_readers": 2,
        "observed_phases": observed,
        "first_page_s": ready,
        "paging_wall_s": time.perf_counter() - paging_start,
        "checks": receipts,
    }


def mixed_readers(store, q, full, size, rounds):
    """Race complete and limited queries and page immediately upon each first result."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    if type(rounds) is not int or not 1 <= rounds <= 10 or full["scope"] < 2:
        raise ValueError("invalid mixed load")
    limit = min(50, full["scope"] // 2)
    requests = [q, dict(q, mode="fast", limit=limit)]
    with closing(FieldService(store)) as control:
        key = control.begin(requests[1], size=size)["query_id"]
        fast = control.page(key, export=True)
    if (
        full["mode"] != "complete"
        or fast["mode"] != "fast"
        or fast["scope"] != full["scope"]
        or fast["snapshot"] != full["snapshot"]
        or fast["candidates"] != limit
        or fast["counts"]["PENDING"] != full["scope"] - limit
        or fast["coverage_sha256"] == full["coverage_sha256"]
    ):
        raise ValueError("expected distinct controls")
    controls = [full, fast]
    spans = {}

    class Measured(FieldService):
        def _execute(self, key, request, progress):
            start = time.perf_counter()
            result = super()._execute(key, request, progress)
            spans[key] = (start, time.perf_counter())
            return result

    def run(api, barrier, i):
        barrier.wait()
        start = time.perf_counter()
        first = api.begin(requests[i], size=size)
        ready = time.perf_counter()
        key = first["query_id"]
        entered, finished = spans[key]
        if (
            first["mode"] != controls[i]["mode"]
            or first["counts"] != controls[i]["counts"]
        ):
            raise ValueError("mixed query drift")
        receipt = page_proof(api, first, dict(controls[i], query_id=key), size)
        end = time.perf_counter()
        return (
            key,
            start,
            ready,
            end,
            {
                "mode": first["mode"],
                "admission_and_queue_s": entered - start,
                "execution_s": finished - entered,
                "first_page_s": ready - start,
                "end_to_end_s": end - start,
                **receipt,
            },
        )

    samples = []
    walls = []
    with closing(Measured(store)) as api, ThreadPoolExecutor(max_workers=2) as pool:
        for _ in range(rounds):
            barrier = Barrier(2, timeout=30)
            futures = [pool.submit(run, api, barrier, i) for i in range(2)]
            pair = [f.result(timeout=600) for f in futures]
            if len(spans) != len(samples) + 2:
                raise ValueError("reused job")
            walls.append(max(r[3] for r in pair) - min(r[1] for r in pair))
            for i, (key, start, ready, end, report) in enumerate(pair):
                other_start, other_end = spans[pair[1 - i][0]]
                if max(spans[key][0], other_start) < min(spans[key][1], other_end):
                    raise ValueError("unexpected parallel computation")
                report["paging_during_other_execution_s"] = max(
                    0.0, min(end, other_end) - max(ready, other_start)
                )
                samples.append(report)
                api.forget(key)
    metrics = {}
    for k in ("admission_and_queue_s", "first_page_s", "end_to_end_s"):
        values = [r[k] for r in samples]
        metrics[k] = {
            "p50": statistics.median(values),
            "p95": statistics.quantiles(values, n=100, method="inclusive")[94],
        }
    return {
        "clients": 2,
        "worker_threads": 1,
        "fast_limit": limit,
        "wall_s": walls,
        "samples": samples,
        "latency": metrics,
        "verified_queries_per_s": len(samples) / sum(walls),
        "verified_rows_per_s": sum(r["paged_rows"] for r in samples) / sum(walls),
        "overlap_observed": any(
            r["paging_during_other_execution_s"] > 0 for r in samples
        ),
    }


def check_mixed(result):
    """Recompute the mixed run summaries and cross-check complete exports."""
    from src.semantic_query.load_summary import paired_load

    run = result["mixed"]
    samples = run["samples"]
    for k, expected in (
        ("clients", 2),
        ("worker_threads", 1),
        ("fast_limit", min(50, result["records"] // 2)),
    ):
        if type(run[k]) is not int or run[k] != expected:
            raise ValueError("mixed workload mismatch")
    for field in ("verified_queries_per_s", "verified_rows_per_s"):
        value = run[field]
        if type(value) is not float or not math.isfinite(value) or value <= 0:
            raise ValueError("invalid measured throughput")
    if type(run["overlap_observed"]) is not bool:
        raise ValueError("invalid overlap flag")
    keys = (
        "mode",
        "paged_rows",
        "pages",
        "admission_and_queue_s",
        "execution_s",
        "first_page_s",
        "end_to_end_s",
        "paging_during_other_execution_s",
    )
    calculated = paired_load(
        [{k: r[k] for k in keys} for r in samples],
        run["wall_s"],
        scope=result["records"],
        page_size=result["page_size"],
    )
    if any(
        digest(calculated[k]) != digest(run[k])
        for k in ("latency", "overlap_observed", "verified_queries_per_s")
    ) or not math.isclose(
        calculated["verified_rows_per_s"], run["verified_rows_per_s"], rel_tol=1e-12
    ):
        raise ValueError("invalid mixed load summary")
    fingerprints = {}
    for row in samples:
        key = row["mode"]
        stamp = row["ordered_rows_sha256"]
        if (
            type(stamp) is not str
            or len(stamp) != 64
            or any(c not in "0123456789abcdef" for c in stamp)
        ):
            raise ValueError("invalid ordered result fingerprint")
        if (
            row["page_size"] != result["page_size"]
            or fingerprints.setdefault(key, row["ordered_rows_sha256"])
            != row["ordered_rows_sha256"]
        ):
            raise ValueError("mixed page mismatch")
    if (
        fingerprints["complete"] != result["ordered_rows_sha256"]
        or fingerprints["fast"] == fingerprints["complete"]
    ):
        raise ValueError("invalid mixed reference")
    return calculated


def ordinary_hash(items):
    return record_hash(
        {k: v for k, v in item.items() if k != "route_evidence"} for item in items
    )


def group_proof(api, first, full, size):
    import asyncio

    from .field_client import group_pages
    from .offline_loop import PipeLoop

    class Local:
        pages = 0
        proofs = 0

        async def call_tool(self, tool, args):
            if tool != "field_page":
                raise ValueError("unexpected search")
            if args.get("proof_only"):
                self.proofs += 1
            else:
                self.pages += 1
            return None, api.page(**args)

    client = Local()
    totals = {}
    with asyncio.Runner(loop_factory=PipeLoop) as runner:
        for group in full["counts"]:
            page = runner.run(group_pages(client, first, group, size))
            expected = [
                r for r in full["results"] if (r["status"] or r["execution"]) == group
            ]
            if page["results"] != expected:
                raise ValueError("group differs from ordered export")
            totals[group] = len(expected)
    if totals != full["counts"] or sum(totals.values()) != full["scope"]:
        raise ValueError("group count mismatch")
    return {"counts": totals, "pages": client.pages, "proofs": client.proofs}


def measure(
    n,
    assets,
    repeats,
    profile_export=False,
    trace=False,
    *,
    route_evidence=False,
    page_size=None,
    paired=False,
    unique_texts=False,
    groups=False,
    mixed_rounds=0,
):
    if (
        type(mixed_rounds) is not int
        or not 0 <= mixed_rounds <= 10
        or mixed_rounds
        and not page_size
    ):
        raise ValueError("mixed load requires paging and up to ten rounds")
    if groups and not page_size:
        raise ValueError("groups need --page-size")
    if paired and not page_size:
        raise ValueError("paired readers need --page-size")
    if (route_evidence or page_size is not None) and not profile_export:
        raise ValueError("requires --profile-export")
    if page_size is not None and not 1 <= page_size <= 200:
        raise ValueError("invalid page size")
    peaks = {}

    def mark(name):
        peaks[name] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    fixtures = Path(__file__).resolve().parents[1] / "examples/fields"
    p = load_profile(fixtures / "profiles", "service")
    q = json.loads((fixtures / "requests/service.json").read_bytes())
    if route_evidence:
        q["trace_routes"] = True
    template = json.loads((fixtures / "data/service.jsonl").read_text().splitlines()[0])
    corrections = json.loads((fixtures / "requests/service-review.json").read_bytes())[
        :2
    ]

    def timed(fn):
        start = time.perf_counter()
        result = fn()
        return time.perf_counter() - start, result

    with tempfile.TemporaryDirectory() as state, tempfile.TemporaryDirectory() as data:
        source = Path(data) / p.source

        def write(updated):
            with source.open("w") as out:
                for i in range(n):
                    row = dict(template, id=str(i))
                    if unique_texts:
                        # Vary the index input without changing the controlled
                        # evidence offsets. No identifiers are sent to a model service.
                        for field in p.fields:
                            row[field] += f" [{i:05d}]"
                    if updated and i == n - 1:
                        row.update(rev=2, description="另一个描述")
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")

        write(False)
        s = Store(data, state, p, "sample", assets=assets)
        mark("loaded")
        build, job = timed(lambda: s.run(batch=512, tokens=32768))
        if job["status"] != "SUCCESS":
            raise ValueError("build failed")
        mark("built")
        verification, _ = timed(lambda: s.verify(True))
        mark("verified")
        rows = s.current()[0]
        distinct = len({row[f] for row in rows.values() for f in p.fields})
        if unique_texts and distinct != n * len(p.fields):
            raise ValueError("duplicate synthetic input")
        with s.writer(), s.db:
            for rid in rows:
                for item in corrections:
                    s._amend(rows, rid, item["field"], item["items"])
        mark("reviewed")
        times = []
        extra = {}
        for _ in range(repeats + 1):
            duration, res = timed(lambda: search(s, **q))
            if (
                res["scored"] != n
                or res["counts"]["MATCH"] != n
                or {x["id"] for x in res["results"]} != rows.keys()
            ):
                raise ValueError("coverage")
            if not times:
                mark("first")
                extra["rows_sha256"] = record_hash(res["results"])
                if route_evidence:
                    extra["ordinary_rows_sha256"] = ordinary_hash(res["results"])
                extra["coverage_sha256"] = res["coverage_sha256"]
            times.append(duration)
            del res
        mark("warm")
        if trace:
            import gc
            import tracemalloc

            def traced(fn):
                gc.collect()
                tracemalloc.start()
                try:
                    records = fn()
                    current, peak = tracemalloc.get_traced_memory()
                    return records, {"retained_bytes": current, "peak_bytes": peak}
                finally:
                    tracemalloc.stop()

            sample, extra["query_heap"] = traced(lambda: search(s, **q))
            if record_hash(sample["results"]) != extra["rows_sha256"]:
                raise ValueError("unstable ranking")
            del sample
        if profile_export:
            with closing(FieldService(s)) as api:
                first_s, first = timed(lambda: api.begin(q, size=page_size or 50))
                mark("page")
                export_s, full = timed(lambda: api.page(first["query_id"], export=True))
                mark("export")
                if trace:
                    sample, extra["export_heap"] = traced(
                        lambda: api.page(first["query_id"], export=True)
                    )
                    if sample != full:
                        raise ValueError("unstable export")
                    del sample
                if (
                    len(full["results"]) != n
                    or full["results"][: page_size or 50] != first["results"]
                    or full["coverage_sha256"] != extra["coverage_sha256"]
                    or any(r["original"] != rows[r["id"]] for r in full["results"])
                    or record_hash(
                        {k: v for k, v in r.items() if k != "original"}
                        for r in full["results"]
                    )
                    != extra["rows_sha256"]
                ):
                    raise ValueError("export differs from direct search")
                extra.update(
                    first_page_s=first_s,
                    export_s=export_s,
                    export_sha256=record_hash(full["results"]),
                    export_records=n,
                )
                if route_evidence:
                    from src.semantic_query.field_routes import verify_export

                    verify_export(full)
                    extra["witnesses"] = sum(
                        len(r["route_evidence"]) for r in full["results"]
                    )
                    extra["ordinary_export_sha256"] = ordinary_hash(full["results"])
                    if extra["witnesses"] < n:
                        raise ValueError("missing witnesses")
                if page_size:
                    extra.update(page_proof(api, first, full, page_size))
                    mark("paged")
                    if groups:
                        extra["group_s"], extra["groups"] = timed(
                            lambda: group_proof(api, first, full, page_size)
                        )
                        mark("groups")
                if paired:
                    api.forget(first["query_id"])
                    extra["paired_readers"] = paired_readers(api, q, full, page_size)
                    mark("paired")
                if mixed_rounds:
                    api.forget(first["query_id"])
                    extra["mixed"] = mixed_readers(s, q, full, page_size, mixed_rounds)
                    mark("mixed")
                del full
        write(True)
        latency, update = timed(
            lambda: s.run(since=job["snap"], batch=512, tokens=32768)
        )
        if update["status"] != "SUCCESS" or update["computed"] != 3:
            raise ValueError("incremental drift")
        mark("sync")
        s.close()
        warm = times[1:]
        return {
            "records": n,
            "columns": 2,
            "cold_first_query_s": times[0],
            "warm_s": warm,
            "p50_s": statistics.median(warm),
            "p95_s": statistics.quantiles(warm, n=100, method="inclusive")[94],
            "index_s": build,
            "verify_s": verification,
            "sync_s": latency,
            "incremental_parts": update["computed"],
            "failed": len(job["failed"]),
            "embedding_batches": job["calls"],
            "query_embeddings": (
                1
                + repeats
                + int(profile_export)
                + int(trace)
                + 2 * int(paired)
                + (1 + 2 * mixed_rounds if mixed_rounds else 0)
            )
            * 2,
            "rss_high_water": peaks,
            **extra,
            "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "scored": n,
            "controlled_hits": n,
            "external_calls": 0,
            "concurrency": 1,
            "api_cost": 0,
            "platform": platform.system(),
            "arch": platform.machine(),
            "cpu_count": os.cpu_count(),
            "batch": 512,
            "dimension": 384,
            "encoder": p.pipeline.version,
            "distinct_texts": distinct,
            "semantic_evaluation": False,
        }


def verify_pair(before, after):
    """Require identical workload and full result fingerprints, independent of timing."""
    keys = (
        "records",
        "columns",
        "batch",
        "dimension",
        "encoder",
        "concurrency",
        "distinct_texts",
        "embedding_batches",
        "query_embeddings",
        "incremental_parts",
        "rows_sha256",
        "coverage_sha256",
        "export_sha256",
    )
    for report in (before, after):
        if not (
            report["records"]
            == report["export_records"]
            == report["scored"]
            == report["controlled_hits"]
            and report["failed"] == report["external_calls"] == 0
        ):
            raise ValueError("incomplete capacity experiment")
        if not all(
            isinstance(report[key], str)
            and len(report[key]) == 64
            and len(bytes.fromhex(report[key])) == 32
            for key in keys
            if key.endswith("_sha256")
        ):
            raise ValueError("missing result digest")
    if any(before[k] != after[k] for k in keys):
        raise ValueError("workload or results changed")


if __name__ == "__main__":
    import sys

    sys.addaudithook(guard)
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument(
        "--count", type=int, choices=[3000, 16000, 30000], required=True
    )
    parser.add_argument("--profile-export", action="store_true")
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--route-evidence", action="store_true")
    parser.add_argument("--page-size", type=int)
    parser.add_argument("--unique-texts", action="store_true")
    parser.add_argument("--groups", action="store_true")
    parser.add_argument("--mixed-rounds", type=int, default=0)
    parser.add_argument("--paired", action="store_true")
    parser.add_argument(
        "--baseline",
        type=Path,
        help="Check an exported result against an earlier capacity report",
    )
    args = parser.parse_args()
    result = measure(
        args.count,
        args.assets,
        5,
        args.profile_export,
        args.trace,
        route_evidence=args.route_evidence,
        page_size=args.page_size,
        paired=args.paired,
        mixed_rounds=args.mixed_rounds,
        groups=args.groups,
        unique_texts=args.unique_texts,
    )
    if args.mixed_rounds:
        check_mixed(result)
    if args.baseline:
        baseline = json.loads(args.baseline.read_bytes())
        if args.route_evidence and "ordinary_rows_sha256" not in baseline:
            verify_pair(
                baseline,
                dict(
                    result,
                    rows_sha256=result["ordinary_rows_sha256"],
                    export_sha256=result["ordinary_export_sha256"],
                ),
            )
        else:
            verify_pair(baseline, result)
    print(
        json.dumps(
            result,
            sort_keys=True,
            indent=2,
        )
    )
