"""Capture retrieval before review, freeze reviewed decisions, then unseal gold."""

import argparse
import json
import sys
from contextlib import closing

from src.semantic_query.benchmark_binding import validate_binding
from src.semantic_query.benchmark_errors import error_groups
from src.semantic_query.benchmark_pool import validate_pool
from src.semantic_query.benchmark_projection import ordered_sources
from src.semantic_query.candidate_steps import candidate_steps
from src.semantic_query.dataset_profile import check, decode
from src.semantic_query.evaluation import evaluate_results
from src.semantic_query.expansion_limits import validate_limits
from src.semantic_query.field_scores import score_labels
from src.semantic_query.field_search import fuse, search
from src.semantic_query.paired_hits import paired
from src.semantic_query.rank_boundary import rank_boundary
from src.semantic_query.rank_channels import validate_channels
from src.semantic_query.rank_positions import decode_positions, encode_positions
from src.semantic_query.scope_proof import digest

from .field_audit import checked_plan, freeze, score
from .offline_guard import guard
from .sq import configured

HYBRID = ("lexical", "term", "embed")
LANES = {
    "fts": ("lexical",),
    "dense": ("embed",),
    "hybrid": HYBRID,
    "attributes": (*HYBRID, "attribute"),
}
FLAGS = {"release_authorized": False, "independence_verified": False}


def literal(db, text, phrase):
    check("\0" not in phrase and (text is None or "\0" not in text))
    quoted = phrase.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return db.execute(
        "SELECT ? LIKE ? ESCAPE '!'", (text, "%" + quoted + "%")
    ).fetchone()[0]


def source_pin(results, scope):
    return digest(["benchmark-visible-v2", ordered_sources(results, scope)])


def capture_binding(profile, plan, rows, baseline, scope, visible):
    # Mirror the authorized export projection, including redaction of hidden links.
    projection = []
    for item in baseline["results"]:
        rid = item["id"]
        original = rows[rid].copy()
        if profile.temporal:
            original[profile.temporal.replaces] = visible[rid]
        projection.append(
            {
                "id": rid,
                "revision": item["revision"],
                "temporal": item["temporal"],
                "original": original,
            }
        )
    # Omit free text. query_sha256 already commits to the original full query.
    audit_plan = {
        "expression": (
            {"and": list(plan["expression"]["and"])}
            if isinstance(plan["expression"], dict)
            else plan["expression"]
        ),
        "predicates": [dict(pred, text=pred["id"]) for pred in plan["predicates"]],
    }
    binding = {
        "dataset": profile.dataset,
        "sources_sha256": source_pin(projection, scope),
        "plan": audit_plan,
        "event_keys": dict(profile.event_keys),
    }
    validate_binding(binding)
    return binding


def replay_rankings(capture):
    """Recompute every fused top-k from the sealed, pre-review channel order."""
    proof=capture["ranking"]
    check(type(proof) is dict and set(proof)=={"channels","positions"})
    channels,positions=proof["channels"],proof["positions"]
    groups=decode_positions(capture["scope"],positions)
    ids=[p["id"] for p in capture["binding"]["plan"]["predicates"]]
    validate_channels(ids,channels,positions)
    for name,lanes in LANES.items():
        inputs=[group for (_,lane),group in zip(channels,groups,strict=True) if lane in lanes]
        scores=fuse(inputs,capture["encoder"]=="fastembed")
        prefix=sorted(scores,key=lambda rid:(-scores[rid],rid))[:capture["limit"]]
        check(sorted(prefix)==capture["pools"][name])
    check(capture["pools"]["review"]==capture["pools"]["hybrid"])
    return groups


def collect(store, request, limit, *, boundaries=None, ranked=False):
    """Only allow single predicates or flat conjunctions for the SQL control."""
    check(type(request) is dict and set(request) <= {"plan", "filters", "time_view"})
    check(type(limit) is int and 0 < limit <= 100000)
    with store.read_window():
        check(not store.db.execute("select 1 from edits").fetchone())
        rows, snap, _, _ = store.current()
        clock = store.p.temporal
        if clock:
            view = request["time_view"]
            check(view["known_at"] <= view["at"])
            check(
                all(
                    row[clock.occurred] <= view["at"]
                    and row[clock.recorded] <= view["known_at"]
                    for row in rows.values()
                )
            )
        visible = {}
        check(type(ranked) is bool)
        channels, groups = [], []
        def record(pid,lane,ids):
            channels.append([pid,lane])
            groups.append(ids)
        baseline = search(store, **request, on_links=visible.update,on_ranking=record if ranked else None)
        plan = request["plan"]
        preds = plan["predicates"]
        ids = [p["id"] for p in preds]
        check(plan["expression"] == ({"and": ids} if len(ids) > 1 else ids[0]))
        for p in preds:
            check(
                {"embed", "lexical", "extract"}
                <= set(store.p.fields[p["field"]].stages)
            )
        scope = sorted(baseline["coverage"]["expected_ids"])
        check(scope and not baseline["lag"] and baseline["snapshot"] == snap)
        pools = {
            "sql_like": [
                k
                for k in scope
                if all(literal(store.db, rows[k][p["field"]], p["text"]) for p in preds)
            ]
        }
        for name, lanes in LANES.items():
            result = search(
                store, **request, mode="fast", limit=limit, lanes=list(lanes)
            )
            check(
                result["snapshot"] == snap
                and not result["lag"]
                and result["epoch"] == baseline["epoch"]
            )
            check(sorted(result["coverage"]["expected_ids"]) == scope)
            check(not any(result["counts"][k] for k in ("ERROR", "STALE")))
            pools[name] = result["coverage"]["candidate_ids"]
            if boundaries is not None:
                ranked_rows = result["results"]
                boundaries[name] = rank_boundary(ranked_rows, limit=limit)
                check(sorted(r["id"] for r in ranked_rows) == scope)
                check(
                    sorted(r["id"] for r in ranked_rows if r["candidate"])
                    == sorted(pools[name])
                )
                boundaries[name]["ranking_sha256"] = digest(
                    [[r["id"], r["score"]] for r in ranked_rows]
                )
        check(store.current()[1] == snap and store.meta("epoch") == baseline["epoch"])
        capture = {
            **FLAGS,
            "version": 3 if ranked else 2,
            "binding": capture_binding(store.p, plan, rows, baseline, scope, visible),
            "snapshot": snap,
            "query_sha256": baseline["query_sha256"],
            "index_version": baseline["index_version"],
            "encoder": store.p.pipeline.encoder,
            "limit": limit,
            "scope": scope,
            "pools": validate_pool(scope, pools, limit),
        }
        if ranked:
            capture["ranking"]={"channels":channels,"positions":encode_positions(scope,groups)}
            replay_rankings(capture)
        return capture


def sweep(store, request, limits):
    """Reject any change of ranking or scope between independent searches."""
    limits = validate_limits(limits)
    initial = None
    steps = []
    for limit in limits:
        boundary = {}
        capture = collect(store, request, limit, boundaries=boundary)
        check(capture["limit"] == limit)
        common = digest(
            [
                {k: v for k, v in capture.items() if k not in ("limit", "pools")},
                {k: boundary[k]["ranking_sha256"] for k in LANES},
            ]
        )
        if steps:
            check(common == initial)
        else:
            initial = common
        steps.append(
            {
                "capture": capture,
                "capture_sha256": digest(capture),
                "boundary": boundary,
            }
        )
    added = candidate_steps(
        steps[0]["capture"]["scope"],
        [(x["capture"]["limit"], x["capture"]["pools"]) for x in steps],
    )
    for step, delta in zip(steps, added, strict=True):
        step["added"] = delta
    return steps


def verify_capture(capture, pin):
    check(
        digest(capture) == pin
        and type(capture["version"]) is int
        and capture["version"] in (1, 2, 3)
    )
    check(
        set(capture)
        == {
            *FLAGS,
            *({"binding"} if capture["version"] >= 2 else set()),
            *({"ranking"} if capture["version"] == 3 else set()),
            "version",
            "snapshot",
            "query_sha256",
            "index_version",
            "encoder",
            "limit",
            "scope",
            "pools",
        }
    )
    if capture["version"] >= 2:
        binding = capture["binding"]
        validate_binding(binding)
        plan = checked_plan(binding["plan"])
        check(all(pred["text"] == pred["id"] for pred in plan["predicates"]))
    check(capture["encoder"] in ("fixture", "fastembed"))
    pools = capture["pools"]
    check(capture["limit"] <= 100000 and capture["scope"] == sorted(capture["scope"]))
    check(
        validate_pool(
            capture["scope"],
            {k: v for k, v in pools.items() if k != "review"},
            capture["limit"],
        )
        == pools
    )
    check(all(capture[k] is False for k in FLAGS))
    if capture["version"]==3:
        replay_rankings(capture)


def check_pair(capture, receipt):
    check(receipt["mode"] == "complete" and not receipt["lag"])
    check(receipt["candidates"] == capture["scope"])
    check(
        all(
            receipt[k] == capture[k]
            for k in ("snapshot", "query_sha256", "index_version")
        )
    )


def seal(capture, export, pin):
    verify_capture(capture, pin)
    check(capture["version"] >= 2)
    binding = capture["binding"]
    check(source_pin(export["results"], capture["scope"]) == binding["sources_sha256"])
    # Benchmark labels are joined by ID. Normalize this unordered evaluation
    # set only, never the wire pages or the standalone audit input.
    check(export["mode"] == "complete")
    check(
        all(
            type(row["score"]) in (int, float) and type(row["id"]) is str
            for row in export["results"]
        )
    )
    ordered = sorted(export["results"], key=lambda row: (-row["score"], row["id"]))
    receipt = freeze(
        dict(export, results=ordered),
        plan=binding["plan"],
        dataset=binding["dataset"],
        event_keys=binding["event_keys"],
    )
    check_pair(capture, receipt)
    return {**FLAGS, "capture": capture, "capture_sha256": pin, "receipt": receipt}


def paired_hits(gold, pools, verdict):
    """Compare positive selections on the same full cohort, including unfinished rows."""
    predicted = {k: set(v) for k, v in pools.items()}
    predicted["complete"] = {
        rid for rid, status in verdict.items() if status == "MATCH"
    }
    predicted["review"] &= predicted["complete"]
    return {
        left + "_to_" + right: paired(gold, predicted[left], predicted[right])
        for left, right in (
            ("sql_like", "hybrid"),
            ("fts", "hybrid"),
            ("dense", "hybrid"),
            ("hybrid", "attributes"),
            ("hybrid", "review"),
            ("review", "complete"),
            ("sql_like", "complete"),
        )
    }


def compare(bundle, labels, bundle_pin, label_pin):
    check(digest(bundle) == bundle_pin)
    check(
        set(bundle) == {*FLAGS, "capture", "capture_sha256", "receipt"}
        and all(bundle[k] is False for k in FLAGS)
    )
    capture = bundle["capture"]
    verify_capture(capture, bundle["capture_sha256"])
    receipt = bundle["receipt"]
    check_pair(capture, receipt)
    complete = score(receipt, labels, digest(receipt), label_pin)
    gold = labels["gold"]
    verdict = receipt["outcomes"]
    positive = {k for k, v in gold.items() if v == "MATCH"}
    metrics = {}
    for name, ids in capture["pools"].items():
        chosen = set(ids)
        if name == "review":
            restricted = {
                k: v if k in chosen else "PENDING" for k, v in verdict.items()
            }
            metrics[name] = {
                "prediction": "reviewed_subset",
                "metrics": score_labels(gold, restricted, ids),
                "errors": error_groups(gold, restricted, ids),
            }
        else:
            metrics[name] = {
                "prediction": "retrieval_only",
                "metrics": evaluate_results(positive, chosen, chosen),
                "false_positive_labels": {
                    k: gold[k] for k in sorted(chosen - positive)
                },
            }
    return {
        **FLAGS,
        "capture_version": capture["version"],
        "bundle_sha256": bundle_pin,
        "labels_sha256": label_pin,
        "encoder": capture["encoder"],
        "limit": capture["limit"],
        "scope": len(gold),
        "routes": metrics,
        "paired_hits": paired_hits(gold, capture["pools"], verdict),
        "complete": complete["metrics"],
        "complete_errors": error_groups(gold, verdict, capture["scope"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="op", required=True)
    take = sub.add_parser("collect")
    take.add_argument("--profile", required=True)
    take.add_argument("--ranked",action="store_true",help="Capture v3 pre-review rankings for offline scoring")
    take.add_argument("--limit", type=int, required=True)
    series = sub.add_parser("sweep")
    series.add_argument("--profile", required=True)
    series.add_argument("--limits", type=int, nargs="+", required=True)
    sub.add_parser("freeze").add_argument("--capture-pin", required=True)
    final = sub.add_parser("score")
    final.add_argument("--bundle-pin", required=True)
    final.add_argument("--label-pin", required=True)
    args = parser.parse_args()
    try:
        maximum = 65536 if args.op in ("collect", "sweep") else 128 * 1024**2
        raw = sys.stdin.buffer.read(maximum + 1)
        check(len(raw) <= maximum)
        data = decode(raw)
        if args.op in ("collect", "sweep"):
            with closing(configured(args.profile, readonly=True)) as store:
                if args.op == "sweep":
                    result = {**FLAGS, "steps": sweep(store, data, args.limits)}
                else:
                    capture = collect(store, data, args.limit,ranked=args.ranked)
                    result = {"capture": capture, "capture_sha256": digest(capture)}
        elif args.op == "freeze":
            check(set(data) == {"capture", "export"})
            bundle = seal(data["capture"], data["export"], args.capture_pin)
            result = {"bundle": bundle, "bundle_sha256": digest(bundle)}
        else:
            check(set(data) == {"bundle", "labels"})
            result = compare(
                data["bundle"], data["labels"], args.bundle_pin, args.label_pin
            )
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return 0
    except Exception:  # noqa: BLE001 - untrusted evaluation data must not appear on stderr
        print("Rejected benchmark input or unavailable local index", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.addaudithook(guard)
    sys.exit(main())
