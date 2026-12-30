"""Fail-closed integrity audit of the FTS5 ``words`` table.

:func:`verify_fts` runs SQLite's built-in FTS5 ``integrity-check`` special
command against the internal-content virtual table ``words(body)`` in the
``main`` schema and returns ``None`` only when the index provably matches the
stored content.

Guarantees:

* A transaction must already be open on the connection.  The audit never
  opens, commits, or rolls back a transaction.
* Only fixed, constant SQL is executed; nothing is repaired or rewritten.
* Anything unexpected -- a missing or non-FTS5 ``words`` table, a broken
  table, a malformed connection, or any SQLite error -- fails closed with a
  generic ``ValueError`` raised ``from None``.
"""

import re
import sqlite3

__all__ = ["verify_fts"]

_TABLE = "words"

# Fixed SQL: fetch the stored DDL of the ``words`` entry in ``main``.
_SCHEMA_SQL = "SELECT sql FROM main.sqlite_master WHERE name = ? COLLATE NOCASE"

# Fixed SQL: authoritative list of relations in ``main``; virtual tables are
# reported with type 'virtual' (SQLite >= 3.37.0).
_TABLE_LIST_SQL = "PRAGMA main.table_list"

# Fixed SQL: the FTS5 special command.  The hidden ``rank`` column carries the
# verbosity argument; 0 keeps the check silent.
_INTEGRITY_CHECK_SQL = (
    "INSERT INTO main.words(words, rank) VALUES ('integrity-check', 0)"
)

_VIRTUAL_TABLE_TYPE = "virtual"

# The stored DDL of a virtual table is its original CREATE VIRTUAL TABLE text.
# Only FTS5 named ``words`` passes; ordinary tables, views, FTS4 and other
# modules are rejected.
_FTS5_WORDS_SQL = re.compile(
    r"""^\s*CREATE\s+VIRTUAL\s+TABLE\s+
        (?:IF\s+NOT\s+EXISTS\s+)?
        (?:words|"words"|`words`|\[words\])
        \s+USING\s+fts5\s*\(""",
    re.IGNORECASE | re.VERBOSE,
)

_FAILURE = "FTS5 integrity audit of 'words' failed"


def _is_fts5_words(db: sqlite3.Connection) -> bool:
    """Return True iff ``main`` holds a virtual table ``words`` USING fts5."""
    rows = db.execute(_SCHEMA_SQL, (_TABLE,)).fetchall()
    if len(rows) != 1 or not isinstance(rows[0][0], str):
        return False
    if _FTS5_WORDS_SQL.match(rows[0][0]) is None:
        return False
    entries = db.execute(_TABLE_LIST_SQL).fetchall()
    return any(
        len(entry) >= 3
        and entry[0] == "main"
        and isinstance(entry[1], str)
        and entry[1].casefold() == _TABLE
        and entry[2] == _VIRTUAL_TABLE_TYPE
        for entry in entries
    )


def verify_fts(db) -> None:
    """Verify the ``main`` FTS5 table ``words(body)`` is internally consistent.

    ``db`` must be an open :class:`sqlite3.Connection` with an existing
    transaction.  Returns ``None`` on success; raises a generic ``ValueError``
    for every other outcome.  The caller's transaction is left untouched.
    """
    verified = False
    try:
        if isinstance(db, sqlite3.Connection) and db.in_transaction:
            if _is_fts5_words(db):
                db.execute(_INTEGRITY_CHECK_SQL)
                verified = True
    except sqlite3.Error:
        pass
    if not verified:
        raise ValueError(_FAILURE) from None
