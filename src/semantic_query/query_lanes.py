"""Assemble named query lanes for Qdrant server-side RRF fusion."""

_MAX_COUNT = 16
_METHODS = ("dense", "sparse", "hybrid")


def assemble(vectors, count, method):
    """Return a list of ``(name, vector)`` tuples for Qdrant RRF fusion.

    ``vectors`` is an iterable of exactly ``count`` ``(dense, sparse)`` pairs.
    Dense-only lanes emit ``('dense', dense)``; sparse-only lanes emit
    ``('bm25', sparse)`` when ``sparse.indices`` is non-empty; hybrid emits
    both, in that order. Every pair must have the contracted shape
    (``sparse.indices`` a plain list) regardless of method. Order and
    identity are preserved; nothing is deduplicated and inputs are never
    mutated. Malformed input or a length mismatch raises ``ValueError``
    without echoing the data, consuming at most ``count + 1`` pairs.
    """
    if type(count) is not int or not 1 <= count <= _MAX_COUNT:
        raise ValueError("count must be a plain int in 1..16")
    if type(method) is not str or method not in _METHODS:
        raise ValueError("method must be one of 'dense', 'sparse', 'hybrid'")
    try:
        iterator = iter(vectors)
    except TypeError:
        raise ValueError("vectors must be an iterable of (dense, sparse) pairs") from None

    emit_dense = method != "sparse"
    emit_sparse = method != "dense"
    lanes = []
    for _ in range(count):
        try:
            pair = next(iterator)
        except StopIteration:
            raise ValueError("fewer pairs than count") from None
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError("each pair must be a plain (dense, sparse) tuple")
        dense, sparse = pair
        if dense is None or sparse is None:
            raise ValueError("dense and sparse vectors must both be non-None")
        try:
            indices = sparse.indices
        except AttributeError:
            raise ValueError("sparse.indices must be a plain list") from None
        if type(indices) is not list:
            raise ValueError("sparse.indices must be a plain list")
        if emit_dense:
            lanes.append(("dense", dense))
        if emit_sparse and indices:
            lanes.append(("bm25", sparse))

    try:
        next(iterator)
    except StopIteration:
        return lanes
    raise ValueError("more pairs than count")
