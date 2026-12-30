"""Validation and unwrapping of stored claim extraction envelopes."""

_ENVELOPE_KEYS = frozenset({
    "field",
    "name",
    "value",
    "state",
    "subject",
    "quote",
    "start",
    "end",
    "model",
    "prompt",
    "dictionary",
    "review",
})
_STRING_KEYS = (
    "field",
    "name",
    "value",
    "state",
    "subject",
    "quote",
    "model",
    "prompt",
    "dictionary",
    "review",
)
_ERROR = "invalid claim envelope"


def _is_plain_string(value):
    return type(value) is str and not any(
        0xD800 <= ord(character) <= 0xDFFF for character in value
    )


def unwrap_claims(records, *, model, prompt, dictionary, offset):
    """Remove extraction metadata and make claim coordinates chunk-relative."""
    if not all(_is_plain_string(value) for value in (model, prompt, dictionary)):
        raise ValueError(_ERROR)
    if type(offset) is not int or offset < 0:
        raise ValueError(_ERROR)
    if type(records) is not list or len(records) > 256:
        raise ValueError(_ERROR)

    unwrapped = []
    for record in records:
        if type(record) is not dict:
            raise ValueError(_ERROR)
        if any(not _is_plain_string(key) for key in record):
            raise ValueError(_ERROR)
        if set(record) != _ENVELOPE_KEYS:
            raise ValueError(_ERROR)
        if any(not _is_plain_string(record[key]) for key in _STRING_KEYS):
            raise ValueError(_ERROR)
        if record["review"] != "PENDING":
            raise ValueError(_ERROR)
        if (
            record["model"] != model
            or record["prompt"] != prompt
            or record["dictionary"] != dictionary
        ):
            raise ValueError(_ERROR)

        start = record["start"]
        end = record["end"]
        if type(start) is not int or type(end) is not int:
            raise ValueError(_ERROR)
        if start < offset or start >= end:
            raise ValueError(_ERROR)

        unwrapped.append({
            "field": record["field"],
            "name": record["name"],
            "value": record["value"],
            "state": record["state"],
            "subject": record["subject"],
            "quote": record["quote"],
            "start": start - offset,
            "end": end - offset,
        })

    return unwrapped
