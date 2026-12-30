"""Literal whole-token search using an isolated SQLite FTS5 mirror."""

import sqlite3
from contextlib import closing


def fts5_available() -> bool:
    """Probe FTS5 by creating, populating, and querying an in-memory table."""
    try:
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
            conn.execute("INSERT INTO probe(text) VALUES (?)", ("FTS5",))
            sql = "SELECT rowid FROM probe WHERE probe MATCH ?"
            return conn.execute(sql, ('"FTS5"',)).fetchone() is not None
    except sqlite3.Error:
        return False


def search_fts(conn, terms, *, operator="AND", filters=None) -> list[str]:
    """Return IDs matching every or any literal token phrase, ordered by ID."""
    if not isinstance(terms, list) or not terms:
        raise ValueError("terms must be a nonempty list")
    if any(
        not isinstance(term, str) or not term.strip() or "\0" in term
        for term in terms
    ):
        raise ValueError("terms must contain nonblank strings without NUL")
    if operator not in ("AND", "OR"):
        raise ValueError("operator must be AND or OR")
    if filters is None:
        filters = {}
    if not isinstance(filters, dict):
        raise ValueError("filters must be a dict or None")
    for field, value in filters.items():
        if field not in ("id", "source"):
            raise ValueError(f"unknown filter: {field}")
        if not isinstance(value, str) or "\0" in value:
            raise ValueError("filter values must be strings without NUL")
    if not fts5_available():
        raise RuntimeError("SQLite FTS5 is unavailable")

    where = ""
    params = []
    for field in ("id", "source"):
        if field in filters:
            where += (" WHERE " if not where else " AND ") + f"{field} = ?"
            params.append(filters[field])
    rows = conn.execute("SELECT id, text FROM records" + where, params).fetchall()

    with closing(sqlite3.connect(":memory:")) as mirror:
        mirror.execute("CREATE VIRTUAL TABLE records_fts USING fts5(id UNINDEXED, text)")
        mirror.executemany("INSERT INTO records_fts(id, text) VALUES (?, ?)", rows)
        phrases = ['"' + term.replace('"', '""') + '"' for term in terms]
        match = f" {operator} ".join(phrases)
        sql = "SELECT id FROM records_fts WHERE records_fts MATCH ? ORDER BY id"
        return [row[0] for row in mirror.execute(sql, (match,))]
