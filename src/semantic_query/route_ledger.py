"""Validation for the optional retrieval route audit trail."""

import math


_LANES = frozenset({"lexical", "term", "attribute", "embed"})
_TRACE_KEYS = frozenset(
    {
        "record_id",
        "revision",
        "index_version",
        "predicate",
        "field",
        "lane",
        "rank",
        "spans",
        "score",
        "phrase",
    }
)
_SPAN_KEYS = frozenset({"quote", "start", "end", "first_chunk", "last_chunk"})


def _invalid():
    raise ValueError("invalid route ledger")


def _string(value, *, trimmed=False, nonblank=False):
    if type(value) is not str:
        _invalid()
    if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
        _invalid()
    if trimmed and (not value or value != value.strip()):
        _invalid()
    if nonblank and not value.strip():
        _invalid()


def _positive_int(value):
    if type(value) is not int or value <= 0:
        _invalid()


def _exact_dict(value, keys):
    if type(value) is not dict:
        _invalid()
    if any(type(key) is not str for key in value):
        _invalid()
    if set(value) != keys:
        _invalid()


def _validate_spans(spans):
    if type(spans) is not list or not spans:
        _invalid()

    seen = set()
    for span in spans:
        _exact_dict(span, _SPAN_KEYS)
        quote = span["quote"]
        _string(quote, nonblank=True)

        for key in ("start", "end", "first_chunk", "last_chunk"):
            value = span[key]
            if type(value) is not int or value < 0:
                _invalid()

        start = span["start"]
        end = span["end"]
        first_chunk = span["first_chunk"]
        last_chunk = span["last_chunk"]
        if end - start != len(quote) or first_chunk > last_chunk:
            _invalid()

        identity = (quote, start, end, first_chunk, last_chunk)
        if identity in seen:
            _invalid()
        seen.add(identity)


def verify_routes(routes, traces, *, record_id, revision, index_version):
    """Validate an ordered route ledger without inspecting source text or chunks."""
    _string(record_id, trimmed=True)
    _string(index_version, trimmed=True)
    _positive_int(revision)

    if type(routes) is not list or type(traces) is not list:
        _invalid()
    if len(routes) != len(traces):
        _invalid()

    witnesses = set()
    for route, trace in zip(routes, traces):
        if type(route) is not list or len(route) != 3:
            _invalid()
        predicate, field, lane = route
        _string(predicate, trimmed=True)
        _string(field, trimmed=True)
        if type(lane) is not str or lane not in _LANES:
            _invalid()

        _exact_dict(trace, _TRACE_KEYS)
        _string(trace["record_id"], trimmed=True)
        _string(trace["index_version"], trimmed=True)
        _string(trace["predicate"], trimmed=True)
        _string(trace["field"], trimmed=True)
        _positive_int(trace["revision"])
        _positive_int(trace["rank"])
        if type(trace["lane"]) is not str or trace["lane"] not in _LANES:
            _invalid()

        if trace["record_id"] != record_id:
            _invalid()
        if trace["revision"] != revision:
            _invalid()
        if trace["index_version"] != index_version:
            _invalid()
        if (trace["predicate"], trace["field"], trace["lane"]) != (
            predicate,
            field,
            lane,
        ):
            _invalid()

        spans = trace["spans"]
        score = trace["score"]
        phrase = trace["phrase"]
        _validate_spans(spans)

        if lane in ("lexical", "term"):
            if len(spans) != 1 or score is not None:
                _invalid()
            _string(phrase, nonblank=True)
        elif lane == "embed":
            if len(spans) != 1 or phrase is not None:
                _invalid()
            span = spans[0]
            if span["first_chunk"] != span["last_chunk"]:
                _invalid()
            if type(score) is not float or not math.isfinite(score):
                _invalid()
            if not -1.0001 <= score <= 1.0001:
                _invalid()
        else:
            if score is not None or phrase is not None:
                _invalid()

        witness = (predicate, field, lane, phrase)
        if witness in witnesses:
            _invalid()
        witnesses.add(witness)

    return None
