"""Admission of jobs within a caller-owned SQLite transaction."""


_ERROR = "job admission rejected"
_ALLOWED_STATUSES = frozenset(
    {"RUNNING", "PAUSED", "PARTIAL", "SUCCESS", "CANCELLED", "STALE"}
)
_HEX_DIGITS = frozenset("0123456789abcdef")


def _is_job_identifier(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(character in _HEX_DIGITS for character in value)
    )


def _is_opaque_text(value):
    if type(value) is not str or not value or value != value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def admit_job(db, *, job, version, snapshot, stages, generation) -> None:
    """Insert or resume a job without changing transaction ownership."""
    if type(generation) is not int or generation <= 0:
        raise ValueError(_ERROR)
    if not _is_job_identifier(job) or not _is_job_identifier(snapshot):
        raise ValueError(_ERROR)
    if not _is_opaque_text(version) or not _is_opaque_text(stages):
        raise ValueError(_ERROR)
    if not db.in_transaction:
        raise ValueError(_ERROR)

    current_generation = db.execute("PRAGMA data_version").fetchone()[0]
    if current_generation != generation:
        raise ValueError(_ERROR)

    row = db.execute(
        "SELECT v, snap, status, stages FROM jobs WHERE job = ?",
        (job,),
    ).fetchone()

    if row is None:
        db.execute(
            "INSERT INTO jobs(job, v, snap, status, stages) "
            "VALUES (?, ?, ?, ?, ?)",
            (job, version, snapshot, "RUNNING", stages),
        )
        return

    existing_version = row[0]
    existing_snapshot = row[1]
    existing_status = row[2]
    existing_stages = row[3]
    if (
        existing_version != version
        or existing_snapshot != snapshot
        or existing_stages != stages
        or existing_status not in _ALLOWED_STATUSES
    ):
        raise ValueError(_ERROR)

    cursor = db.execute(
        "UPDATE jobs SET status = ? "
        "WHERE job = ? AND v = ? AND snap = ? AND status = ? AND stages = ?",
        (
            "RUNNING",
            job,
            version,
            snapshot,
            existing_status,
            stages,
        ),
    )
    if cursor.rowcount != 1:
        raise ValueError(_ERROR)
