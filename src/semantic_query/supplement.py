"""Explicit SQLite recall expansion. Never changes the predicate or original order."""

from contextlib import closing
import sqlite3

from .benchmark import keyword_baseline
from .recall_terms import normalize_recall
from .recall_union import merge_recall


def normalize_supplement(value, limit):
    if type(value) is not dict or "order" not in value:
        return normalize_recall(value, limit)
    base = value.copy()
    if base.pop("order") != "fts5_bm25":
        raise ValueError("invalid supplement order")
    return dict(normalize_recall(base, limit), order="fts5_bm25")


def _rank_pool(rows, option, pool):
    # Index the entire authorized corpus for document frequencies. Only the
    # existing literal pool may be returned, including substring-only matches.
    phrases = dict.fromkeys(
        term
        for key in option["terms"]
        for term in (key, *option["synonyms"].get(key, []))
    )
    expression = " OR ".join('"' + term.replace('"', '""') + '"' for term in phrases)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE hits USING fts5(id UNINDEXED, text)")
        db.executemany("INSERT INTO hits VALUES (?, ?)", ((r.id, r.text) for r in rows))
        matches = db.execute(
            "SELECT id FROM hits WHERE hits MATCH ? ORDER BY bm25(hits), id",
            (expression,),
        )
        ordered = [rid for (rid,) in matches if rid in pool]
    return ordered + sorted(pool.difference(ordered))


def combine(records, scope, ranked, route):
    limit = route["candidate_limit"]
    option = normalize_supplement(route["lexical_recall"], limit)
    if not option or len(ranked) > limit:
        raise ValueError("invalid recall envelope")
    allowed = set(scope)
    rows = [r for r in records if r.id in allowed]
    if len(rows) != len(allowed):
        raise ValueError("missing scope records")
    baseline = keyword_baseline(
        rows, option["terms"], operator=option["operator"], synonyms=option["synonyms"]
    )
    merged = merge_recall(scope, ranked, baseline["expanded"], option["max_extra"])
    if "order" in option:
        if baseline["fts"] is None:
            raise ValueError("FTS5 unavailable for ranked supplement")
        pool = set(merged["added_ids"]) | set(merged["omitted_ids"])
        ordered = _rank_pool(rows, option, pool) if pool else []
        count = len(merged["added_ids"])
        merged.update(
            candidate_order=ranked + ordered[:count],
            added_ids=ordered[:count],
            omitted_ids=ordered[count:],
            order=option["order"],
            sqlite=sqlite3.sqlite_version,
        )
    order = merged.pop("candidate_order")
    return order, dict(base_count=len(ranked), **merged)


def restore(records, scope, order, route, base_count):
    if type(base_count) is not int or not 0 <= base_count <= len(order):
        raise ValueError("invalid ranking boundary")
    expected, detail = combine(records, scope, order[:base_count], route)
    if expected != order:
        raise ValueError("lexical supplement changed")
    return detail
