"""Counts of label agreement and evidence overlap between two annotations."""

_LABELS = {"MATCH", "CONFLICT", "UNKNOWN"}


def _invalid():
    raise ValueError("invalid input")


def _valid_text(value):
    if type(value) is not str or not value or value != value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _validated_scope(annotations):
    if type(annotations) is not dict or not annotations:
        _invalid()

    for record_id, entry in annotations.items():
        if not _valid_text(record_id):
            _invalid()
        if type(entry) is not tuple or len(entry) != 2:
            _invalid()

        label, spans = entry
        if type(label) is not str or label not in _LABELS:
            _invalid()
        if type(spans) is not tuple:
            _invalid()
        if not spans and label != "UNKNOWN":
            _invalid()

        seen = set()
        for item in spans:
            if type(item) is not tuple or len(item) != 3:
                _invalid()
            source_id, start, end = item
            if not _valid_text(source_id):
                _invalid()
            if type(start) is not int or type(end) is not int:
                _invalid()
            if start < 0 or start >= end:
                _invalid()
            if item in seen:
                _invalid()
            seen.add(item)

    return set(annotations)


def _sorted_intervals(spans):
    by_source = {}
    for source_id, start, end in spans:
        by_source.setdefault(source_id, []).append((start, end))
    for intervals in by_source.values():
        intervals.sort()
    return by_source


def _has_overlap(left_spans, right_spans):
    left_by_source = _sorted_intervals(left_spans)
    right_by_source = _sorted_intervals(right_spans)

    for source_id, left_intervals in left_by_source.items():
        right_intervals = right_by_source.get(source_id)
        if right_intervals is None:
            continue

        left_index = 0
        right_index = 0
        while (
            left_index < len(left_intervals)
            and right_index < len(right_intervals)
        ):
            left_start, left_end = left_intervals[left_index]
            right_start, right_end = right_intervals[right_index]
            if left_start < right_end and right_start < left_end:
                return True
            if left_end <= right_end:
                left_index += 1
            else:
                right_index += 1

    return False


def summarize(left, right):
    """Return agreement and overlap counts for two validated annotations."""
    left_scope = _validated_scope(left)
    right_scope = _validated_scope(right)
    if left_scope != right_scope:
        _invalid()

    disputed = 0
    agreed = 0
    shared = 0
    separate = 0
    missing = 0

    for record_id, (left_label, left_spans) in left.items():
        right_label, right_spans = right[record_id]
        if left_label != right_label:
            disputed += 1
            continue

        agreed += 1
        if not left_spans or not right_spans:
            missing += 1
        elif _has_overlap(left_spans, right_spans):
            shared += 1
        else:
            separate += 1

    return {
        "total": len(left),
        "disputed": disputed,
        "agreed": agreed,
        "shared": shared,
        "separate": separate,
        "missing": missing,
    }
