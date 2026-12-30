"""Read-only derived-data audit for an existing SQLite connection."""

import sqlite3

_MESSAGE = "derived audit failed"

# Fixed, bounded existence probes. Each returns at most one row; any row is a
# violation. No dynamic SQL, no per-row fetching, no writes.
_PROBES = (
    # A parts row whose id lacks a matching head with integer blocked = 0.
    """
    SELECT 1
    FROM parts AS p
    LEFT JOIN heads AS h ON h.id = p.id
    WHERE h.id IS NULL
       OR typeof(h.blocked) <> 'integer'
       OR h.blocked <> 0
    LIMIT 1
    """,
    # An edits row without a matching unblocked head.
    """
    SELECT 1
    FROM edits AS e
    LEFT JOIN heads AS h ON h.id = e.id
    WHERE h.id IS NULL
       OR typeof(h.blocked) <> 'integer'
       OR h.blocked <> 0
    LIMIT 1
    """,
    # A verdicts row without a matching unblocked head.
    """
    SELECT 1
    FROM verdicts AS v
    LEFT JOIN heads AS h ON h.id = v.id
    WHERE h.id IS NULL
       OR typeof(h.blocked) <> 'integer'
       OR h.blocked <> 0
    LIMIT 1
    """,
    # A words row whose rowid is not that of a lexical SUCCESS part.
    """
    SELECT 1
    FROM words AS w
    WHERE NOT EXISTS (
        SELECT 1
        FROM parts AS p
        WHERE p.rowid = w.rowid
          AND p.kind = 'lexical'
          AND p.status = 'SUCCESS'
    )
    LIMIT 1
    """,
)


def verify_derived(db):
    """Return None when all derived tables are consistent, else ValueError."""
    try:
        for probe in _PROBES:
            cursor = db.execute(probe)
            try:
                row = cursor.fetchone()
            finally:
                cursor.close()
            if row is not None:
                raise ValueError(_MESSAGE)
    except ValueError:
        raise
    except sqlite3.Error:
        raise ValueError(_MESSAGE) from None
    return None
