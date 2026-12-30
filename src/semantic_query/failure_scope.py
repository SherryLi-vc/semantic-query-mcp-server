"""Compute the allowed failed-work lanes for a job."""

_ALLOWED_STAGES = frozenset({"lexical", "embed", "extract"})
_OPTION_KEYS = frozenset({"field", "kind", "size", "cursor"})


def _check_text(value):
    if type(value) is not str:
        raise ValueError("invalid string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("invalid string") from None
    return value


def _check_field_name(value):
    _check_text(value)
    if not value or value != value.strip():
        raise ValueError("invalid field name")
    return value


def _check_stage(value):
    _check_text(value)
    if value not in _ALLOWED_STAGES:
        raise ValueError("invalid stage")
    return value


def _check_layout(layout):
    if type(layout) is not dict or not layout:
        raise ValueError("invalid layout")
    checked = {}
    for field, stage_list in layout.items():
        _check_field_name(field)
        if type(stage_list) is not list or not stage_list:
            raise ValueError("invalid layout")
        seen = set()
        for stage in stage_list:
            _check_stage(stage)
            if stage in seen:
                raise ValueError("invalid layout")
            seen.add(stage)
        checked[field] = seen
    return checked


def _check_stages(stages):
    if type(stages) is not list or not stages:
        raise ValueError("invalid stages")
    seen = set()
    for stage in stages:
        _check_stage(stage)
        if stage in seen:
            raise ValueError("invalid stages")
        seen.add(stage)
    return seen


def _check_options(options):
    if type(options) is not dict:
        raise ValueError("invalid options")
    filters = {}
    for key, value in options.items():
        if type(key) is not str or key not in _OPTION_KEYS:
            raise ValueError("invalid options")
        if key in ("field", "kind"):
            filters[key] = _check_text(value)
        elif key == "size":
            if type(value) is not int or not 1 <= value <= 100:
                raise ValueError("invalid size")
    return filters


def failure_scope(options, *, layout, stages):
    """Return the sorted list of allowed (field, kind) failed-work lanes."""
    checked_layout = _check_layout(layout)
    job_stages = _check_stages(stages)
    filters = _check_options(options)

    lanes = set()
    for field, field_stages in checked_layout.items():
        for stage in field_stages & job_stages:
            lanes.add((field, stage))

    if not filters:
        return sorted(lanes)

    if "field" in filters:
        lanes = {lane for lane in lanes if lane[0] == filters["field"]}
    if "kind" in filters:
        lanes = {lane for lane in lanes if lane[1] == filters["kind"]}
    if not lanes:
        raise ValueError("empty scope")
    return sorted(lanes)
