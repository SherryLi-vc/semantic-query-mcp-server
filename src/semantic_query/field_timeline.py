"""Temporal output projection shared by field search, clients and audit."""

from .dataset_profile import Clock, check
from .scope_proof import digest
from .temporal_view import project
from .timeline_consistency import check_projection
from .timeline_counts import timeline_counts
from .timeline_evidence import check_times
from .timeline_links import visible_links


def links(events, ids):
    return visible_links(
        [
            {k: r[k] for k in ("id", "subject", "slot", "occurred", "replaces")}
            for r in events
            if r["id"] in ids
        ],
        list(ids),
    )


def has_filters(filters):
    """Only effective structured conditions can hide an event or its successor."""
    return any(
        value is not None and not (type(value) is str and not value.strip())
        for value in (spec["value"] for spec in filters or [])
    )


def summarize(rows, view, clock, *, filtered=False):
    data = timeline_counts(
        [{k: r[k] for k in ("id", "temporal", "execution", "status")} for r in rows]
    )
    if filtered:
        data["filtered"] = True
    return {"time_view": dict(view), "clock": dict(clock), **data}


def checked_events(rows, clock):
    """Check each quote's clock and subject against its own source row."""
    events = []
    check(len(set(clock.values())) == len(clock))
    for row in rows:
        check(set(clock.values()) <= row["original"].keys())
        event = {k: row["original"][field] for k, field in clock.items()}
        event["id"] = row["id"]
        check_times(
            row["evidence"],
            subject=event["subject"],
            occurred=event["occurred"],
            recorded=event["recorded"],
            until=event["until"],
        )
        events.append(event)
    return events


def verify_timeline(export, *, profile=None, request=None):
    """Recompute visible temporal relations; never consult unreturned records."""
    if request is not None:
        check(("timeline" in export) is request.get("timeline", False))
    if "timeline" not in export and (profile is None or not profile.temporal):
        return
    rows = export["results"]
    if "timeline" in export:
        summary = export["timeline"]
        clock = Clock.model_validate(summary["clock"]).model_dump()
        if profile is not None:
            check(profile.temporal and clock == profile.temporal.model_dump())
        view = summary["time_view"]
        filtered = summary.get("filtered", False)
        check(type(filtered) is bool)
        if request is not None:
            check(digest(view) == digest(request["time_view"]))
            check(filtered is has_filters(request.get("filters")))
        check(
            digest(summary) == digest(summarize(rows, view, clock, filtered=filtered))
            and digest(summary["totals"]) == digest(export["counts"])
        )
    else:
        clock = profile.temporal.model_dump()
        if request is None:
            checked_events(rows, clock)
            return
        view = request["time_view"]
        filtered = has_filters(request.get("filters"))
        timeline_counts(
            [{k: r[k] for k in ("id", "temporal", "execution", "status")} for r in rows]
        )
    check(type(view) is dict and set(view) == {"mode", "at", "known_at"})
    events = checked_events(rows, clock)
    projected = project(events, **view)
    check(set(projected) == {r["id"] for r in rows})
    safe = links(events, projected)
    check(all(safe[e["id"]] == e["replaces"] for e in events))
    if view["mode"] != "history":
        check(all(r["temporal"] in ("ACTIVE", "REVIEW_REQUIRED") for r in rows))
    check_projection(
        [
            (
                e["id"],
                e["subject"],
                e["slot"],
                e["value"],
                r["temporal"],
                projected[e["id"]],
            )
            for r, e in zip(rows, events, strict=True)
        ],
        filtered=filtered,
    )
