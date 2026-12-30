def owned_claims(claims, *, start, width):
    if (
        type(start) is not int
        or type(width) is not int
        or start < 0
        or not 1 <= width <= 8192
        or start % width != 0
    ):
        raise ValueError("invalid input")

    if type(claims) is not list or len(claims) > 256:
        raise ValueError("invalid input")

    validated = []
    for claim in claims:
        if type(claim) is not dict:
            raise ValueError("invalid input")
        if any(type(key) is not str for key in claim):
            raise ValueError("invalid input")
        if any(
            _contains_surrogate(value)
            for value in claim.keys()
            if type(value) is str
        ) or any(
            type(value) is str and _contains_surrogate(value)
            for value in claim.values()
        ):
            raise ValueError("invalid input")
        if not {"quote", "start", "end"}.issubset(claim):
            raise ValueError("invalid input")

        quote = claim["quote"]
        claim_start = claim["start"]
        claim_end = claim["end"]
        if type(quote) is not str:
            raise ValueError("invalid input")
        stripped = quote.lstrip()
        if not stripped:
            raise ValueError("invalid input")
        if type(claim_start) is not int or type(claim_end) is not int:
            raise ValueError("invalid input")
        if not 0 <= claim_start < claim_end:
            raise ValueError("invalid input")
        if claim_end - claim_start != len(quote):
            raise ValueError("invalid input")

        first_character = claim_start + len(quote) - len(stripped)
        validated.append((claim, first_character))

    stop = start + width
    return [
        dict(claim)
        for claim, first_character in validated
        if start <= first_character < stop
    ]


def _contains_surrogate(value):
    return any("\ud800" <= character <= "\udfff" for character in value)
