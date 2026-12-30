"""Bind event identifiers from authorized source records to text fields.

``bind_events`` resolves, for each text field, the event identifier stored in
the structural column named by an explicit mapping. ``verify_event`` checks a
supplied event identifier against that resolution. Nothing is guessed or
normalized: identifiers are returned exactly as stored or rejected.
"""

_ERR_MAPPING_TYPE = "mapping must be a plain dict"
_ERR_MAPPING_EMPTY = "mapping must not be empty"
_ERR_MAPPING_NAME = "mapping names must be trimmed nonblank plain strings"
_ERR_OVERLAP = "structural column must not overlap a text field"
_ERR_ROW_TYPE = "row must be a plain dict"
_ERR_ROW_KEY = "row keys must be trimmed nonblank plain strings"
_ERR_MISSING = "row must contain every mapped field and column"
_ERR_EVENT_ID = "invalid event identifier"
_ERR_UNKNOWN_FIELD = "unknown event field"
_ERR_EVENT_ID_TYPE = "event identifier must be a plain string or None"
_ERR_MISMATCH = "event identifier does not match bound value"


def _is_plain_str(value):
    return type(value) is str


def _has_surrogate(value):
    return any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def _is_clean_identifier(value):
    """Exact builtin str, nonblank, no surrounding whitespace, no surrogates."""
    if not _is_plain_str(value):
        return False
    if value == "" or value.strip() != value:
        return False
    return not _has_surrogate(value)


def bind_events(mapping, row):
    """Resolve event identifiers for every text field in ``mapping``.

    ``mapping`` is a plain nonempty dict of text field name -> structural
    column name. ``row`` is a plain dict that must contain every mapped field
    and column. Structural values of ``None`` or ``""`` mean a missing event
    and resolve to ``None``. Any other structural value must be a trimmed
    nonblank plain string without surrogates.

    Returns a fresh dict of text field -> event identifier or ``None``.
    Raises ``ValueError`` on any invalid input, without echoing the input.
    """
    if type(mapping) is not dict:
        raise ValueError(_ERR_MAPPING_TYPE)
    if not mapping:
        raise ValueError(_ERR_MAPPING_EMPTY)

    for field, column in mapping.items():
        if not _is_clean_identifier(field) or not _is_clean_identifier(column):
            raise ValueError(_ERR_MAPPING_NAME)
    for column in mapping.values():
        if column in mapping:
            raise ValueError(_ERR_OVERLAP)

    if type(row) is not dict:
        raise ValueError(_ERR_ROW_TYPE)
    for key in row:
        if not _is_clean_identifier(key):
            raise ValueError(_ERR_ROW_KEY)
    for name in mapping:
        if name not in row:
            raise ValueError(_ERR_MISSING)
    for column in mapping.values():
        if column not in row:
            raise ValueError(_ERR_MISSING)

    resolved = {}
    for column in mapping.values():
        if column in resolved:
            continue
        value = row[column]
        if value is None or (type(value) is str and value == ""):
            resolved[column] = None
        elif _is_clean_identifier(value):
            resolved[column] = value
        else:
            raise ValueError(_ERR_EVENT_ID)

    return {field: resolved[column] for field, column in mapping.items()}


def verify_event(mapping, row, field, event_id):
    """Verify ``event_id`` equals the bound event for ``field``.

    Returns ``None`` when ``field`` exists in ``mapping`` and ``event_id`` is
    an exact plain ``str`` or ``None`` equal to ``bind_events(mapping,
    row)[field]``. Raises ``ValueError`` otherwise, without echoing input.
    """
    if type(mapping) is not dict or not _is_plain_str(field) or field not in mapping:
        raise ValueError(_ERR_UNKNOWN_FIELD)
    if event_id is not None and not _is_plain_str(event_id):
        raise ValueError(_ERR_EVENT_ID_TYPE)
    bound = bind_events(mapping, row)
    if bound[field] != event_id:
        raise ValueError(_ERR_MISMATCH)
    return None
