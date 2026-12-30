"""Validation for offline recall promotion vector probes."""


def _fail():
    raise ValueError("invalid recall samples")


def _is_plain_string(value):
    return type(value) is str


def _is_trimmed_utf8_string(value, *, max_length=None):
    if not _is_plain_string(value) or not value or value != value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return max_length is None or len(value) <= max_length


def _has_exact_keys(value, required_keys):
    return (
        type(value) is dict
        and all(type(key) is str for key in value)
        and set(value) == required_keys
    )


def validate_samples(samples, *, fields, temporal) -> None:
    """Validate recall samples without modifying them.

    Raises ValueError when any part of the validation contract is violated.
    """
    if type(temporal) is not bool:
        _fail()
    if type(fields) is not list or not fields:
        _fail()

    field_set = set()
    for field in fields:
        if not _is_trimmed_utf8_string(field) or field in field_set:
            _fail()
        field_set.add(field)

    if type(samples) is not list or not 1 <= len(samples) <= 64:
        _fail()

    required_keys = {"field", "text", "limit", "expected_ids"}
    if temporal:
        required_keys.add("time_view")
    covered_fields = set()
    probe_keys = set()

    for sample in samples:
        if not _has_exact_keys(sample, required_keys):
            _fail()

        field = sample["field"]
        if not _is_trimmed_utf8_string(field) or field not in field_set:
            _fail()
        covered_fields.add(field)

        text = sample["text"]
        if not _is_trimmed_utf8_string(text, max_length=1024):
            _fail()

        limit = sample["limit"]
        if type(limit) is not int or not 1 <= limit <= 1000:
            _fail()

        expected_ids = sample["expected_ids"]
        if (
            type(expected_ids) is not list
            or not expected_ids
            or len(expected_ids) > limit
        ):
            _fail()
        seen_ids = set()
        for expected_id in expected_ids:
            if (
                not _is_trimmed_utf8_string(expected_id)
                or expected_id in seen_ids
            ):
                _fail()
            seen_ids.add(expected_id)

        time_view_key = None
        if temporal:
            time_view = sample["time_view"]
            if not _has_exact_keys(time_view, {"mode", "at", "known_at"}):
                _fail()
            mode = time_view["mode"]
            if not _is_plain_string(mode) or mode not in {
                "current",
                "history",
                "as_of",
            }:
                _fail()
            at = time_view["at"]
            known_at = time_view["known_at"]
            if (
                type(at) is not int
                or not 0 <= at <= 2**63 - 1
                or type(known_at) is not int
                or not 0 <= known_at <= 2**63 - 1
            ):
                _fail()
            time_view_key = (mode, at, known_at)

        probe_key = (field, text, time_view_key)
        if probe_key in probe_keys:
            _fail()
        probe_keys.add(probe_key)

    if covered_fields != field_set:
        _fail()
