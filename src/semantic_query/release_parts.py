"""Reset RUNNING parts of a cancelled or superseded release to PENDING.

The caller owns an open ``BEGIN IMMEDIATE`` transaction; this module never
commits, rolls back, or alters schema.
"""

import sqlite3

_HEXDIGITS = frozenset("0123456789abcdef")
_ALLOWED_STATUSES = frozenset(("CANCELLED", "STALE"))


def release_parts(db, *, job, version, status):
    """Reset RUNNING parts of *version* to PENDING when *job* owns it.

    Returns the number of rows reset. Returns 0 without changes when the
    ``meta`` row ``last_job:<version>`` is missing or owned by another job.
    *version* is used verbatim as the identity; it must already be trimmed
    and is never normalized to a different key. Raises a generic
    ``ValueError`` for any invalid input, when *db* has no open
    transaction, or when the ``jobs`` row disagrees with the arguments.
    """
    if not isinstance(db, sqlite3.Connection):
        raise ValueError("invalid release_parts input")

    if type(job) is not str or len(job) != 64 or not _HEXDIGITS.issuperset(job):
        raise ValueError("invalid release_parts input")

    if type(version) is not str:
        raise ValueError("invalid release_parts input")
    ver = version
    if not ver or ver != ver.strip():
        raise ValueError("invalid release_parts input")
    try:
        ver.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("invalid release_parts input") from None

    if type(status) is not str or status not in _ALLOWED_STATUSES:
        raise ValueError("invalid release_parts input")

    if not db.in_transaction:
        raise ValueError("invalid release_parts input")

    job_row = db.execute(
        "SELECT v, status FROM jobs WHERE job = ?", (job,)
    ).fetchone()
    if job_row is None or job_row[0] != ver or job_row[1] != status:
        raise ValueError("invalid release_parts input")

    meta_row = db.execute(
        "SELECT v FROM meta WHERE k = ?", ("last_job:" + ver,)
    ).fetchone()
    if meta_row is None or meta_row[0] != job:
        return 0

    cursor = db.execute(
        "UPDATE parts SET status = 'PENDING' WHERE v = ? AND status = 'RUNNING'",
        (ver,),
    )
    return cursor.rowcount
