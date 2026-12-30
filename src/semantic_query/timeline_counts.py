"""Validated temporal audit counts."""


_TEMPORAL_STATUSES = ("ACTIVE", "SUPERSEDED", "EXPIRED", "REVIEW_REQUIRED")
_COUNT_KEYS = ("MATCH", "CONFLICT", "UNKNOWN", "ERROR", "STALE", "PENDING")
_SEMANTIC_STATUSES = frozenset(("MATCH", "CONFLICT", "UNKNOWN"))
_EXECUTION_STATUSES = frozenset(("SUCCESS", "ERROR", "STALE", "PENDING"))
_REQUIRED_FIELDS = frozenset(("id", "temporal", "execution", "status"))
_ERROR_MESSAGE = "invalid timeline rows"


def _new_counts():
    return {key: 0 for key in _COUNT_KEYS}


def _reject():
    raise ValueError(_ERROR_MESSAGE)


def timeline_counts(rows):
    """Return a temporal-by-outcome count matrix and its column totals."""
    if type(rows) is not list:
        _reject()

    matrix = {temporal: _new_counts() for temporal in _TEMPORAL_STATUSES}
    totals = _new_counts()
    seen_ids = set()

    for row in rows:
        if type(row) is not dict or len(row) != len(_REQUIRED_FIELDS):
            _reject()
        if any(type(key) is not str for key in row):
            _reject()
        if frozenset(row) != _REQUIRED_FIELDS:
            _reject()

        row_id = row["id"]
        temporal = row["temporal"]
        execution = row["execution"]
        status = row["status"]

        if type(row_id) is not str or not row_id or row_id != row_id.strip():
            _reject()
        if any("\ud800" <= character <= "\udfff" for character in row_id):
            _reject()
        if row_id in seen_ids:
            _reject()
        if type(temporal) is not str or temporal not in matrix:
            _reject()
        if type(execution) is not str or execution not in _EXECUTION_STATUSES:
            _reject()

        if execution == "SUCCESS":
            if type(status) is not str or status not in _SEMANTIC_STATUSES:
                _reject()
            if temporal == "REVIEW_REQUIRED" and status != "UNKNOWN":
                _reject()
            outcome = status
        else:
            if status is not None:
                _reject()
            outcome = execution

        seen_ids.add(row_id)
        matrix[temporal][outcome] += 1
        totals[outcome] += 1

    return {"matrix": matrix, "totals": totals}
