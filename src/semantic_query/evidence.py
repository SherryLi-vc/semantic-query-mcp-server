"""Strict verification of evidence quotes against authorized source strings.

``validate_evidence`` checks that every evidence item quotes an exact,
contiguous code point span ``[start, end)`` of an authorized source.  No
inference, normalization, case folding or whitespace collapsing is applied:
the quote must be byte-for-byte (code point for code point) identical to the
substring it claims to come from.
"""

VALID_STATUSES = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})
_REQUIRED_KEYS = frozenset({"source_id", "quote", "start", "end"})


def _is_int(value):
    # bool is a subclass of int; offsets must be real integers.
    return isinstance(value, int) and not isinstance(value, bool)


def _check_sources(sources):
    if not isinstance(sources, dict):
        raise ValueError("sources must be a dict of source_id -> original text")
    for source_id, text in sources.items():
        if not isinstance(source_id, str) or not source_id:
            raise ValueError("sources keys must be nonempty strings")
        if not isinstance(text, str):
            raise ValueError("sources values must be strings")


def _check_item(item, sources):
    if not isinstance(item, dict):
        raise ValueError("evidence item must be a dict")
    keys = set(item)
    missing = _REQUIRED_KEYS - keys
    if missing:
        raise ValueError(f"evidence item missing keys: {sorted(missing)}")
    extra = keys - _REQUIRED_KEYS
    if extra:
        raise ValueError(f"evidence item has unexpected keys: {sorted(extra)}")

    source_id = item["source_id"]
    if not isinstance(source_id, str) or not source_id:
        raise ValueError("source_id must be a nonempty string")
    if source_id not in sources:
        raise ValueError(f"unauthorized source_id: {source_id!r}")

    quote = item["quote"]
    if not isinstance(quote, str):
        raise ValueError("quote must be a string")
    if not quote.strip():
        raise ValueError("quote must not be blank")

    start = item["start"]
    end = item["end"]
    if not _is_int(start) or not _is_int(end):
        raise ValueError("start and end must be integers (bool is not allowed)")
    if start < 0 or end < 0:
        raise ValueError("start and end must not be negative")

    original = sources[source_id]
    if start > end or end > len(original):
        raise ValueError("offsets must satisfy 0 <= start <= end <= len(source)")

    # Exact code point span. Python str indexing/slicing is already by code
    # point; no normalization is performed on either side of the comparison.
    if original[start:end] != quote:
        raise ValueError("quote does not match the source text at the given offsets")


def validate_evidence(status, evidence, sources):
    """Validate ``evidence`` for ``status`` against ``sources``.

    Raises ``ValueError`` if anything is invalid; returns ``None`` otherwise.
    """
    if not isinstance(status, str) or status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {sorted(VALID_STATUSES)}, got {status!r}")

    if not isinstance(evidence, list):
        raise ValueError("evidence must be a list of dicts")

    _check_sources(sources)

    for item in evidence:
        _check_item(item, sources)

    if status in ("MATCH", "CONFLICT") and not evidence:
        raise ValueError(f"{status} requires at least one valid quote")
