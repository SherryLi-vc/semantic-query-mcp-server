"""Batched passage embedding: flatten, chunk, call embedder, regroup.

Public API: ``encode(groups, embed_batch)`` returns one list of opaque
vectors per record, in the same order as ``groups``.
"""

MAX_GROUPS = 64
MAX_PASSAGES_PER_GROUP = 256
MAX_TOTAL_PASSAGES = 4096
BATCH_SIZE = 64

__all__ = ["encode", "MAX_GROUPS", "MAX_PASSAGES_PER_GROUP", "MAX_TOTAL_PASSAGES", "BATCH_SIZE"]


def _reject(message):
    # Messages describe shape only; never echo passage text.
    raise ValueError(message)


def encode(groups, embed_batch):
    """Embed ``groups`` via ``embed_batch`` and regroup the vectors.

    ``groups``: list of 1..64 lists, each of 1..256 ``str`` passages
    (empty string allowed), at most 4096 passages in total.
    ``embed_batch``: callable taking a ``list[str]`` of at most 64 passages
    and returning an iterable (possibly a generator) of exactly one
    non-None opaque vector per passage. At most ``len(batch) + 1`` items
    are pulled from each result.

    Returns ``list[list[vector]]`` mirroring ``groups``. Raises
    ``ValueError`` for malformed input or count mismatches; exceptions
    raised by ``embed_batch`` propagate unchanged. Inputs are not mutated.
    """
    if not callable(embed_batch):
        _reject("embed_batch must be callable")
    # Exact plain types only: subclasses of list/str are rejected.
    if type(groups) is not list:
        _reject("groups must be a list")
    if not 1 <= len(groups) <= MAX_GROUPS:
        _reject("groups must contain 1..%d records" % MAX_GROUPS)

    sizes = []
    flat = []
    for group in groups:
        if type(group) is not list:
            _reject("each group must be a list")
        size = len(group)
        if not 1 <= size <= MAX_PASSAGES_PER_GROUP:
            _reject("each group must contain 1..%d passages" % MAX_PASSAGES_PER_GROUP)
        for passage in group:
            if type(passage) is not str:
                _reject("each passage must be str")
        if len(flat) + size > MAX_TOTAL_PASSAGES:
            _reject("too many passages in total")
        sizes.append(size)
        flat.extend(group)

    vectors = []
    for start in range(0, len(flat), BATCH_SIZE):
        batch = flat[start:start + BATCH_SIZE]
        expected = len(batch)  # snapshot before the callback may mutate batch
        result = embed_batch(batch)
        if result is None:
            _reject("embed_batch returned None")
        try:
            iterator = iter(result)
        except TypeError:
            _reject("embed_batch result is not iterable")
        count = 0
        for vector in iterator:
            count += 1
            if count > expected:
                _reject("embed_batch returned more vectors than passages")
            if vector is None:
                _reject("embed_batch returned a None vector")
            vectors.append(vector)
        if count != expected:
            _reject("embed_batch returned fewer vectors than passages")

    records = []
    index = 0
    for size in sizes:
        records.append(vectors[index:index + size])
        index += size
    return records
