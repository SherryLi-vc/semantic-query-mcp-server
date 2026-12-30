"""Exact local field scoring, audited decisions and snapshot-bound result pages."""

import math
import operator
from collections import Counter
from contextlib import contextmanager
from decimal import Decimal
from functools import lru_cache

from .candidate_gaps import fast_gaps
from .dataset_profile import COLUMN_PARSERS, check, decode, same_snapshot
from .event_columns import bind_events, verify_event
from .event_support import event_support
from .field_coverage import audit_scope
from .field_groups import iter_groups
from .review_usage import review_usage
from .field_judge import checked_proposal, judge, schedule
from .field_pipeline import (
    Encoder,
    assess,
    scan_validator,
    slices,
    stage_key,
    stage_piece,
    terms_for,
)
from .field_plan import validate_plan
from .field_routes import span, verify_row
from .field_store import PARTS_WITH_BODY, agrees_with_source, review_schema, signature
from .field_timeline import links, summarize
from .literal_witness import literal_witness
from .logic import evaluate
from .model_egress import guard_text
from .part_shape import unexpected_parts
from .scope_proof import digest
from .temporal_view import project

DEFAULT_LANES = ("lexical", "term", "embed", "attribute")
DEFAULT_LIMIT = 50

OPS = {
    "eq": operator.eq,
    "gt": operator.gt,
    "lt": operator.lt,
    "ge": operator.ge,
    "le": operator.le,
}


def form(p, filters):
    check(type(filters) is list)
    result = []
    for x in filters:
        check(
            type(x) is dict
            and set(x) == {"field", "op", "value"}
            and x["field"] in p.columns
            and x["op"] in p.columns[x["field"]]
        )
        v = x["value"]
        if v is None or type(v) is str and not v.strip():
            continue
        check(type(v) in (str, int, float, bool))
        if type(v) is float:
            check(math.isfinite(v))
        parser = COLUMN_PARSERS.get(p.column_types.get(x["field"]))
        result.append((x["field"], OPS[x["op"]], parser(v) if parser else v, parser))
    return result


def matches(row, filters):
    for field, op, value, parser in filters:
        actual = row[field]
        if actual is None:
            return False
        if parser:
            if actual == "" or not op(parser(actual), value):
                return False
        elif type(actual) in (int, float) and type(value) in (int, float):
            if not op(Decimal(str(actual)), Decimal(str(value))):
                return False
        elif type(actual) != type(value) or not op(actual, value):
            return False
    return True


def truth(tree, labels):
    if type(tree) is str:
        return labels[tree]
    key, arg = next(iter(tree.items()))
    if key == "exclude_present":
        return "CONFLICT" if truth(arg, labels) == "MATCH" else "MATCH"
    if key == "not":
        return evaluate({"not": "x"}, {"x": truth(arg, labels)})
    children = {str(i): truth(child, labels) for i, child in enumerate(arg)}
    return evaluate({key: list(children)}, children)


def common_subject(plan, labels, evidence, events=None):
    """Check for one subject supporting a successful proof, including nested branches."""
    bound = {}
    for item in evidence:
        if item.get("subject"):
            bound.setdefault(item["predicate"], set()).add(item["subject"])
    for pred in plan["predicates"]:
        if pred.get("subject"):
            bound.setdefault(pred["id"], {pred["subject"]})
    if events is not None:
        bound = event_support(
            {pred["id"]: events[pred["field"]] for pred in plan["predicates"]},
            {
                pred["id"]: sorted(bound.get(pred["id"], ()))
                for pred in plan["predicates"]
            },
        )
    subjects = set().union(*bound.values())
    if events is None and len(subjects) < 2:
        return True

    def unknown_scope(node):
        if type(node) is str:
            return bound[node]
        op, arg = next(iter(node.items()))
        if op in ("not", "exclude_present"):
            return unknown_scope(arg)
        return set.intersection(*(unknown_scope(c) for c in arg))

    def witnesses(node, needed):
        if type(node) is str:
            return bound.get(node, subjects) if labels[node] == needed else set()
        op, arg = next(iter(node.items()))
        if op == "not":
            return witnesses(arg, "CONFLICT" if needed == "MATCH" else "MATCH")
        if op == "exclude_present":
            if needed == "CONFLICT":
                return witnesses(arg, "MATCH")
            # Exclusion can rely on an actual UNKNOWN, never on hiding another subject.
            if truth(arg, labels) == "UNKNOWN":
                return subjects if events is None else unknown_scope(arg)
            return witnesses(arg, "CONFLICT")
        children = [witnesses(child, needed) for child in arg]
        all_required = (op == "and") == (needed == "MATCH")
        return set.intersection(*children) if all_required else set.union(*children)

    return bool(witnesses(plan["expression"], "MATCH"))


def propose(p, text, model):
    check(model and type(text) is str and text.strip() and len(text) <= 4096)
    guard_text(text)
    fields = {f: c.attributes for f, c in p.fields.items()}
    prompt = (
        "Propose JSON only: predicates list of {id,field,text} optional name,value together and subject, expression using predicate ids and and/or/not/exclude_present. No data access. Use only these fields and attributes: "
        + str(fields)
        + ". If ambiguous return {}."
    )
    raw = model.complete(
        [{"role": "system", "content": prompt}, {"role": "user", "content": text}]
    )
    plan = validate_plan(decode(raw), fields)
    # A proposed plan is also returned as evidence and may be reused by a caller.
    for predicate in plan["predicates"]:
        for value in predicate.values():
            guard_text(value)
    return plan


def lexical(db, v, field, phrase):
    # Short phrases are not indexed by trigram, so scan the scoped stored text.
    sql = "select p.id from words CROSS JOIN parts p on words.rowid=p.rowid where p.v=? and p.field=? and p.kind='lexical' and p.status='SUCCESS' and "
    if len(phrase) >= 3:
        sql += "words match ?"
        phrase = '"' + phrase.replace('"', '""') + '"'
    else:
        sql += "instr(lower(words.body),lower(?))>0"
    return {r[0] for r in db.execute(sql, (v, field, phrase))}


def fuse(lanes, real):
    if real:
        from qdrant_client.hybrid.fusion import reciprocal_rank_fusion
        from qdrant_client.models import ScoredPoint

        # The pinned client reads IDs for every lane and writes scores once per ID.
        # Share the same point across lanes, never across calls.
        points = {}
        groups = []
        for lane in lanes:
            if lane:
                for key in lane:
                    if key not in points:
                        points[key] = ScoredPoint.model_construct(
                            id=key, score=0.0, version=0
                        )
                groups.append([points[key] for key in lane])
        return {
            x.id: x.score
            for x in reciprocal_rank_fusion(groups, limit=sum(map(len, groups)))
        }
    # Dependency-free development runs have only ordinal lane votes.
    return Counter(k for lane in lanes for k in lane)


def project_scope(p, live, structured, time_view, on_links=None):
    """Project an authorized snapshot before any retrieval or model execution."""
    view = {}
    if p.temporal:
        check(type(time_view) is dict and set(time_view) == {"mode", "at", "known_at"})
        clock = p.temporal.model_dump()
        events = [
            dict(id=k, **{name: r[field] for name, field in clock.items()})
            for k, r in live.items()
        ]
        view = project(events, **time_view)
        target = clock["replaces"]
        # Never filter on a raw reference to an invisible event.
        ordinary = [x for x in structured if x[0] != target]
        structured = [x for x in structured if x[0] == target]
        live = {k: r for k, r in live.items() if k in view and matches(r, ordinary)}
        safe = links(events, live)
        live = {k: {**r, target: safe[k]} for k, r in live.items()}
    else:
        check(time_view is None)
    rows = {k: r for k, r in live.items() if matches(r, structured)}
    if p.temporal:
        # A relation filter can remove the target from the final result scope.
        if structured:
            safe = links(events, rows)
            for k, r in rows.items():
                r[target] = safe[k]
        if on_links is not None:
            on_links(safe)
    return rows, view


def request_hash(
    scope,
    p,
    plan,
    filters,
    mode,
    limit,
    time_view,
    lanes,
    trace_routes,
    timeline,
    widths,
    contexts,
):
    query_hash = digest(
        [scope, p.model_dump(), plan, filters, mode, limit, time_view, lanes]
    )

    if trace_routes:
        query_hash = digest([query_hash, "route-evidence-v1", widths])
        if contexts:
            query_hash = digest([query_hash, "embedding-windows-v1", contexts])
    if timeline:
        query_hash = digest([query_hash, "timeline-v1"])
    return query_hash


def _field_scores(queries):
    """Only validated immutable vectors from one field of one authorized scan."""
    probes = tuple(tuple(q) for q in queries)

    @lru_cache(maxsize=16)
    def score(vector):
        values = []
        for query in probes:
            # map stops at the shortest input. Check dimensions before multiplying.
            check(len(vector) == len(query))
            value = math.fsum(map(operator.mul, query, vector))
            check(math.isfinite(value))
            values.append(value)
        return tuple(values)

    return score


@contextmanager
def _scope_guard(on_invalid):
    """Revoke sibling results only for a failed authority or snapshot check."""
    try:
        yield
    except Exception:
        if on_invalid is not None:
            on_invalid()
        raise


def search(
    store,
    plan,
    *,
    filters=None,
    mode="complete",
    limit=DEFAULT_LIMIT,
    time_view=None,
    lanes=None,
    judge_model=None,
    judge_limit=0,
    offline_review=None,
    trace_routes=False,
    timeline=False,
    progress=None,
    on_links=None,
    on_ranking=None,
    on_scope=None,
    on_invalid=None,
    resolve_plan=None,
):
    check(type(trace_routes) is bool)
    check(type(timeline) is bool and (not timeline or store.p.temporal is not None))
    check(type(judge_limit) is int and judge_limit >= 0)
    check(offline_review is None or judge_model is None)
    budget = [judge_limit]
    usage = Counter()
    p = store.p
    v = p.index_version
    check(mode in ("fast", "complete") and type(limit) is int and 0 < limit <= 100000)
    if lanes is None:
        lanes = list(DEFAULT_LANES)
    check(
        type(lanes) is list
        and lanes
        and set(lanes) <= set(DEFAULT_LANES)
        and len(lanes) == len(set(lanes))
    )
    fields = {k: c.attributes for k, c in p.fields.items()}
    if resolve_plan is None:
        plan = validate_plan(plan, fields)
    else:
        check(type(plan) is str and callable(resolve_plan))
    structured = form(p, [] if filters is None else filters)
    filtered = bool(structured)
    with _scope_guard(on_invalid):
        epoch = store.meta("epoch")
        check(store.meta("active") == v)
        version = store.db.execute("select * from versions where v=?", (v,)).fetchone()
        check(version and decode(version["config"]) == p.model_dump())
        stamps = []
        live, snap, _, _ = store.current(on_image=stamps.append)

    valid = on_scope(v, epoch, snap) if on_scope is not None else None

    def authorize():
        with _scope_guard(on_invalid):
            if valid is not None:
                valid()
            check(
                store.meta("epoch") == epoch
                and same_snapshot(store.root, p, store.principal, snap, stamps)
            )

    rows, view = project_scope(p, live, structured, time_view, on_links)
    if resolve_plan is not None:
        # Only the host can supply this callback. It binds planning to the
        # observed session after the typed filters and time view are validated.
        plan = validate_plan(resolve_plan(plan), fields)
    if p.temporal:
        clock = p.temporal.model_dump()
    needed = {pred["field"] for pred in plan["predicates"]}
    stage = {(f, k): stage_key(p, f, k) for f in needed for k in p.fields[f].stages}
    read_payload = scan_validator(p)
    claims = {}
    reviewed = set()
    maxima = {}
    best_offsets = {}
    traces = {}
    widths = {f: p.fields[f].chunk for f in sorted(needed)}
    contexts = {
        f: p.fields[f].embed_context for f in widths if p.fields[f].embed_context
    }
    embedding_windows = {}
    unavailable = {}
    stale = set()

    def mark(rid, reason):
        # If stages disagree, failure must not disappear behind missing work.
        precedence = {"PENDING": 1, "STALE": 2, "ERROR": 3}
        if rid not in unavailable or precedence[reason] > precedence[unavailable[rid]]:
            unavailable[rid] = reason

    # Snapshot rows are already in binary ascending ID order.
    total = len(rows) * len(needed)
    if progress:
        progress.advance("SCORING", 0, total)
    processed = 0
    for f in sorted(needed):
        spec = p.fields[f]
        probes = []
        if "embed" in lanes and "embed" in spec.stages:
            if not store.encoder:
                store.encoder = Encoder(p.pipeline, store.assets)
            for pred in plan["predicates"]:
                if pred["field"] == f:
                    query = store.encoder.encode([("query", pred["text"])], query=True)[
                        0
                    ]
                    best = {}
                    maxima[pred["id"]] = best
                    offsets = {}
                    if trace_routes:
                        best_offsets[pred["id"]] = offsets
                    probes.append((query, best, offsets))
        score_vector = (
            _field_scores(query for query, _, _ in probes) if probes else None
        )
        cursor = store.db.execute(
            PARTS_WITH_BODY + "where v=? and field=? order by id collate binary",
            (v, f),
        )
        for rid, parts in iter_groups(rows, cursor):
            row = rows[rid]
            text = row[f] or ""
            values = []
            pieces = slices(text, spec.chunk)
            try:
                anomaly = unexpected_parts(
                    spec.stages,
                    len(pieces),
                    row[p.revision],
                    ((k, n, item["rev"]) for (k, n), item in parts.items()),
                )
            except ValueError:
                # A corrupt record must not abort evaluation of other authorized IDs.
                anomaly = "ERROR"
            if anomaly:
                mark(rid, anomaly)
            for n, (base, core) in enumerate(pieces):
                for kind in spec.stages:
                    start, chunk = stage_piece(spec, kind, text, base, core)
                    entry = parts.get((kind, n))
                    if (
                        not entry
                        or entry["rev"] != row[p.revision]
                        or entry["sig"]
                        != signature(
                            store.scope, rid, f, kind, n, stage[f, kind], chunk
                        )
                    ):
                        mark(rid, "STALE" if entry else "PENDING")
                        continue
                    if entry["status"] not in ("SUCCESS", "EMPTY"):
                        mark(rid, "ERROR" if entry["status"] == "FAILED" else "PENDING")
                        continue
                    try:
                        check(type(entry["payload"]) is str)
                        check(
                            digest([entry["sig"], entry["payload"]])
                            == entry["checksum"]
                        )
                        check(agrees_with_source(entry, chunk))
                        payload = read_payload(
                            f, kind, entry["payload"], start, chunk, n
                        )
                    except ValueError:
                        mark(rid, "ERROR")
                        continue
                    if entry["status"] == "EMPTY":
                        continue
                    if kind == "embed" and score_vector is not None:
                        for score, (_, best, offsets) in zip(
                            score_vector(payload), probes, strict=True
                        ):
                            if score > best.get(rid, -math.inf):
                                best[rid] = score
                                if trace_routes:
                                    offsets[rid] = base
                    if kind == "extract":
                        values.extend(
                            dict(a, revision=row[p.revision], chunk_id=n)
                            for a in payload
                        )
            claims[rid, f] = values
            processed += 1
            if progress and (processed == total or processed % 64 == 0):
                progress.advance("SCORING", processed, total)
    if progress:
        progress.advance("FUSION")
    schemas = {f: review_schema(p, f) for f in needed}
    for edit in store.db.execute("select * from edits"):
        rid, f = edit["id"], edit["field"]
        if rid not in rows or f not in needed:
            continue
        row = rows[rid]
        try:
            values = store.read_amendment(edit, row, schemas[f])
        except (ValueError, TypeError, RecursionError):
            mark(rid, "ERROR")
            continue
        if values is None:
            stale.add(rid)
            continue
        reviewed.add((rid, f))
        claims[rid, f] = [
            dict(
                a,
                revision=row[p.revision],
                review="APPROVED",
                model="manual",
                review_revision=edit["revision"],
            )
            for a in values
        ]
    temporal = p.temporal.model_dump() if p.temporal else {}
    ranks = []
    routes = {}
    # Private to the current query. Never cache record identity or a judgment.
    find_literal = lru_cache(maxsize=16)(literal_witness)
    scored = {k for k in rows if k not in unavailable}
    score_counts = {}
    for pred in plan["predicates"]:
        f = pred["field"]
        spec = p.fields[f]

        def add(name, ids, pred=pred, f=f, *, phrase=None, matches=None, scores=None):
            ids = [i for i in ids if i in rows and i not in unavailable]
            ranks.append(ids)
            if on_ranking is not None:
                # Trusted offline collector only. Never expose mutable ranking state.
                on_ranking(pred["id"], name, ids.copy())
            for rank, rid in enumerate(ids, 1):
                routes.setdefault(rid, []).append([pred["id"], f, name])
                if not trace_routes:
                    continue
                text = rows[rid][f]
                width = p.fields[f].chunk
                score = None
                if name == "embed":
                    start = best_offsets[pred["id"]][rid]
                    spans = [span(text, start, min(start + width, len(text)), width)]
                    if f in contexts:
                        offset, window = stage_piece(
                            p.fields[f], "embed", text, start, spans[0]["quote"]
                        )
                        embedding_windows.setdefault(rid, {})[pred["id"]] = {
                            "field": f,
                            "start": offset,
                            "end": offset + len(window),
                            "quote": window,
                        }
                    score = scores[rid]
                elif name == "attribute":
                    locations = dict.fromkeys(
                        (hit["start"], hit["end"]) for hit in matches[rid]
                    )
                    spans = [span(text, a, b, width) for a, b in locations]
                else:
                    spans = [matches[rid]]
                traces.setdefault(rid, []).append(
                    {
                        "record_id": rid,
                        "revision": rows[rid][p.revision],
                        "index_version": v,
                        "predicate": pred["id"],
                        "field": f,
                        "lane": name,
                        "phrase": phrase,
                        "score": score,
                        "rank": rank,
                        "spans": spans,
                    }
                )

        if "lexical" in spec.stages:
            for i, phrase in enumerate(terms_for(spec, pred)):
                channel = "term" if i else "lexical"
                if channel in lanes:
                    indexed = (
                        lexical(store.db, v, f, phrase)
                        if "\x00" not in phrase
                        else set()
                    )
                    found = {}
                    case_sensitive_index_gap = phrase.lower() != phrase.upper()
                    for rid, row in rows.items():
                        text = row[f]
                        if not text or rid in unavailable:
                            continue
                        # FTS indexes chunks independently. A match may straddle any
                        # number of them. Read only the validated, scoped field.
                        if (
                            rid in indexed
                            or len(text) > spec.chunk
                            or "\x00" in text
                            or (
                                case_sensitive_index_gap
                                and (not text.isascii() or not phrase.isascii())
                            )
                        ):
                            locate = (
                                find_literal if len(text) <= 8192 else literal_witness
                            )
                            witness = locate(text, phrase, width=spec.chunk)
                            if witness is not None:
                                found[rid] = witness.copy() if trace_routes else None
                    add(channel, sorted(found), phrase=phrase, matches=found)
        if "attribute" in lanes:
            matched = {}
            for rid in rows:
                hits = assess(p, rows[rid], pred, claims[rid, f])[1]
                if hits:
                    matched[rid] = hits
            add("attribute", matched, matches=matched)
        if "embed" in lanes and "embed" in spec.stages:
            values = maxima.pop(pred["id"])
            expected = {rid for rid in rows if (rows[rid][f] or "").strip()} - set(
                unavailable
            )
            check(expected == set(values) - set(unavailable))
            score_counts[pred["id"]] = len(expected)
            scored.intersection_update(expected)
            add(
                "embed",
                sorted(expected, key=lambda rid: (-values[rid], rid)),
                scores=values,
            )
    fused = fuse(ranks, p.pipeline.encoder == "fastembed")
    ranks.clear()
    ordered = sorted(rows, key=lambda rid: (-fused.get(rid, 0), rid))
    selected = set(
        ordered if mode == "complete" else [k for k in ordered if k in fused][:limit]
    )

    def requires_review(rid, row, pred):
        field = pred["field"]
        return (
            (row[field] or "").strip()
            and (not pred.get("name") or (rid, field) not in reviewed)
            and rid not in stale
        )

    def eligible():
        for rid in ordered:
            if rid not in selected or rid in unavailable:
                continue
            row = rows[rid]
            events = bind_events(p.event_keys, row) if p.event_keys else None
            subject = row[temporal["subject"]] if temporal else None
            for pred in plan["predicates"]:
                if events is not None and events[pred["field"]] is None:
                    continue
                if subject is not None and pred.get("subject", subject) != subject:
                    continue
                if requires_review(rid, row, pred):
                    yield row, pred

    allowed = (
        schedule(store, judge_model, judge_limit, eligible()) if judge_model else None
    )
    items = []
    counts = Counter()
    if progress:
        progress.advance("REVIEW", 0, len(ordered))
    for position, rid in enumerate(ordered, 1):
        row = rows[rid]
        events_by_field = bind_events(p.event_keys, row) if p.event_keys else None
        labels = {}
        evidence = []
        state = unavailable.get(rid, "SUCCESS" if rid in selected else "PENDING")
        reasons = []
        if state == "SUCCESS":
            for pred in plan["predicates"]:
                field = pred["field"]
                if events_by_field is not None and events_by_field[field] is None:
                    labels[pred["id"]] = "UNKNOWN"
                    reasons.append(pred["id"])
                    if "MISSING_EVENT" not in reasons:
                        reasons.append("MISSING_EVENT")
                    continue
                subject = row[temporal["subject"]] if temporal else None
                if subject is not None and pred.get("subject", subject) != subject:
                    # Other subjects provide no evidence for or against this predicate.
                    labels[pred["id"]] = "UNKNOWN"
                    reasons.append(pred["id"])
                    continue
                related = claims[rid, field]
                if subject is not None:
                    related = [a for a in related if a["subject"] == subject]
                decision, hits = assess(p, row, pred, related)
                if requires_review(rid, row, pred):
                    proposal = None
                    if offline_review is not None:
                        authorize()
                        try:
                            proposal = offline_review(row.copy(), pred.copy())
                        finally:
                            authorize()
                        if proposal is not None:
                            proposal = checked_proposal(proposal, p, row, pred)
                    elif judge_model:
                        allowance = (
                            budget
                            if allowed is None or (rid, pred["id"]) in allowed
                            else [0]
                        )
                        proposal = judge(
                            store, row, pred, judge_model, allowance, authorize, usage
                        )
                    if proposal is None or proposal[0] == "ERROR":
                        if state != "ERROR":
                            state = "ERROR" if proposal else "PENDING"
                        reasons.append(pred["id"])
                        evidence.extend(dict(a, predicate=pred["id"]) for a in hits)
                        continue
                    decision, hits = proposal
                    if subject is not None:
                        hits = [dict(hit, subject=subject) for hit in hits]
                labels[pred["id"]] = decision
                evidence.extend(dict(a, predicate=pred["id"]) for a in hits)
                if decision == "UNKNOWN":
                    reasons.append(pred["id"])
            result = truth(plan["expression"], labels) if state == "SUCCESS" else None
            for item in evidence:
                item.update(source_id=p.dataset, record_id=rid, index_version=v)
                if events_by_field is not None:
                    item["event_id"] = events_by_field[item["field"]]
                if temporal:
                    item["time"] = {
                        k: row[temporal[k]] for k in ("occurred", "recorded", "until")
                    }
            if result == "MATCH" and not common_subject(plan, labels, evidence):
                reasons.append("AMBIGUOUS_SUBJECT")
                result = "UNKNOWN"
            if (
                result == "MATCH"
                and events_by_field is not None
                and not common_subject(plan, labels, evidence, events_by_field)
            ):
                reasons.append("AMBIGUOUS_EVENT")
                result = "UNKNOWN"
            if state == "SUCCESS" and (
                rid in stale or view.get(rid) == "REVIEW_REQUIRED"
            ):
                reasons.append("REVIEW_REQUIRED")
                result = "UNKNOWN"
        else:
            result = None
        counts[result or state] += 1
        items.append(
            {
                "id": rid,
                "revision": row[p.revision],
                "execution": state,
                "candidate": rid in selected,
                "status": result,
                "labels": labels,
                "evidence": evidence,
                "review": reasons,
                "temporal": view.get(rid),
                "routes": routes.get(rid, []),
                "score": fused.get(rid, 0),
            }
        )
        if trace_routes:
            items[-1]["route_evidence"] = traces.pop(rid, [])
            if contexts:
                items[-1]["embedding_windows"] = embedding_windows.pop(rid, {})
            verify_row(items[-1], row, v, widths, contexts)
        if progress and (position == len(ordered) or position % 64 == 0):
            progress.advance("REVIEW", position, len(ordered))
    if progress:
        progress.advance("VERIFYING")
    with _scope_guard(on_invalid):
        if valid is not None:
            valid()
        check(store.meta("epoch") == epoch and store.current()[1] == snap)
    coverage = audit_scope(
        list(rows),
        sorted(selected),
        [{k: item[k] for k in ("id", "execution", "status")} for item in items],
    )
    judged = len(coverage["evaluated_ids"])
    check(judged == sum(counts[k] for k in ("MATCH", "CONFLICT", "UNKNOWN")))
    query_hash = request_hash(
        store.scope,
        store.p,
        plan,
        filters,
        mode,
        limit,
        time_view,
        lanes,
        trace_routes,
        timeline,
        widths,
        contexts,
    )
    return {
        **({"event_binding": binding(p.event_keys, plan)} if p.event_keys else {}),
        **(
            {"timeline": summarize(items, time_view, clock, filtered=filtered)}
            if timeline
            else {}
        ),
        **({"route_widths": widths} if trace_routes else {}),
        **({"embed_contexts": contexts} if trace_routes and contexts else {}),
        "snapshot": snap,
        "index_version": v,
        "judgment_attempts": judge_limit - budget[0],
        **(
            {"review_usage": review_usage(
                dict(usage), attempts=judge_limit - budget[0], budget=judge_limit,
                capacity=len(selected) * len(plan["predicates"]),
            )}
            if judge_model is not None else {}
        ),
        "epoch": epoch,
        "mode": mode,
        "scope": len(rows),
        "scored": len(scored) if score_counts else 0,
        "vector_counts": score_counts,
        "judged": judged,
        "counts": {
            k: counts[k]
            for k in ("MATCH", "CONFLICT", "UNKNOWN", "ERROR", "PENDING", "STALE")
        },
        "unprocessed": len(rows) - judged - counts["ERROR"],
        "complete": mode == "complete" and coverage["full_scan"],
        "coverage": coverage,
        "coverage_sha256": digest(coverage),
        "query_sha256": query_hash,
        **(
            {"candidate_gaps": fast_gaps(len(rows), len(fused), len(selected))}
            if mode == "fast"
            else {}
        ),
        "candidates": len(selected),
        "candidate_coverage": coverage["candidate_coverage"],
        "evaluation_coverage": coverage["evaluation_coverage"],
        "recall_risk": mode == "fast",
        "truncated": "CANDIDATE_LIMIT"
        if mode == "fast" and len(selected) < len(rows)
        else None,
        "lag": version["snap"] != snap
        or version["verified"] != snap
        or bool(unavailable)
        or not store.completed_job(snap),
        "results": items,
        "release_authorized": False,
    }


def binding(keys, plan):
    return {
        "columns": dict(keys),
        "expression": plan["expression"],
        "predicates": [
            {k: v for k, v in pred.items() if k in ("id", "field", "subject")}
            for pred in plan["predicates"]
        ],
    }


def verify_binding(export, *, expected_columns=None, requested_plan=None):
    """Recheck source links and joint positive proofs on a whole export."""
    if expected_columns is not None:
        check(bool(expected_columns) == ("event_binding" in export))
    if "event_binding" not in export:
        check(
            not any("event_id" in e for r in export["results"] for e in r["evidence"])
        )
        return
    spec = export["event_binding"]
    columns = spec["columns"]
    check(type(columns) is dict and columns)
    plan = validate_plan(
        {
            "expression": spec["expression"],
            "predicates": [dict(p, text=p["id"]) for p in spec["predicates"]],
        },
        {k: [] for k in columns},
    )
    check(spec == binding(columns, plan))
    if expected_columns is not None:
        check(columns == expected_columns)
    if requested_plan is not None:
        check(spec == binding(columns, requested_plan))
    subjects = {
        pred["id"]: pred["subject"] for pred in plan["predicates"] if "subject" in pred
    }
    fields = {pred["id"]: pred["field"] for pred in plan["predicates"]}
    for row in export["results"]:
        original = row["original"]
        events = bind_events(columns, original)
        supported = set()
        for e in row["evidence"]:
            check(fields[e["predicate"]] == e["field"] and e["event_id"] is not None)
            verify_event(columns, original, e["field"], e["event_id"])
            k = e["predicate"]
            if k in subjects and ("subject" in e or e.get("review") == "APPROVED"):
                check(e.get("subject") == subjects[k])
            if e.get("review") in ("APPROVED", "MODEL_ONLY", "OFFLINE_REVIEW"):
                supported.add(k)
        if row["execution"] != "SUCCESS":
            continue
        labels = row["labels"]
        check(labels.keys() == fields.keys())
        check(
            all(
                v == "UNKNOWN" or (k in supported and v in ("MATCH", "CONFLICT"))
                for k, v in labels.items()
            )
        )
        check(
            all(
                events[f] is not None or labels[k] == "UNKNOWN"
                for k, f in fields.items()
            )
        )
        if row["status"] == "MATCH":
            check(
                truth(plan["expression"], labels) == "MATCH"
                and common_subject(plan, labels, row["evidence"], events)
            )
