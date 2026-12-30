"""Per-step counts of newly included candidate IDs per retrieval lane."""

_LANES = ("sql_like", "fts", "dense", "hybrid", "attributes", "review")
_CAPPED = ("fts", "dense", "hybrid", "attributes", "review")
_LOW_SURROGATE = "\ud800"
_HIGH_SURROGATE = "\udfff"


def _fail():
    raise ValueError("invalid candidate_steps input")


def _has_surrogate(text):
    for char in text:
        if _LOW_SURROGATE <= char <= _HIGH_SURROGATE:
            return True
    return False


def _parse_scope(scope):
    if type(scope) is not list or not scope:
        _fail()
    ids = set()
    for item in scope:
        if type(item) is not str:
            _fail()
        if not item or item != item.strip():
            _fail()
        if _has_surrogate(item):
            _fail()
        if item in ids:
            _fail()
        ids.add(item)
    return ids


def _parse_pools(pools, scope_ids):
    if type(pools) is not dict or len(pools) != len(_LANES):
        _fail()
    for key in pools:
        if type(key) is not str:
            _fail()
    if set(pools) != set(_LANES):
        _fail()
    current = {}
    for lane in _LANES:
        value = pools[lane]
        if type(value) is not list:
            _fail()
        members = set()
        for item in value:
            if type(item) is not str:
                _fail()
            if item not in scope_ids:
                _fail()
            if item in members:
                _fail()
            members.add(item)
        current[lane] = members
    return current


def _parse_steps(scope_ids, steps):
    if type(steps) is not list or not steps:
        _fail()
    parsed = []
    previous_limit = None
    previous = None
    for step in steps:
        if type(step) is not tuple or len(step) != 2:
            _fail()
        limit, pools = step
        if type(limit) is not int or limit <= 0:
            _fail()
        if previous_limit is not None and limit <= previous_limit:
            _fail()
        current = _parse_pools(pools, scope_ids)
        for lane in _CAPPED:
            if len(current[lane]) > limit:
                _fail()
        if current["review"] != current["hybrid"]:
            _fail()
        if previous is not None:
            for lane in _LANES:
                before = previous[lane]
                after = current[lane]
                if not before <= after:
                    _fail()
                if len(before) < previous_limit and after != before:
                    _fail()
        parsed.append(current)
        previous_limit = limit
        previous = current
    return parsed


def candidate_steps(scope, steps):
    """Return per-step counts of newly included IDs for each lane."""
    scope_ids = _parse_scope(scope)
    parsed = _parse_steps(scope_ids, steps)
    result = []
    previous = None
    for current in parsed:
        row = {}
        for lane in _LANES:
            if previous is None:
                row[lane] = len(current[lane])
            else:
                row[lane] = len(current[lane] - previous[lane])
        result.append(row)
        previous = current
    return result
