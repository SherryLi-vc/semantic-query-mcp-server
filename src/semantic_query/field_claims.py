"""Validation for chunk-relative field claims."""


_KEYS = ("field", "name", "value", "state", "subject", "quote", "start", "end")
_STATES = frozenset(
    {
        "asserted",
        "denied",
        "suspected",
        "quoted",
        "confirmed",
        "withdrawn",
        "unknown",
    }
)
_ERROR = "invalid claim data"


def _fail():
    raise ValueError(_ERROR)


def _plain_string(value):
    return type(value) is str and not any(
        0xD800 <= ord(character) <= 0xDFFF for character in value
    )


def validate_claims(items, *, field, text, offset, allowed):
    """Return validated claims with chunk-relative offsets made absolute."""
    if not _plain_string(field) or not field:
        _fail()
    if not _plain_string(text):
        _fail()
    if type(offset) is not int or offset < 0:
        _fail()
    if type(allowed) is not list or not allowed:
        _fail()
    if any(not _plain_string(name) or not name.strip() for name in allowed):
        _fail()
    if len(set(allowed)) != len(allowed):
        _fail()
    if type(items) is not list or len(items) > 256:
        _fail()

    result = []
    seen = set()
    for item in items:
        if type(item) is not dict or len(item) != len(_KEYS):
            _fail()
        if any(type(key) is not str for key in item) or set(item) != set(_KEYS):
            _fail()

        item_field = item["field"]
        name = item["name"]
        value = item["value"]
        state = item["state"]
        subject = item["subject"]
        quote = item["quote"]
        start = item["start"]
        end = item["end"]

        if not _plain_string(item_field) or item_field != field:
            _fail()
        if not _plain_string(name) or name not in allowed:
            _fail()
        if not _plain_string(value) or not value or value != value.strip():
            _fail()
        if len(value) > 512:
            _fail()
        if not _plain_string(state) or state not in _STATES:
            _fail()
        if not _plain_string(subject) or not subject or subject != subject.strip():
            _fail()
        if len(subject) > 512:
            _fail()
        if not _plain_string(quote) or not quote.strip():
            _fail()
        if type(start) is not int or type(end) is not int:
            _fail()
        if start < 0 or start >= end or end > len(text) or quote != text[start:end]:
            _fail()

        identity = tuple(item[key] for key in _KEYS)
        if identity in seen:
            _fail()
        seen.add(identity)
        result.append(
            {
                "field": item_field,
                "name": name,
                "value": value,
                "state": state,
                "subject": subject,
                "quote": quote,
                "start": start + offset,
                "end": end + offset,
            }
        )

    return result
