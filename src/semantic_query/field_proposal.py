"""Validation and conversion of field-proposal hits to evidence spans."""


_COMMON_KEYS = {"field", "revision", "review", "quote", "start", "end"}
_MODEL_KEYS = {"model", "prompt"}
_OFFLINE_KEYS = {"reviewer", "review_sha256"}
_REVIEWS = {"MODEL_ONLY", "OFFLINE_REVIEW"}
_STATUSES = {"MATCH", "CONFLICT", "UNKNOWN"}
_HEX_DIGITS = frozenset("0123456789abcdef")


def _reject():
    raise ValueError("invalid proposal")


def _plain_string(value):
    return type(value) is str and not any(
        "\ud800" <= character <= "\udfff" for character in value
    )


def _trimmed_nonblank(value):
    return (
        _plain_string(value)
        and bool(value)
        and value == value.strip()
    )


def _validate_hit(hit, *, field, rid, revision, expected):
    if type(hit) is not dict:
        _reject()
    if any(type(key) is not str for key in hit):
        _reject()

    review = hit.get("review")
    if not _plain_string(review) or review not in _REVIEWS:
        _reject()

    proof_keys = _MODEL_KEYS if review == "MODEL_ONLY" else _OFFLINE_KEYS
    required = _COMMON_KEYS | proof_keys
    keys = set(hit)
    if not required <= keys or not keys <= required | {"source_id"}:
        _reject()

    if not _plain_string(hit["field"]) or hit["field"] != field:
        _reject()
    if type(hit["revision"]) is not int or hit["revision"] != revision:
        _reject()
    if "source_id" in hit:
        if not _plain_string(hit["source_id"]) or hit["source_id"] != rid:
            _reject()

    quote = hit["quote"]
    if not _plain_string(quote) or not quote.strip():
        _reject()
    start = hit["start"]
    end = hit["end"]
    if type(start) is not int or type(end) is not int:
        _reject()
    if start < 0 or start >= end or end - start != len(quote):
        _reject()

    if review == "MODEL_ONLY":
        model = hit["model"]
        prompt = hit["prompt"]
        if not _trimmed_nonblank(model) or not _trimmed_nonblank(prompt):
            _reject()
        provenance = (review, model, prompt)
        if expected is not None and (model, prompt) != expected:
            _reject()
    else:
        if expected is not None:
            _reject()
        reviewer = hit["reviewer"]
        digest = hit["review_sha256"]
        if not _trimmed_nonblank(reviewer) or not _plain_string(digest):
            _reject()
        if len(digest) != 64 or any(char not in _HEX_DIGITS for char in digest):
            _reject()
        provenance = (review, reviewer, digest)

    return provenance, {
        "source_id": field,
        "quote": quote,
        "start": start,
        "end": end,
    }


def proposal_spans(proposal, *, field, rid, revision, model=None, prompt=None):
    """Return validated proposal hits as fresh evidence-span dictionaries."""
    if not _trimmed_nonblank(field) or not _trimmed_nonblank(rid):
        _reject()
    if type(revision) is not int or revision <= 0:
        _reject()

    expected = None
    if model is not None or prompt is not None:
        if not _trimmed_nonblank(model) or not _trimmed_nonblank(prompt):
            _reject()
        expected = (model, prompt)

    if type(proposal) not in (list, tuple) or len(proposal) != 2:
        _reject()
    status, hits = proposal
    if not _plain_string(status) or status not in _STATUSES:
        _reject()
    if type(hits) is not list or (not hits and status != "UNKNOWN"):
        _reject()

    first_provenance = None
    spans = []
    for hit in hits:
        provenance, span = _validate_hit(
            hit,
            field=field,
            rid=rid,
            revision=revision,
            expected=expected,
        )
        if first_provenance is None:
            first_provenance = provenance
        elif provenance != first_provenance:
            _reject()
        spans.append(span)

    return spans
