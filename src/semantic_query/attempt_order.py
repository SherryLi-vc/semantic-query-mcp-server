"""Select eligible task attempts by failure count and retrieval position."""

import heapq


_MAX_FAILURE_COUNT = 2**63 - 1
_INVALID_INPUT = "invalid input"


def select_attempts(counts, *, budget):
    """Return up to *budget* indexes with the lowest eligible failure counts."""
    if type(counts) is not list or type(budget) is not int or budget < 0:
        raise ValueError(_INVALID_INPUT)

    eligible = []
    for index, count in enumerate(counts):
        if count is None:
            continue
        if type(count) is not int or not 0 <= count <= _MAX_FAILURE_COUNT:
            raise ValueError(_INVALID_INPUT)
        eligible.append((count, index))

    return {index for _, index in heapq.nsmallest(budget, eligible)}
