"""Replay detailed retrieval paths against a bound request without model calls."""

from collections import defaultdict

from src.semantic_query.dataset_profile import check
from src.semantic_query.field_pipeline import terms_for
from src.semantic_query.field_search import DEFAULT_LANES, fuse
from src.semantic_query.fusion_inputs import ordered_groups
from src.semantic_query.literal_witness import literal_witness
from src.semantic_query.phrase_projection import phrase_hits


def channels_for(profile, predicates, lanes):
    """Use query order, including synonym order, to reproduce float accumulation."""
    order = []
    phrases = []
    for pred in predicates:
        pid, field = pred["id"], pred["field"]
        spec = profile.fields[field]
        if "lexical" in spec.stages:
            for n, phrase in enumerate(terms_for(spec, pred)):
                lane = "term" if n else "lexical"
                if lane in lanes:
                    key = (pid, field, lane, phrase)
                    order.append(key)
                    phrases.append((*key, spec.chunk))
        if "attribute" in lanes:
            order.append((pid, field, "attribute", None))
        if "embed" in lanes and "embed" in spec.stages:
            order.append((pid, field, "embed", None))
    return order, phrases


def replay(export, profile, request):
    """Ranks are already checked against per-lane scores by verify_export."""
    lanes = request.get("lanes")
    order, phrases = channels_for(
        profile,
        request["plan"]["predicates"],
        DEFAULT_LANES if lanes is None else lanes,
    )
    groups = defaultdict(list)
    for row in export["results"]:
        observed = []
        for t in row["route_evidence"]:
            key = (t["predicate"], t["field"], t["lane"], t["phrase"])
            groups[key].append((row["id"], t["rank"]))
            if t["lane"] in ("lexical", "term"):
                observed.append(key)
        # An unavailable record need not have any paths. If a path was emitted
        # the search loop included this record for every requested channel.
        if not export["lag"] or row["routes"]:
            check(
                observed
                == phrase_hits(
                    row["original"], channels=phrases, locate=literal_witness
                )
            )
    ranked = ordered_groups(dict(groups), order=order)
    scores = fuse(ranked, profile.pipeline.encoder == "fastembed")
    check(all(row["score"] == scores.get(row["id"], 0) for row in export["results"]))
