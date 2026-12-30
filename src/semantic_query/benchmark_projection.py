import math


_ERROR_MESSAGE = "invalid benchmark projection input"


def _invalid():
    raise ValueError(_ERROR_MESSAGE)


def _plain_string(value):
    if type(value) is not str:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _trimmed_nonblank_string(value):
    return _plain_string(value) and bool(value) and value == value.strip()


def ordered_sources(results, scope):
    """Validate and project source rows into deterministic identifier order."""
    if type(scope) is not list or not scope:
        _invalid()

    remaining_ids = set()
    for source_id in scope:
        if not _trimmed_nonblank_string(source_id) or source_id in remaining_ids:
            _invalid()
        remaining_ids.add(source_id)

    if type(results) is not list or len(results) != len(scope):
        _invalid()

    projected = []
    for row in results:
        if type(row) is not dict:
            _invalid()
        if any(not _plain_string(key) for key in row):
            _invalid()
        if any(key not in row for key in ("id", "revision", "temporal", "original")):
            _invalid()

        source_id = row["id"]
        if not _plain_string(source_id) or source_id not in remaining_ids:
            _invalid()
        remaining_ids.remove(source_id)

        revision = row["revision"]
        if type(revision) is not int or revision <= 0:
            _invalid()

        temporal = row["temporal"]
        if temporal is not None and not _trimmed_nonblank_string(temporal):
            _invalid()

        original = row["original"]
        if type(original) is not dict or not original:
            _invalid()
        for column, value in original.items():
            if not _trimmed_nonblank_string(column):
                _invalid()
            if value is None or type(value) in (bool, int):
                continue
            if type(value) is float:
                if not math.isfinite(value):
                    _invalid()
                continue
            if type(value) is str:
                if not _plain_string(value):
                    _invalid()
                continue
            _invalid()

        projected.append([source_id, revision, temporal, original.copy()])

    projected.sort(key=lambda row: row[0])
    return projected
