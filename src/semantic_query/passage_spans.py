"""Lossless passage slices for consecutive tokenizer windows."""


def split(text, spans):
    """Return original substrings, extending only across outer whitespace and gaps."""
    if type(text) is not str or not text:
        raise ValueError("text must be a non-empty plain string")
    try:
        iterator = iter(spans)
    except TypeError:
        raise ValueError("spans must be an iterable") from None

    windows = []
    for _ in range(257):
        try:
            span = next(iterator)
        except StopIteration:
            break
        if len(windows) == 256:
            raise ValueError("spans must contain at most 256 windows")
        if type(span) is not tuple or len(span) != 2:
            raise ValueError("each span must be a pair tuple")
        start, end = span
        if type(start) is not int or type(end) is not int:
            raise ValueError("span offsets must be plain integers")
        if not 0 <= start < end <= len(text):
            raise ValueError("span offsets are out of range")
        if windows:
            previous_start, previous_end = windows[-1]
            if start < previous_start or end <= previous_end:
                raise ValueError("spans must be consecutively ordered")
            if start > previous_end and text[previous_end:start].strip():
                raise ValueError("span gaps must contain only whitespace")
        elif text[:start].strip():
            raise ValueError("span prefix must contain only whitespace")
        windows.append((start, end))

    if not windows:
        raise ValueError("at least one span is required")
    if text[windows[-1][1]:].strip():
        raise ValueError("span suffix must contain only whitespace")

    passages = []
    for index, (start, end) in enumerate(windows):
        if index == 0:
            start = 0
        if index == len(windows) - 1:
            end = len(text)
        elif end < windows[index + 1][0]:
            end = windows[index + 1][0]
        passages.append(text[start:end])
    return passages