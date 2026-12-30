"""Aggregate per-chunk observations into field, stage and total counters."""

_STATES = (
    "SUCCESS",
    "EMPTY",
    "FAILED",
    "PENDING",
    "RUNNING",
    "STALE",
    "MISSING",
    "INVALID",
)
_KNOWN_STAGES = frozenset(("lexical", "embed", "extract"))
_STATE_NAMES = frozenset(_STATES)

_LAYOUT_ERROR = "layout must map non-blank field names to unique known stages"
_OBSERVATION_ERROR = "each observation must be an exact (field, stage, state) tuple"
_PAIR_ERROR = "observation does not match an expected field and stage pair"


def _require_text(value, message):
    if type(value) is not str:
        raise ValueError(message)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(message) from None


def _new_counter():
    counter = {state: 0 for state in _STATES}
    counter["expected"] = 0
    counter["resolved"] = 0
    counter["remaining"] = 0
    return counter


def _finalize(counter):
    expected = 0
    for state in _STATES:
        expected += counter[state]
    resolved = counter["SUCCESS"] + counter["EMPTY"]
    counter["expected"] = expected
    counter["resolved"] = resolved
    counter["remaining"] = expected - resolved


def _validated_layout(layout):
    if type(layout) is not dict or not layout:
        raise ValueError(_LAYOUT_ERROR)
    expected = {}
    for field, stages in layout.items():
        _require_text(field, _LAYOUT_ERROR)
        if not field or field != field.strip():
            raise ValueError(_LAYOUT_ERROR)
        if type(stages) is not list or not stages:
            raise ValueError(_LAYOUT_ERROR)
        seen = set()
        for stage in stages:
            _require_text(stage, _LAYOUT_ERROR)
            if stage not in _KNOWN_STAGES or stage in seen:
                raise ValueError(_LAYOUT_ERROR)
            seen.add(stage)
        expected[field] = stages
    return expected


def part_totals(layout, observations):
    """Return counters keyed by field, by stage, and overall.

    ``layout`` maps field names to lists of expected stages; ``observations``
    is consumed exactly once and yields ``(field, stage, state)`` tuples.
    """
    expected = _validated_layout(layout)

    fields = {}
    stages = {}
    pairs = {}
    total = _new_counter()
    for field, stage_list in expected.items():
        row = {}
        for stage in stage_list:
            counter = _new_counter()
            row[stage] = counter
            pairs[(field, stage)] = counter
            if stage not in stages:
                stages[stage] = _new_counter()
        fields[field] = row

    try:
        iterator = iter(observations)
    except TypeError:
        raise ValueError(_OBSERVATION_ERROR) from None

    for item in iterator:
        if type(item) is not tuple or len(item) != 3:
            raise ValueError(_OBSERVATION_ERROR)
        field, stage, state = item
        _require_text(field, _OBSERVATION_ERROR)
        _require_text(stage, _OBSERVATION_ERROR)
        _require_text(state, _OBSERVATION_ERROR)
        if state not in _STATE_NAMES:
            raise ValueError(_OBSERVATION_ERROR)
        counter = pairs.get((field, stage))
        if counter is None:
            raise ValueError(_PAIR_ERROR)
        counter[state] += 1
        stages[stage][state] += 1
        total[state] += 1

    for counter in pairs.values():
        _finalize(counter)
    for counter in stages.values():
        _finalize(counter)
    _finalize(total)
    return {"fields": fields, "stages": stages, "total": total}
