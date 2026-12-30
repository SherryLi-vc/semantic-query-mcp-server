"""Compute portions of text not covered by verified quotation claims."""


def _contains_surrogate(value):
    return any("\ud800" <= character <= "\udfff" for character in value)


def _raise_invalid():
    raise ValueError("invalid text or claims")


def uncovered(text, claims):
    """Return maximal half-open intervals not covered by valid claims."""
    if type(text) is not str or type(claims) is not list:
        _raise_invalid()
    if _contains_surrogate(text):
        _raise_invalid()

    text_length = len(text)
    spans = []
    for claim in claims:
        if type(claim) is not dict:
            _raise_invalid()
        try:
            start = claim["start"]
            end = claim["end"]
            quote = claim["quote"]
        except KeyError:
            _raise_invalid()

        if type(start) is not int or type(end) is not int:
            _raise_invalid()
        if not 0 <= start < end <= text_length:
            _raise_invalid()
        if type(quote) is not str or not quote or quote.isspace():
            _raise_invalid()
        if _contains_surrogate(quote):
            _raise_invalid()
        if len(quote) != end - start or not text.startswith(quote, start, end):
            _raise_invalid()
        spans.append((start, end))

    spans.sort()
    gaps = []
    covered_end = 0
    for start, end in spans:
        if start > covered_end:
            gaps.append((covered_end, start))
            covered_end = end
        elif end > covered_end:
            covered_end = end

    if covered_end < text_length:
        gaps.append((covered_end, text_length))
    return gaps
