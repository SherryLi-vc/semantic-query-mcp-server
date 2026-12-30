"""Pinned candidate recall checks. No model judgments, writes or returned data."""

from hashlib import sha256

from .dataset_profile import check, decode
from .field_search import search
from .recall_contract import validate_samples
from .recall_proof import prove_recall
from .recall_receipt import seal_recall, verify_recall
from .runtime_source import RUNTIME_SOURCE_SHA256
from .scope_proof import digest


def read_samples(profile, raw):
    check(type(raw) is bytes and 0 < len(raw) <= 2 * 1024**2)
    check(sha256(raw).hexdigest() == profile.recall_sha256)
    samples = decode(raw.decode("utf-8"))
    fields = [name for name, spec in profile.fields.items() if "embed" in spec.stages]
    validate_samples(samples, fields=fields, temporal=profile.temporal is not None)
    return samples


def _probe(store, sample, snap):
    field = sample["field"]
    plan = {
        "predicates": [{"id": "probe", "field": field, "text": sample["text"]}],
        "expression": "probe",
    }
    result = search(
        store,
        plan,
        lanes=["embed"],
        trace_routes=True,
        time_view=sample.get("time_view"),
    )
    check(
        result["snapshot"] == snap
        and result["index_version"] == store.p.index_version
        and not result["lag"]
    )
    check(
        not result["judgment_attempts"]
        and not result["counts"]["ERROR"]
        and not result["counts"]["STALE"]
    )
    traces = []
    for row in result["results"]:
        if row["route_evidence"]:
            (trace,) = row["route_evidence"]
            check(
                trace["lane"] == "embed"
                and trace["field"] == field
                and trace["record_id"] == row["id"]
            )
            traces.append(trace)
    check(len(traces) == result["scored"] == result["vector_counts"]["probe"])
    traces.sort(key=lambda t: (-t["score"], t["record_id"]))
    check(all(t["rank"] == i for i, t in enumerate(traces, 1)))
    return prove_recall(
        result["coverage"]["expected_ids"],
        [t["record_id"] for t in traces],
        sample["expected_ids"],
        limit=sample["limit"],
    )


def probe_samples(store, samples, snap):
    return {
        "sha256": store.p.recall_sha256,
        "probes": [_probe(store, s, snap) for s in samples],
    }


def _binding(store, snap):
    return {
        "scope": store.scope,
        "profile": digest([store.p.model_dump(), RUNTIME_SOURCE_SHA256]),
        "snapshot": snap,
        "pin": store.p.recall_sha256,
    }


def save_receipt(store, snap, summary):
    check(store.db.in_transaction and summary["sha256"] == store.p.recall_sha256)
    raw = seal_recall(summary["probes"], **_binding(store, snap))
    store.db.execute(
        "insert or replace into meta values(?,?)",
        ("recall:" + store.p.index_version, raw),
    )
    check_receipt(store, snap)


def check_receipt(store, snap):
    v = store.p.index_version
    row = store.db.execute(
        "select snap, verified from versions where v=?", (v,)
    ).fetchone()
    check(row and row[0] == row[1] == snap)
    verify_recall(store.meta("recall:" + v), **_binding(store, snap))
