"""Keyword search baseline: strict substring, synonym-expanded and FTS modes."""
from __future__ import annotations

import sqlite3
from contextlib import closing

from .adapters.fts import fts5_available, search_fts
from .adapters.sqlite_adapter import search_keywords
from .evaluation import evaluate_results
from .sources.records import Record

_SCHEMA = "CREATE TABLE records (id TEXT PRIMARY KEY, text TEXT NOT NULL, source TEXT NOT NULL)"
_LIKE = "text LIKE ? ESCAPE '\\'"


def _check_text(value, what):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{what} must be nonblank strings without NUL, got {value!r}")


def _validate_terms(terms):
    if not isinstance(terms, list) or not terms:
        raise ValueError("terms must be a nonempty list")
    for term in terms:
        _check_text(term, "terms")


def _validate_filters(filters):
    if filters is None:
        return {}
    if not isinstance(filters, dict):
        raise ValueError("filters must be a dict or None")
    for field, value in filters.items():
        if field not in ("id", "source"):
            raise ValueError(f"unknown filter: {field}")
        if not isinstance(value, str) or "\0" in value:
            raise ValueError("filter values must be strings without NUL")
    return filters


def _term_groups(terms, synonyms):
    """Return ``[original, *alternatives]`` literal groups, one per term."""
    if synonyms is None:
        synonyms = {}
    if not isinstance(synonyms, dict):
        raise ValueError("synonyms must be a dict or None")
    for key, alternatives in synonyms.items():
        _check_text(key, "synonym keys")
        if not isinstance(alternatives, list):
            raise ValueError(f"synonyms for {key!r} must be a list")
        for alternative in alternatives:
            _check_text(alternative, f"synonyms for {key!r}")
    return [[term, *synonyms.get(term, [])] for term in terms]


def _escape_like(term):
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _search_expanded(conn, groups, *, operator, filters):
    """Union each term's literal alternatives, then AND/OR the groups in SQL.

    Every alternative is a bound LIKE parameter; no term text is rewritten.
    """
    group_sql = ["(" + " OR ".join([_LIKE] * len(group)) + ")" for group in groups]
    sql = "SELECT id FROM records WHERE (" + f" {operator} ".join(group_sql) + ")"
    params = [_escape_like(term) for group in groups for term in group]
    for field in ("id", "source"):
        if field in filters:
            sql += f" AND {field} = ?"
            params.append(filters[field])
    sql += " ORDER BY id"
    return [row[0] for row in conn.execute(sql, params)]


def keyword_baseline(
    records, terms, *, operator="AND", filters=None, synonyms=None, gold=None
) -> dict:
    """Run strict, synonym-expanded and (when available) FTS keyword search.

    Args:
        records: List of ``Record`` with strictly unique ids.
        terms: Nonempty list of literal terms.
        operator: ``"AND"`` or ``"OR"`` applied between terms (and term groups).
        filters: Optional ``{"id": str}`` / ``{"source": str}`` equality filters.
        synonyms: Optional mapping ``term -> [literal alternatives]``.
        gold: Optional set of positive ids; must be a subset of the dataset.

    Returns:
        ``{"strict": [ids], "expanded": [ids], "fts": [ids] | None, "metrics": dict}``.
        IDs are sorted; duplicate texts are kept as separate rows. ``fts`` is
        ``None`` when FTS5 is unavailable. ``metrics`` is empty without ``gold``,
        otherwise maps each available mode to ``evaluate_results`` output.
    """
    if not isinstance(records, list) or any(not isinstance(r, Record) for r in records):
        raise ValueError("records must be a list of Record")
    ids = [record.id for record in records]
    if len(set(ids)) != len(ids):
        raise ValueError("record ids must be unique")
    _validate_terms(terms)
    if operator not in ("AND", "OR"):
        raise ValueError("operator must be AND or OR")
    filters = _validate_filters(filters)
    groups = _term_groups(terms, synonyms)
    if gold is not None:
        if not isinstance(gold, set):
            raise ValueError("gold must be a set or None")
        unknown = gold - set(ids)
        if unknown:
            raise ValueError(f"gold ids not in dataset: {sorted(unknown)!r}")

    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute(_SCHEMA)
        conn.executemany(
            "INSERT INTO records (id, text, source) VALUES (?, ?, ?)",
            [(r.id, r.text, r.source) for r in records],
        )
        strict = sorted(search_keywords(conn, terms, operator=operator, filters=filters))
        expanded = sorted(_search_expanded(conn, groups, operator=operator, filters=filters))
        fts = None
        if fts5_available():
            fts = sorted(search_fts(conn, terms, operator=operator, filters=filters))

    results = {"strict": strict, "expanded": expanded, "fts": fts}
    metrics = {}
    if gold is not None:
        for mode, found in results.items():
            if found is not None:
                found_set = set(found)
                metrics[mode] = evaluate_results(gold, found_set, found_set)
    return {**results, "metrics": metrics}
