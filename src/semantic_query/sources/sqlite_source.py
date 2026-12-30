"""Read records from a bounded SQLite database image."""
import re
import sqlite3

from .records import Record

_MAX_BYTES = 2 * 1024 * 1024
_MAX_STEPS = 1_000_000


def read_sqlite(data: bytes, source: str, *, max_records=10000) -> list[Record]:
    """Read ``main.records`` without executing schema-defined SQL objects."""
    if not isinstance(data, bytes):
        raise ValueError("data must be bytes")
    if len(data) > _MAX_BYTES:
        raise ValueError("database size exceeds 2 MiB")
    if not data.startswith(b"SQLite format 3\x00"):
        raise ValueError("invalid SQLite header")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source must be a nonblank string")
    if isinstance(max_records, bool) or not isinstance(max_records, int) or max_records < 0:
        raise ValueError("max_records must be a nonnegative integer")

    connection = sqlite3.connect(":memory:")
    steps = 0

    def progress():
        nonlocal steps
        steps += 1
        return steps > _MAX_STEPS

    try:
        connection.deserialize(data)
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA query_only=ON")
        connection.set_progress_handler(progress, 1000)
        entry = connection.execute(
            "SELECT type, sql FROM main.sqlite_schema WHERE name = 'records'"
        ).fetchone()
        if (
            entry is None
            or entry[0] != "table"
            or not isinstance(entry[1], str)
            or re.match(r"CREATE\s+VIRTUAL\s+TABLE\b", entry[1].lstrip(), re.I)
        ):
            raise ValueError("main.records must be an ordinary table")
        columns = connection.execute("PRAGMA main.table_info(records)").fetchall()
        if [(row[1], row[2].upper()) for row in columns] != [("id", "TEXT"), ("text", "TEXT")]:
            raise ValueError("main.records must have exactly id TEXT and text TEXT columns")
        count = connection.execute("SELECT COUNT(*) FROM main.records").fetchone()[0]
        if count > max_records:
            raise ValueError("record count exceeds max_records")
        rows = connection.execute("SELECT id, text FROM main.records").fetchall()
    except sqlite3.Error:
        raise ValueError("invalid or excessively complex SQLite database") from None
    finally:
        connection.close()

    records = []
    seen = set()
    for number, (identifier, text) in enumerate(rows, 1):
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError(f"row {number}: id must be a nonblank string")
        if not isinstance(text, str):
            raise ValueError(f"row {number}: text must be a string")
        if identifier in seen:
            raise ValueError(f"row {number}: duplicate id")
        seen.add(identifier)
        records.append(Record(identifier, text, source))
    return records
