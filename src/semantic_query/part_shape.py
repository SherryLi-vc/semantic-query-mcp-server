"""Validate streamed part entries and classify unexpected parts."""


_ALLOWED_KINDS = frozenset(("lexical", "embed", "extract"))
_ERROR_MESSAGE = "invalid input"


def unexpected_parts(stages, width, revision, entries):
    """Return None, 'STALE', or 'ERROR' for a stream of part entries."""
    if type(stages) is not list or not stages:
        raise ValueError(_ERROR_MESSAGE)

    configured = set()
    for stage in stages:
        if (
            type(stage) is not str
            or stage not in _ALLOWED_KINDS
            or stage in configured
        ):
            raise ValueError(_ERROR_MESSAGE)
        configured.add(stage)

    if type(width) is not int or width <= 0:
        raise ValueError(_ERROR_MESSAGE)
    if type(revision) is not int or revision <= 0:
        raise ValueError(_ERROR_MESSAGE)

    seen = set()
    result = None

    for entry in entries:
        if type(entry) is not tuple or len(entry) != 3:
            raise ValueError(_ERROR_MESSAGE)
        kind, part, rev = entry

        if type(kind) is not str or not kind or kind != kind.strip():
            raise ValueError(_ERROR_MESSAGE)
        try:
            kind.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError(_ERROR_MESSAGE) from None

        if type(part) is not int or part < 0:
            raise ValueError(_ERROR_MESSAGE)
        if type(rev) is not int or rev <= 0:
            raise ValueError(_ERROR_MESSAGE)

        key = (kind, part)
        if key in seen:
            raise ValueError(_ERROR_MESSAGE)
        seen.add(key)

        if kind not in configured:
            result = "ERROR"
        elif part >= width:
            if rev >= revision:
                result = "ERROR"
            elif result is None:
                result = "STALE"

    return result
