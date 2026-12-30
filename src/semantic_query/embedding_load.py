"""Exact codepoint-count load accounting for embedding inputs."""

__all__ = ["window_load"]

_CORE_MIN = 1
_CORE_MAX = 8192
_WINDOW_MAX = 24576

_ERROR = "invalid embedding length data"


def window_load(lengths):
    """Summarize exact core and window codepoint counts.

    ``lengths`` must be a plain ``list`` of plain two-tuples
    ``(core_length, window_length)`` of plain ``int`` values satisfying
    ``1 <= core_length <= 8192`` and
    ``core_length <= window_length <= 24576``. The input is never mutated.
    Any violation raises ``ValueError`` with a fixed message that never
    echoes the input.
    """
    if type(lengths) is not list:
        raise ValueError(_ERROR)

    windows = 0
    expanded = 0
    core_chars = 0
    input_chars = 0
    max_input_chars = 0

    for item in lengths:
        if type(item) is not tuple or len(item) != 2:
            raise ValueError(_ERROR)
        core_length = item[0]
        window_length = item[1]
        if type(core_length) is not int or type(window_length) is not int:
            raise ValueError(_ERROR)
        if core_length < _CORE_MIN or core_length > _CORE_MAX:
            raise ValueError(_ERROR)
        if window_length < core_length or window_length > _WINDOW_MAX:
            raise ValueError(_ERROR)
        windows += 1
        core_chars += core_length
        input_chars += window_length
        if window_length > core_length:
            expanded += 1
        if window_length > max_input_chars:
            max_input_chars = window_length

    return {
        "windows": windows,
        "expanded": expanded,
        "core_chars": core_chars,
        "input_chars": input_chars,
        "extra_chars": input_chars - core_chars,
        "max_input_chars": max_input_chars,
    }
