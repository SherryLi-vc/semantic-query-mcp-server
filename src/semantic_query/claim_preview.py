"""Build merged source excerpts for schema-validated claims."""


def _validate_utf8_string(value):
    if type(value) is not str:
        raise ValueError("invalid input")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("invalid input") from None


def preview_claims(text, claims, *, radius):
    """Return disjoint, padded claim contexts while retaining source offsets."""
    _validate_utf8_string(text)
    if type(claims) is not list:
        raise ValueError("invalid input")
    if type(radius) is not int or not 0 <= radius <= 256:
        raise ValueError("invalid input")

    intervals = []
    text_length = len(text)
    for index, claim in enumerate(claims):
        if type(claim) is not dict:
            raise ValueError("invalid input")
        for key in claim:
            _validate_utf8_string(key)
        try:
            start = claim["start"]
            end = claim["end"]
            quote = claim["quote"]
        except KeyError:
            raise ValueError("invalid input") from None

        if type(start) is not int or type(end) is not int:
            raise ValueError("invalid input")
        if type(quote) is not str:
            raise ValueError("invalid input")
        if not 0 <= start < end <= text_length:
            raise ValueError("invalid input")
        if not quote.strip() or quote != text[start:end]:
            raise ValueError("invalid input")

        intervals.append(
            (max(0, start - radius), min(text_length, end + radius), index)
        )

    intervals.sort(key=lambda interval: (interval[0], interval[1], interval[2]))
    groups = []
    group_start = 0
    group_end = 0
    indices = []

    for start, end, index in intervals:
        if indices and start > group_end:
            groups.append(
                {
                    "start": group_start,
                    "end": group_end,
                    "excerpt": text[group_start:group_end],
                    "indices": sorted(indices),
                }
            )
            indices = []
        if not indices:
            group_start = start
            group_end = end
        elif end > group_end:
            group_end = end
        indices.append(index)

    if indices:
        groups.append(
            {
                "start": group_start,
                "end": group_end,
                "excerpt": text[group_start:group_end],
                "indices": sorted(indices),
            }
        )
    return groups
