"""Extraction of a window of Unicode code points around an aligned core."""

_WIDTH_MAX = 8192
_SURROGATE_LO = 0xD800
_SURROGATE_HI = 0xDFFF


def _require_int(value, name):
    if type(value) is not int:
        raise ValueError(name + " must be an int")
    return value


def _reject_surrogates(window):
    for char in window:
        code = ord(char)
        if _SURROGATE_LO <= code <= _SURROGATE_HI:
            raise ValueError("window contains an invalid surrogate character")


def extraction_window(text, *, start, width, context):
    """Return ``(absolute_window_start, substring)`` for an aligned core.

    ``core`` is ``text[start:start + width]``.  When the core is empty or
    whitespace-only it is returned unchanged at ``start``.  Otherwise the core
    is extended by ``context`` code points on each side, clipped to the text
    bounds.  Only the returned substring is checked for lone surrogates.
    """
    if type(text) is not str:
        raise ValueError("text must be a plain str")
    _require_int(start, "start")
    _require_int(width, "width")
    _require_int(context, "context")

    if width < 1 or width > _WIDTH_MAX:
        raise ValueError("width must be between 1 and 8192")
    if context < 0 or context > width:
        raise ValueError("context must be between 0 and width")
    if start < 0 or start % width != 0:
        raise ValueError("start must be a nonnegative multiple of width")

    length = len(text)
    if length == 0:
        if start != 0:
            raise ValueError("start must be 0 for empty text")
    elif start >= length:
        raise ValueError("start must be smaller than the text length")

    core = text[start:start + width]
    if not core or core.isspace():
        window_start = start
        window = core
    else:
        window_start = start - min(context, start)
        window_end = min(length, start + width + context)
        window = text[window_start:window_end]

    _reject_surrogates(window)
    return (window_start, window)
