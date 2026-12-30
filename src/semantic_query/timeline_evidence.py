"""Validation for timeline evidence."""


_TIME_KEYS = {"occurred", "recorded", "until"}


def _invalid():
    raise ValueError("invalid timeline evidence")


def _is_utf8_text(value):
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _valid_key(key):
    return type(key) is str and _is_utf8_text(key)


def _matches(value, expected):
    return type(value) is type(expected) and value == expected


def check_times(hits, *, subject, occurred, recorded, until) -> None:
    """Validate trusted event metadata and its timeline evidence."""
    if (
        type(subject) is not str
        or not subject
        or subject != subject.strip()
        or not _is_utf8_text(subject)
    ):
        _invalid()
    if type(occurred) is not int or type(recorded) is not int:
        _invalid()
    if until is not None and (type(until) is not int or until <= occurred):
        _invalid()

    if type(hits) is not list:
        _invalid()

    for hit in hits:
        if type(hit) is not dict or not all(_valid_key(key) for key in hit):
            _invalid()
        if "subject" not in hit or "time" not in hit:
            _invalid()
        if not _matches(hit["subject"], subject):
            _invalid()

        time = hit["time"]
        if type(time) is not dict or not all(_valid_key(key) for key in time):
            _invalid()
        if set(time) != _TIME_KEYS:
            _invalid()
        if not _matches(time["occurred"], occurred):
            _invalid()
        if not _matches(time["recorded"], recorded):
            _invalid()
        if not _matches(time["until"], until):
            _invalid()
