"""Validate row outcomes and return their original row positions."""


_GROUPS = ("MATCH", "CONFLICT", "UNKNOWN", "ERROR", "PENDING", "STALE")
_COVERAGE_KEYS = (
    "matched_ids",
    "conflicted_ids",
    "unknown_ids",
    "failed_ids",
    "pending_ids",
    "stale_ids",
)
_STATUS_GROUPS = {"MATCH": "MATCH", "CONFLICT": "CONFLICT", "UNKNOWN": "UNKNOWN"}
_EXECUTION_GROUPS = {"ERROR": "ERROR", "PENDING": "PENDING", "STALE": "STALE"}
_ERROR_MESSAGE = "invalid outcome_positions input"


def _invalid():
    raise ValueError(_ERROR_MESSAGE)


def _validate_id(value):
    if type(value) is not str or not value or value != value.strip():
        _invalid()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(_ERROR_MESSAGE) from None


def _validate_string_keys(value):
    for key in value:
        if type(key) is not str:
            _invalid()


def outcome_positions(rows, coverage):
    """Return outcome-grouped row indices after validating complete coverage."""
    if type(rows) is not list or type(coverage) is not dict:
        _invalid()
    _validate_string_keys(coverage)
    for key in _COVERAGE_KEYS:
        if key not in coverage or type(coverage[key]) is not list:
            _invalid()

    positions = {group: [] for group in _GROUPS}
    actual_ids = {group: set() for group in _GROUPS}
    row_ids = set()

    for index, row in enumerate(rows):
        if type(row) is not dict:
            _invalid()
        _validate_string_keys(row)
        if "id" not in row or "execution" not in row or "status" not in row:
            _invalid()

        row_id = row["id"]
        _validate_id(row_id)
        if row_id in row_ids:
            _invalid()
        row_ids.add(row_id)

        execution = row["execution"]
        status = row["status"]
        if type(execution) is not str:
            _invalid()
        if execution == "SUCCESS":
            if type(status) is not str or status not in _STATUS_GROUPS:
                _invalid()
            group = _STATUS_GROUPS[status]
        elif execution in _EXECUTION_GROUPS:
            if status is not None:
                _invalid()
            group = _EXECUTION_GROUPS[execution]
        else:
            _invalid()

        positions[group].append(index)
        actual_ids[group].add(row_id)

    covered_ids = set()
    for group, key in zip(_GROUPS, _COVERAGE_KEYS):
        group_ids = set()
        for row_id in coverage[key]:
            _validate_id(row_id)
            if row_id in covered_ids:
                _invalid()
            covered_ids.add(row_id)
            group_ids.add(row_id)
        if group_ids != actual_ids[group]:
            _invalid()

    return positions
