"""Conservative per-pass work bounds for configured extraction fields.

The :func:`workload` function derives lower/upper work bounds purely from
the supplied configuration. It never performs model calls, filesystem access,
or any other side effect, and it never mutates its inputs.
"""

_LEXICAL = "lexical"
_EMBED = "embed"
_EXTRACT = "extract"
_STAGE_ORDER = (_LEXICAL, _EMBED, _EXTRACT)
_VALID_STAGES = frozenset(_STAGE_ORDER)
_FIELD_KEYS = frozenset(("stages", "chunks", "oversized"))
_ERROR_MESSAGE = "invalid workload configuration"


def _reject():
    """Raise the generic configuration error without echoing input."""
    raise ValueError(_ERROR_MESSAGE)


def _is_clean_text(value):
    """Return True for a plain ``str`` free of surrogate code points."""
    if type(value) is not str:
        return False
    for char in value:
        if 0xD800 <= ord(char) <= 0xDFFF:
            return False
    return True


def _check_stage_list(value):
    """Validate a nonempty plain list of distinct known stage names."""
    if type(value) is not list or not value:
        _reject()
    seen = set()
    for stage in value:
        if type(stage) is not str or stage not in _VALID_STAGES or stage in seen:
            _reject()
        seen.add(stage)


def _check_nonnegative_int(value):
    """Validate a plain nonnegative ``int`` (bool is not accepted)."""
    if type(value) is not int or value < 0:
        _reject()


def _check_columns(columns):
    """Validate the ``columns`` mapping and return it unchanged."""
    if type(columns) is not dict:
        _reject()
    for name, config in columns.items():
        if not _is_clean_text(name) or not name or name != name.strip():
            _reject()
        if type(config) is not dict or set(config) != _FIELD_KEYS:
            _reject()
        _check_stage_list(config["stages"])
        chunks = config["chunks"]
        _check_nonnegative_int(chunks)
        _check_nonnegative_int(config["oversized"])
        if config["oversized"] > chunks:
            _reject()
    return columns


def workload(columns, stages, model_extract, attempts):
    """Return conservative per-pass work bounds for ``columns``.

    ``columns`` maps trimmed, nonblank field names to exact dicts with keys
    ``stages`` (nonempty plain list of distinct stage names), ``chunks``
    (nonnegative plain int) and ``oversized`` (nonnegative plain int not
    exceeding ``chunks``). ``stages`` selects the stages to bound using the
    same schema, ``model_extract`` is a plain bool, and ``attempts`` is a
    positive plain int.

    The result is a plain dict with keys ``by_field``, ``model_calls``,
    ``embedding_batches`` and ``cost``. Bounds are ``[lower, upper]`` pairs
    where ``None`` marks an upper bound that cannot be known statically.
    """
    _check_columns(columns)
    _check_stage_list(stages)
    if type(model_extract) is not bool:
        _reject()
    if type(attempts) is not int or attempts <= 0:
        _reject()

    selected = set(stages)
    extract_selected = _EXTRACT in selected
    embed_selected = _EMBED in selected

    by_field = {}
    extract_billable = 0
    embed_total = 0
    for name, config in columns.items():
        configured = set(config["stages"])
        chunks = config["chunks"]
        oversized = config["oversized"]

        entry = {}
        for stage in _STAGE_ORDER:
            if stage in selected and stage in configured:
                entry[stage] = chunks
        if extract_selected and _EXTRACT in configured:
            entry["extract_over_budget"] = oversized
            extract_billable += chunks - oversized
        else:
            entry["extract_over_budget"] = 0
        if embed_selected and _EMBED in configured:
            embed_total += chunks
        by_field[name] = entry

    model_calls_upper = attempts * extract_billable if model_extract else 0
    embedding_upper = attempts * embed_total
    cost = [0, None] if model_calls_upper > 0 else [0, 0]

    return {
        "by_field": by_field,
        "model_calls": [0, model_calls_upper],
        "embedding_batches": [0, embedding_upper],
        "cost": cost,
    }
