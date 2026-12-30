"""Strict validation for embedding-context window specifications."""


_WINDOW_KEYS = {"field", "start", "end", "quote"}
_ERROR_MESSAGE = "invalid embedding context input"


def _reject():
    raise ValueError(_ERROR_MESSAGE)


def _validate_identifier(value):
    if type(value) is not str or not value.strip() or value != value.strip():
        _reject()
    try:
        value.encode("utf-8")
    except UnicodeError:
        _reject()


def _validate_dimensions(widths, contexts):
    if type(widths) is not dict or not widths:
        _reject()
    for field, width in widths.items():
        _validate_identifier(field)
        if type(width) is not int or not 1 <= width <= 8192:
            _reject()

    if type(contexts) is not dict:
        _reject()
    for field, context in contexts.items():
        _validate_identifier(field)
        if field not in widths:
            _reject()
        if type(context) is not int or not 1 <= context <= widths[field]:
            _reject()


def _validate_window(window, widths, contexts):
    if type(window) is not dict or len(window) != len(_WINDOW_KEYS):
        _reject()
    for key in window:
        if type(key) is not str or key not in _WINDOW_KEYS:
            _reject()

    field = window["field"]
    _validate_identifier(field)
    if field not in widths or field not in contexts:
        _reject()

    start = window["start"]
    end = window["end"]
    quote = window["quote"]
    if type(start) is not int or start < 0:
        _reject()
    if type(end) is not int or type(quote) is not str:
        _reject()
    try:
        quote.encode("utf-8")
    except UnicodeError:
        _reject()
    if not quote.strip():
        _reject()
    if end != start + len(quote):
        _reject()
    if len(quote) > widths[field] + 2 * contexts[field]:
        _reject()


def _validate_windows(windows, widths, contexts):
    if type(windows) is not dict:
        _reject()
    for predicate, window in windows.items():
        _validate_identifier(predicate)
        _validate_window(window, widths, contexts)


def validate_contexts(widths, contexts, windows, *, expected):
    """Validate both window mappings and require their exact equality."""
    _validate_dimensions(widths, contexts)
    _validate_windows(windows, widths, contexts)
    _validate_windows(expected, widths, contexts)
    if windows != expected:
        _reject()
