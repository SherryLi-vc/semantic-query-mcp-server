"""Scoped administrator view of extracted claims, independent of query ranking."""

from .claim_page import cursor_at, page_bounds
from .claim_preview import preview_claims
from .claim_tally import tally
from .claim_transition import reconcile
from .dataset_profile import check, decode
from .field_pipeline import checked_payload, slices, stage_key, stage_piece
from .field_search import project_scope
from .field_store import agrees_with_source, review_schema, signature
from .scope_proof import digest


def inspect_record(store, row, field, radius, pipeline):
    p = store.p
    rid, rev, text = row[p.key], row[p.revision], row[field] or ""
    spec = p.fields[field]
    parts = store.db.execute(
        "select * from parts where v=? and id=? and field=? and kind='extract' order by part",
        (p.index_version, rid, field),
    )
    proposed = []
    pieces = slices(text, spec.chunk)
    for n, (base, core) in enumerate(pieces):
        entry = next(parts, None)
        start, chunk = stage_piece(spec, "extract", text, base, core)
        check(
            entry is not None
            and entry["rev"] == rev
            and entry["part"] == n
            and entry["sig"]
            == signature(store.scope, rid, field, "extract", n, pipeline, chunk)
            and entry["checksum"] == digest([entry["sig"], entry["payload"]])
            and agrees_with_source(entry, chunk)
        )
        items = checked_payload(p, field, "extract", entry["payload"], start, chunk, n)
        proposed.extend(dict(item, chunk_id=n) for item in items or [])
    check(next(parts, None) is None)
    edit = store.db.execute(
        "select * from edits where id=? and field=?", (rid, field)
    ).fetchone()
    approved = None
    if edit:
        approved = store.read_amendment(edit, row, review_schema(p, field))
        state = "STALE" if approved is None else "APPROVED"
    elif not text.strip():
        state = "EMPTY"
    else:
        state = "PENDING" if proposed else "UNMAPPED"
    if radius is None:
        return rid, state, len(proposed), None if approved is None else len(approved)
    display = proposed if approved is None else approved
    contexts = preview_claims(text, display, radius=radius)
    result = {
        "rid": rid,
        "revision": rev,
        "state": state,
        "characters": len(text),
        "field_sha256": digest(row[field]),
        "proposals": proposed,
        "approved": approved,
        "contexts": contexts,
    }
    if edit:
        result["review_revision"] = edit["revision"]
    if p.temporal:
        c = p.temporal
        result["time"] = {
            k: row[getattr(c, k)] for k in ("occurred", "recorded", "until")
        }
        result["subject"] = row[c.subject]
    return result


def _passages(page, rows, options):
    """Read a bounded slice of one current field, never a stale edit's text."""
    from .claim_gaps import uncovered
    from .gap_windows import window_page

    check(
        type(options) is dict
        and {"rid", "revision"}
        <= options.keys()
        <= {"rid", "revision", "basis", "size", "width", "cursor"}
    )
    rid, revision = options["rid"], options["revision"]
    check(type(rid) is str and type(revision) is int)
    item = next((r for r in page["records"] if r["rid"] == rid), None)
    check(item is not None and item["revision"] == revision)
    basis = options.get("basis", "proposals")
    check(type(basis) is str and basis in ("proposals", "approved", "source"))
    width, size = options.get("width", 512), options.get("size", 8)
    check(
        type(width) is int
        and type(size) is int
        and 1 <= width <= 4096
        and 1 <= size <= 100
        and width * size <= 16384
    )
    claims = [] if basis == "source" else item[basis]
    check(claims is not None)
    text = rows[rid][page["field"]] or ""
    intervals = uncovered(text, claims)
    binding = digest(
        ["claim-passages-v1", page["page_sha256"], rid, revision, basis, width]
    )
    cursor = None

    def bounds(count):
        nonlocal cursor
        start, stop, cursor = page_bounds(
            count, size=size, binding=binding, cursor=options.get("cursor")
        )
        return start, stop

    total, windows = window_page(intervals, width=width, bounds=bounds)
    return {
        "page_sha256": page["page_sha256"],
        "field_sha256": item["field_sha256"],
        "rid": rid,
        "revision": revision,
        "field": page["field"],
        "state": item["state"],
        "basis": basis,
        "characters": len(text),
        "selected_characters": sum(b - a for a, b in intervals),
        "total_windows": total,
        "cursor": cursor,
        "passages": [{"start": a, "end": b, "quote": text[a:b]} for a, b in windows],
        "release_authorized": False,
    }


def review_page(store, request):
    if type(request) is dict and "passages" in request:
        check(set(request) == {"request", "page_sha256", "passages"})
        return _inspect(store, request["request"], packet=request)
    return _inspect(store, request)


def _inspect(store, request, *, refresh=None, packet=None):
    """Use a read-only connection or the current administrator write lock."""
    check(type(request) is dict)
    summary = request.get("summary", False)
    check(type(summary) is bool)
    if summary:
        check(
            packet is None
            and refresh is None
            and set(request) <= {"field", "summary", "time_view"}
        )
    else:
        check(set(request) <= {"field", "radius", "size", "cursor", "time_view"})
    p, db = store.p, store.db
    field = request["field"]
    check(
        type(field) is str and field in p.fields and "extract" in p.fields[field].stages
    )
    size, radius = request.get("size", 20), request.get("radius", 48)
    check(type(radius) is int and 0 <= radius <= 256)
    view = request.get("time_view")
    version = p.index_version
    generation = db.execute("pragma data_version").fetchone()[0]
    current = db.execute("select * from versions where v=?", (version,)).fetchone()
    rows, snap, _, _ = store.current()
    check(
        current
        and decode(current["config"]) == p.model_dump()
        and current["snap"] == current["verified"] == snap
        and store.completed_job(snap)
    )
    rows, states = project_scope(p, rows, [], view)
    ids = sorted(rows)
    pipeline = stage_key(p, field, "extract")
    binding = digest(
        [
            "claim-review-v1",
            store.scope,
            p.model_dump(),
            snap,
            store.meta("epoch"),
            field,
            radius,
            view,
        ]
    )

    def unchanged():
        check(
            store.current()[1] == snap
            and db.execute("pragma data_version").fetchone()[0] == generation
        )
        store.file.check()

    if summary:
        counts = tally(
            (inspect_record(store, rows[rid], field, None, pipeline) for rid in ids),
            total=len(ids),
        )
        unchanged()
        return {
            "dataset": p.dataset,
            "index_version": version,
            "snapshot": snap,
            "field": field,
            "binding": binding,
            "stage_sha256": pipeline,
            "release_authorized": False,
            **counts,
        }

    token = request.get("cursor")
    if refresh is not None:
        token = cursor_at(refresh, total=len(ids), size=size, binding=binding)
    start, stop, cursor = page_bounds(
        len(ids), size=size, binding=binding, cursor=token
    )
    records = []
    for rid in ids[start:stop]:
        item = inspect_record(store, rows[rid], field, radius, pipeline)
        if states:
            item["temporal"] = states[rid]
        records.append(item)
    result = {
        "dataset": p.dataset,
        "snapshot": snap,
        "index_version": version,
        "field": field,
        "stage_sha256": pipeline,
        "scope": len(ids),
        "start": start,
        "stop": stop,
        "cursor": cursor,
        "records": records,
        "binding": binding,
        "release_authorized": False,
    }
    result["page_sha256"] = digest(result)
    if packet is not None:
        check(packet["page_sha256"] == result["page_sha256"])
        result = _passages(result, rows, packet["passages"])
    unchanged()
    return result


def reviewed_changes(store, packet):
    """Rebuild the page under the writer lock before accepting explicit edits."""
    check(type(packet) is dict and set(packet) == {"request", "page_sha256", "changes"})
    page = review_page(store, packet["request"])
    check("records" in page)
    check(page["page_sha256"] == packet["page_sha256"])
    revisions = {row["rid"]: row["revision"] for row in page["records"]}
    changes = packet["changes"]
    check(type(changes) is list and changes)
    for change in changes:
        check(
            type(change) is dict
            and change["field"] == page["field"]
            and change["rid"] in revisions
            and change["revision"] == revisions[change["rid"]]
        )
    return changes, page


def _states(page):
    return [
        (
            r["rid"],
            r["revision"],
            r["state"],
            None if r["approved"] is None else digest(r["approved"]),
        )
        for r in page["records"]
    ]


def confirm_page(store, packet, before):
    # Called before commit. Only this writer may rebind a verified page.
    request = packet["request"]
    after = _inspect(store, request, refresh=before["start"])
    check(
        all(
            after[k] == before[k]
            for k in (
                "snapshot",
                "index_version",
                "stage_sha256",
                "scope",
                "field",
                "start",
                "stop",
            )
        )
    )
    submitted = [
        (c["rid"], c["revision"], digest(c["items"])) for c in packet["changes"]
    ]
    stats = reconcile(
        _states(before),
        _states(after),
        submitted,
        start=before["start"],
        total=before["scope"],
    )
    stats["modified"] = len(stats["modified"])
    following = None
    if stats["offset"] is not None:
        cursor = cursor_at(
            stats["offset"],
            total=after["scope"],
            size=request.get("size", 20),
            binding=after["binding"],
        )
        following = dict(request, cursor=cursor)
    return {
        **stats,
        "request": following,
        "snapshot": after["snapshot"],
        "scope": after["scope"],
        "page_sha256": after["page_sha256"],
    }
