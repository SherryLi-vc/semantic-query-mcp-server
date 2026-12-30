"""Project phrase channels onto record fields via an injected locator."""

_LEXICAL = "lexical"
_TERM = "term"
_MIN_WIDTH = 1
_MAX_WIDTH = 8192
_ERROR = "invalid phrase projection input"


def _fail():
    raise ValueError(_ERROR)


def _plain_utf8(text):
    """Return True for an exact str without lone surrogates."""
    if type(text) is not str:
        return False
    for char in text:
        if 0xD800 <= ord(char) <= 0xDFFF:
            return False
    return True


def _trimmed_name(name):
    """Return True for an exact trimmed nonblank UTF8 string."""
    if not _plain_utf8(name):
        return False
    stripped = name.strip()
    return bool(stripped) and name == stripped


def _valid_value(value):
    """Return True for None or a plain UTF8 string."""
    return value is None or _plain_utf8(value)


def _parse_channels(original, channels):
    """Validate channels and resolve field values without invoking locate."""
    parsed = []
    seen_channels = set()
    predicate_fields = {}
    lexical_predicates = set()
    predicate_phrases = {}
    field_widths = {}
    for channel in channels:
        if type(channel) is not tuple or len(channel) != 5:
            _fail()
        predicate, field, lane, phrase, width = channel
        if not _trimmed_name(predicate) or not _trimmed_name(field):
            _fail()
        if type(lane) is not str or lane not in (_LEXICAL, _TERM):
            _fail()
        if not _plain_utf8(phrase) or not phrase.strip():
            _fail()
        if type(width) is not int or not _MIN_WIDTH <= width <= _MAX_WIDTH:
            _fail()
        key = (predicate, field, lane, phrase, width)
        if key in seen_channels:
            _fail()
        seen_channels.add(key)
        if predicate in predicate_fields and predicate_fields[predicate] != field:
            _fail()
        predicate_fields[predicate] = field
        if lane == _LEXICAL:
            if predicate in lexical_predicates:
                _fail()
            lexical_predicates.add(predicate)
        phrases = predicate_phrases.setdefault(predicate, set())
        if phrase in phrases:
            _fail()
        phrases.add(phrase)
        if field in field_widths and field_widths[field] != width:
            _fail()
        field_widths[field] = width
        if field not in original:
            _fail()
        value = original[field]
        if not _valid_value(value):
            _fail()
        parsed.append((predicate, field, lane, phrase, width, value))
    return parsed


def phrase_hits(original, *, channels, locate):
    """Return (predicate, field, lane, phrase) tuples for hitting channels.

    Channels are validated in full before the injected locate callable is
    used. locate is called exactly once per channel whose referenced field
    holds nonblank text, as locate(text, phrase, width=width); None means a
    miss and a nonempty plain dict means a hit. Results keep channel order.
    """
    if type(original) is not dict:
        _fail()
    if type(channels) is not list:
        _fail()
    if not callable(locate):
        _fail()
    parsed = _parse_channels(original, channels)
    hits = []
    for predicate, field, lane, phrase, width, value in parsed:
        if value is None or not value.strip():
            continue
        result = locate(value, phrase, width=width)
        if result is None:
            continue
        if type(result) is not dict or not result:
            _fail()
        hits.append((predicate, field, lane, phrase))
    return hits
