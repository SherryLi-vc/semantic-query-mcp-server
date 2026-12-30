"""Offline development controls, not an independent benchmark or a release gate."""

import argparse
import json
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from src.semantic_query.dataset_profile import check, load_profile
from src.semantic_query.evaluation import evaluate_results
from src.semantic_query.field_scores import score_labels
from src.semantic_query.field_search import search
from src.semantic_query.field_store import Store

from .field_benchmark import collect
from .offline_guard import guard

ROOT = Path(__file__).resolve().parents[1] / "examples/fields"


def fixture(name):
    return json.loads((ROOT / "requests" / (name + ".json")).read_bytes())


def compare(s, request, limit):
    capture = collect(s, request, limit)
    rows = set(capture["scope"])
    snap = capture["snapshot"]
    candidates = {name: set(ids) for name, ids in capture["pools"].items()}
    for item in fixture("service-review"):
        s.amend(**item)
    final = search(s, **request)
    check(final["complete"] and snap == final["snapshot"])
    verdict = {r["id"]: r["status"] for r in final["results"]}
    gold = fixture("service-labels")
    check(rows == gold.keys() == verdict.keys())
    positive = {k for k, v in gold.items() if v == "MATCH"}
    metrics = {}
    for name, ids in candidates.items():
        reviewed = name == "review"
        found = {k for k in ids if verdict[k] == "MATCH"} if reviewed else ids
        metrics[name] = dict(
            evaluate_results(positive, ids, found),
            candidate_ids=sorted(ids),
            prediction="reviewed" if reviewed else "retrieval_only",
            unknown=sum(verdict[k] == "UNKNOWN" for k in ids) if reviewed else None,
            unfinished_fraction=1 - len(ids) / len(rows) if reviewed else 1.0,
            false_positive_labels={k: gold[k] for k in sorted(found - positive)},
        )
    return {
        "independent": False,
        "release_authorized": False,
        "limit": limit,
        "scope": len(rows),
        "snapshot": snap,
        "metrics": metrics,
        "complete_review": verdict,
        "complete_metrics": score_labels(gold, verdict, sorted(rows)),
        "limited_review_metrics": score_labels(
            gold,
            {
                k: (v if k in candidates["review"] else "PENDING")
                for k, v in verdict.items()
            },
            sorted(candidates["review"]),
        ),
        "disagreements": sorted(k for k in gold if gold[k] != verdict[k]),
    }


if __name__ == "__main__":
    sys.addaudithook(guard)
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets", required=True, type=Path)
    args = parser.parse_args()
    p = load_profile(ROOT / "profiles", "service")
    with (
        tempfile.TemporaryDirectory() as folder,
        closing(Store(ROOT / "data", folder, p, "sample", assets=args.assets)) as s,
    ):
        check(s.run()["status"] == "SUCCESS")
        s.verify(True)
        print(json.dumps(compare(s, fixture("service"), 4), indent=2, sort_keys=True))
