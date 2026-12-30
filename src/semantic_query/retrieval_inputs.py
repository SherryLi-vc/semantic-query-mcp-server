"""Validation and normalization of retrieval inputs.

Stdlib only. No implicit synthesis of queries, no handling of exclusion or
optional constraint definitions, and no mutation of the supplied plan.
"""

import math
import numbers
import struct
from collections.abc import Mapping
from itertools import islice

__all__ = ["dense_vector", "retrieval_texts", "sparse_vector"]

MAX_TEXT_LENGTH = 4096
MAX_QUERY_LIMIT = 16
MAX_DENSE_DIMENSION = 8192
MAX_SPARSE_ENTRIES = 65536
MAX_SPARSE_INDEX = 2 ** 32 - 1


def _require_int(value, name, error):
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise TypeError("%s must be an integer" % name)
    value = int(value)
    if value < error[0] or value > error[1]:
        raise ValueError("%s must be between %d and %d" % (name, error[0], error[1]))
    return value


def _as_text(value, name):
    if not isinstance(value, str):
        raise TypeError("%s must be a string" % name)
    if len(value) > MAX_TEXT_LENGTH:
        raise ValueError(
            "%s exceeds maximum length of %d characters" % (name, MAX_TEXT_LENGTH)
        )
    return value


def _as_float32(value, name):
    """Return ``(value, float32_rounded)`` for a finite, float32-safe real."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError("%s must be real numbers" % name)
    try:
        value = float(value)
    except OverflowError as exc:
        raise ValueError("%s must be finite" % name) from exc
    if not math.isfinite(value):
        raise ValueError("%s must be finite" % name)
    try:
        packed = struct.pack("<f", value)
    except OverflowError as exc:
        raise ValueError("%s must be within float32 range" % name) from exc
    return value, struct.unpack("<f", packed)[0]


def retrieval_texts(plan, full_query=None, *, max_queries=8):
    """Return ordered unique nonblank retrieval strings.

    Sources, in order: ``full_query``, required constraint definitions, then
    explicit ``query_variants``. Exclusion/optional definitions are ignored.
    Raises on non-string input, overlong strings, or a result count above
    ``max_queries``.
    """
    max_queries = _require_int(max_queries, "max_queries", (1, MAX_QUERY_LIMIT))
    if not isinstance(plan, Mapping):
        raise TypeError("plan must be a mapping")

    candidates = []
    if full_query is not None:
        candidates.append(_as_text(full_query, "full_query"))

    required = plan.get("required_constraints") or []
    if not isinstance(required, (list, tuple)):
        raise TypeError("required_constraints must be a list")
    for item in required:
        if isinstance(item, Mapping):
            if "definition" not in item:
                raise TypeError("required constraint must define 'definition'")
            item = item["definition"]
        candidates.append(_as_text(item, "required constraint definition"))

    variants = plan.get("query_variants") or []
    if not isinstance(variants, (list, tuple)):
        raise TypeError("query_variants must be a list")
    for variant in variants:
        candidates.append(_as_text(variant, "query variant"))

    texts = []
    seen = set()
    for text in candidates:
        if not text.strip():
            continue
        if text in seen:
            continue
        seen.add(text)
        if len(texts) >= max_queries:
            raise ValueError(
                "retrieval text count exceeds max_queries=%d" % max_queries
            )
        texts.append(text)
    return texts


def dense_vector(values, dimension):
    """Return a validated dense embedding as a list of finite floats."""
    dimension = _require_int(
        dimension, "dimension", (1, MAX_DENSE_DIMENSION)
    )
    if isinstance(values, (str, bytes, bytearray, Mapping)):
        raise TypeError("values must be an iterable of real numbers")
    try:
        iterator = iter(values)
    except TypeError as exc:
        raise TypeError("values must be an iterable of real numbers") from exc

    out = []
    rounded = []
    for value in islice(iterator, dimension + 1):
        value, float32_value = _as_float32(value, "vector values")
        out.append(value)
        rounded.append(float32_value)
    if len(out) != dimension:
        raise ValueError(
            "expected exactly %d values, got %d" % (dimension, len(out))
        )
    if not any(rounded):
        raise ValueError("vector must have a nonzero float32 norm")
    return out


def sparse_vector(indices, values):
    """Return a validated sparse embedding as ``{"indices": [...], ...}``."""
    if isinstance(indices, (str, bytes, bytearray, Mapping)):
        raise TypeError("indices must be an iterable of integers")
    if isinstance(values, (str, bytes, bytearray, Mapping)):
        raise TypeError("values must be an iterable of real numbers")
    try:
        index_iter = iter(indices)
        value_iter = iter(values)
    except TypeError as exc:
        raise TypeError("indices and values must be iterables") from exc

    out_indices = []
    seen = set()
    for index in islice(index_iter, MAX_SPARSE_ENTRIES + 1):
        if isinstance(index, bool) or not isinstance(index, numbers.Integral):
            raise TypeError("sparse indices must be integers")
        index = int(index)
        if index < 0 or index > MAX_SPARSE_INDEX:
            raise ValueError("sparse indices must be unsigned 32-bit integers")
        if index in seen:
            raise ValueError("sparse indices must be unique")
        seen.add(index)
        out_indices.append(index)
    if len(out_indices) > MAX_SPARSE_ENTRIES:
        raise ValueError(
            "sparse vector exceeds maximum of %d entries" % MAX_SPARSE_ENTRIES
        )

    out_values = []
    for value in islice(value_iter, len(out_indices) + 1):
        out_values.append(_as_float32(value, "sparse values")[0])
    if len(out_values) != len(out_indices):
        raise ValueError(
            "indices and values must have matching lengths (%d vs %d)"
            % (len(out_indices), len(out_values))
        )
    return {"indices": out_indices, "values": out_values}
