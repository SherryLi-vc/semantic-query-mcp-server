"""Validation for the optional lexical recall supplement."""


def _valid_text(text):
    return (
        type(text) is str
        and 1 <= len(text) <= 128
        and bool(text.strip())
        and "\0" not in text
        and not any("\ud800" <= char <= "\udfff" for char in text)
    )


def normalize_recall(value, candidate_limit):
    """Return a detached, validated recall configuration, or None if disabled."""
    if type(candidate_limit) is not int or not 1 <= candidate_limit <= 1000:
        raise ValueError("candidate_limit must be an integer from 1 to 1000")
    if value is None:
        return None
    if type(value) is not dict:
        raise ValueError("recall configuration must be a plain dict")

    fields = {"terms", "max_extra", "synonyms", "operator"}
    if set(value) - fields:
        raise ValueError("recall configuration contains unknown fields")
    if "terms" not in value or "max_extra" not in value:
        raise ValueError("recall configuration requires terms and max_extra")

    terms = value["terms"]
    if (
        type(terms) is not list
        or not 1 <= len(terms) <= 12
        or not all(_valid_text(term) for term in terms)
        or len(set(terms)) != len(terms)
    ):
        raise ValueError("terms must contain 1 to 12 unique valid strings")

    max_extra = value["max_extra"]
    if type(max_extra) is not int or max_extra < 1:
        raise ValueError("max_extra must be a positive integer")
    if candidate_limit + max_extra > 1000:
        raise ValueError("candidate_limit and max_extra exceed the total limit")

    synonyms = value.get("synonyms", {})
    if type(synonyms) is not dict:
        raise ValueError("synonyms must be a dict")
    for term, alternatives in synonyms.items():
        if term not in terms:
            raise ValueError("synonym keys must be terms")
        if (
            type(alternatives) is not list
            or len(alternatives) > 8
            or not all(_valid_text(text) for text in alternatives)
            or len(set(alternatives)) != len(alternatives)
        ):
            raise ValueError("synonym lists must contain at most 8 unique valid strings")

    operator = value.get("operator", "AND")
    if type(operator) is not str or operator not in ("AND", "OR"):
        raise ValueError("operator must be AND or OR")

    return {
        "terms": list(terms),
        "max_extra": max_extra,
        "synonyms": {term: list(alternatives) for term, alternatives in synonyms.items()},
        "operator": operator,
    }
