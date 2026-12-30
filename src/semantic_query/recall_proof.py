"""Single vector-field recall proof.

``prove_recall`` checks that every required identifier was scored within
the cutoff of a ranked candidate list, without ever exposing the
identifiers themselves in the result.  Any malformed input or any miss
fails closed with a generic ``ValueError`` that echoes nothing.
"""

_MESSAGE = "recall proof rejected"

_MAX_LIMIT = 1000


def _validated_id_set(ids):
    """Return the set of distinct IDs after strict validation.

    Rejects anything that is not a plain list of plain, trimmed,
    nonempty, surrogate-free, distinct ``str`` values.
    """
    if type(ids) is not list:
        raise ValueError(_MESSAGE)
    seen = set()
    for item in ids:
        if type(item) is not str:
            raise ValueError(_MESSAGE)
        if not item or item != item.strip():
            raise ValueError(_MESSAGE)
        try:
            item.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError(_MESSAGE) from None
        if item in seen:
            raise ValueError(_MESSAGE)
        seen.add(item)
    return seen


def prove_recall(scope, ranked, expected, *, limit):
    """Prove that all required IDs were recalled within ``limit``.

    ``scope`` is the exact list of all distinct authorized IDs in the
    queried time scope, ``ranked`` the exact list of all distinct
    vector-scored IDs in descending score order (it may omit IDs whose
    vector field is blank), and ``expected`` the exact list of distinct
    required IDs.  Every ID must be a trimmed, nonempty, surrogate-free
    ``str``.  ``limit`` must be an ``int`` in ``1..1000``.

    The call fails closed with a generic ``ValueError`` unless:

    * ``1 <= len(expected) <= limit < len(ranked)``,
    * ``ranked`` is a subset of ``scope``, and
    * ``expected`` is a subset of ``ranked[:limit]``.

    Returns a plain ``dict`` with exactly the keys ``scope``,
    ``scored``, ``required``, ``limit`` and ``worst_rank``: the first
    three are ID counts, ``limit`` is returned unchanged, and
    ``worst_rank`` is the maximum 1-based rank of the required IDs.
    No IDs are returned.  Runs in linear time and never mutates its
    arguments.
    """
    scope_ids = _validated_id_set(scope)
    _validated_id_set(ranked)
    _validated_id_set(expected)

    if type(limit) is not int or not 1 <= limit <= _MAX_LIMIT:
        raise ValueError(_MESSAGE)
    if not 1 <= len(expected) <= limit < len(ranked):
        raise ValueError(_MESSAGE)

    # Linear pass: every scored ID must be authorized, and we record its
    # 1-based rank.  Ranks are positive, so 0 can serve as "absent".
    rank_of = {}
    for rank, item in enumerate(ranked, 1):
        if item not in scope_ids:
            raise ValueError(_MESSAGE)
        rank_of[item] = rank

    worst_rank = 0
    for item in expected:
        rank = rank_of.get(item, 0)
        if rank == 0 or rank > limit:
            raise ValueError(_MESSAGE)
        if rank > worst_rank:
            worst_rank = rank

    return {
        "scope": len(scope),
        "scored": len(ranked),
        "required": len(expected),
        "limit": limit,
        "worst_rank": worst_rank,
    }
