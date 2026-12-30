"""Classify literal phrase occurrences against fixed-width cores."""


def phrase_gaps(text, phrase, width, context):
    """Return the total, outside, and greedily suppressed occurrence counts."""
    if (
        type(text) is not str
        or type(phrase) is not str
        or type(width) is not int
        or type(context) is not int
        or not 1 <= width <= 8192
        or not 0 <= context <= width
    ):
        raise ValueError("invalid input")

    if any("\ud800" <= char <= "\udfff" for char in text) or any(
        "\ud800" <= char <= "\udfff" for char in phrase
    ):
        raise ValueError("invalid input")

    phrase_length = len(phrase)
    leading_whitespace = 0
    while (
        leading_whitespace < phrase_length
        and phrase[leading_whitespace].isspace()
    ):
        leading_whitespace += 1
    if leading_whitespace == phrase_length:
        raise ValueError("invalid input")

    total = 0
    outside = 0
    suppressed = 0
    previous_core = -1
    previous_end = -1
    start = text.find(phrase)

    while start != -1:
        total += 1
        end = start + phrase_length
        anchor = start + leading_whitespace
        core_start = (anchor // width) * width

        if start < core_start - context or end > core_start + width + context:
            outside += 1
        elif context == 0:
            if core_start != previous_core:
                previous_core = core_start
                previous_end = -1
            if start < previous_end:
                suppressed += 1
            else:
                previous_end = end

        start = text.find(phrase, start + 1)

    return total, outside, suppressed
