"""Retrieval provenance is separate from semantic evidence."""

from .context_window import extraction_window
from .dataset_profile import check
from .embedding_contexts import validate_contexts
from .evidence import validate_evidence
from .literal_witness import literal_witness
from .route_ledger import verify_routes


def span(text, start, end, width):
    return {
        "quote": text[start:end],
        "start": start,
        "end": end,
        "first_chunk": start // width,
        "last_chunk": (end - 1) // width,
    }


def verify_row(item, original, version, widths, contexts=None):
    if contexts is None:
        contexts = {}
    expected = {}
    check(("embedding_windows" in item) == bool(contexts))
    traces = item["route_evidence"]
    verify_routes(
        item["routes"],
        traces,
        record_id=item["id"],
        revision=item["revision"],
        index_version=version,
    )
    for trace in traces:
        f = trace["field"]
        text = original[f]
        width = widths[f]
        check(type(width) is int and 1 <= width <= 8192)
        for s in trace["spans"]:
            validate_evidence(
                "UNKNOWN",
                [
                    {
                        "source_id": f,
                        "quote": s["quote"],
                        "start": s["start"],
                        "end": s["end"],
                    }
                ],
                {f: text},
            )
            check(s == span(text, s["start"], s["end"], width))
            if trace["lane"] == "embed":
                check(
                    s["start"] % width == 0
                    and s["end"] == min(len(text), s["start"] + width)
                )
                if f in contexts:
                    pos, window = extraction_window(
                        text, start=s["start"], width=width, context=contexts[f]
                    )
                    check(trace["predicate"] not in expected)
                    expected[trace["predicate"]] = {
                        "field": f,
                        "start": pos,
                        "end": pos + len(window),
                        "quote": window,
                    }
            elif trace["lane"] in ("lexical", "term"):
                check(literal_witness(text, trace["phrase"], width=width) == s)

    if contexts:
        validate_contexts(
            widths, contexts, item["embedding_windows"], expected=expected
        )


def verify_export(export, *, profile=None, plan=None):
    if profile is not None and type(plan) is dict:
        names = {pred["field"] for pred in plan["predicates"]}
        check(
            export.get("route_widths")
            == {name: profile.fields[name].chunk for name in names}
        )
        check(
            export.get("embed_contexts", {})
            == {
                name: profile.fields[name].embed_context
                for name in names
                if profile.fields[name].embed_context
            }
        )
    contexts = export.get("embed_contexts", {})
    if "embed_contexts" in export:
        check("route_widths" in export and type(contexts) is dict and contexts)
        validate_contexts(export["route_widths"], contexts, {}, expected={})
    enabled = "route_widths" in export
    if enabled:
        widths = export["route_widths"]
        check(
            type(widths) is dict
            and widths
            and all(type(v) is int and 1 <= v <= 8192 for v in widths.values())
        )
    groups = {}
    for item in export["results"]:
        check(("route_evidence" in item) == enabled)
        check(("embedding_windows" in item) == bool(contexts))
        if enabled:
            verify_row(
                item, item["original"], export["index_version"], widths, contexts
            )
            for t in item["route_evidence"]:
                key = t["predicate"], t["field"], t["lane"], t["phrase"]
                groups.setdefault(key, []).append((item["id"], t["score"], t["rank"]))
    for (_, _, lane, _), entries in groups.items():
        ordered = sorted(entries, key=lambda x: (-x[1] if lane == "embed" else 0, x[0]))
        check(all(rank == i for i, (_, _, rank) in enumerate(ordered, 1)))
