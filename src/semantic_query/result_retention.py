"""Pure retention planning for an in-memory semantic query result cache.

The cache is modelled as a list of job entries ordered oldest first.  The
public helper :func:`retention_victims` returns the keys that should be
evicted, oldest first, so that a job count limit and aggregate row/trace
budgets are respected.  BUSY and PINNED entries are protected and never
evicted; individual results are never trimmed.
"""

__all__ = ["retention_victims"]

_ENTRY_FIELDS = ("key", "state", "rows", "traces")
_ENTRY_FIELD_COUNT = len(_ENTRY_FIELDS)
_VALID_STATES = frozenset(("BUSY", "PINNED", "DONE"))


def _contains_surrogate(text):
    for char in text:
        if 0xD800 <= ord(char) <= 0xDFFF:
            return True
    return False


def _validate_limits(reserve, max_jobs, max_rows, max_traces):
    if type(reserve) is not bool:
        raise ValueError("invalid reserve flag")
    if type(max_jobs) is not int or max_jobs < 1:
        raise ValueError("invalid job limit")
    if type(max_rows) is not int or max_rows < 1:
        raise ValueError("invalid row limit")
    if type(max_traces) is not int or max_traces < 1:
        raise ValueError("invalid trace limit")


def _validate_entries(entries):
    if type(entries) is not list:
        raise ValueError("invalid entries")
    seen_keys = set()
    for item in entries:
        if type(item) is not dict:
            raise ValueError("invalid entry")
        if len(item) != _ENTRY_FIELD_COUNT:
            raise ValueError("invalid entry")
        # str subclass keys compare equal in membership, so check exact types first.
        for field in item:
            if type(field) is not str:
                raise ValueError("invalid entry")
        for name in _ENTRY_FIELDS:
            if name not in item:
                raise ValueError("invalid entry")

        key = item["key"]
        if type(key) is not str:
            raise ValueError("invalid key")
        if not key or key.strip() != key or _contains_surrogate(key):
            raise ValueError("invalid key")
        if key in seen_keys:
            raise ValueError("duplicate key")
        seen_keys.add(key)

        state = item["state"]
        if type(state) is not str or state not in _VALID_STATES:
            raise ValueError("invalid state")
        if _contains_surrogate(state):
            raise ValueError("invalid state")

        rows = item["rows"]
        traces = item["traces"]
        if type(rows) is not int or rows < 0:
            raise ValueError("invalid row count")
        if type(traces) is not int or traces < 0:
            raise ValueError("invalid trace count")
        if state == "BUSY" and (rows != 0 or traces != 0):
            raise ValueError("busy entry must be empty")


def retention_victims(entries, *, reserve, max_jobs, max_rows, max_traces):
    """Return job keys to evict, oldest first.

    ``entries`` is a plain list of job dicts ordered oldest first.  When
    ``reserve`` is true one additional BUSY slot is admitted, otherwise the
    existing job count must already fit ``max_jobs``.  Aggregate row and
    trace budgets are enforced by evicting oldest DONE entries first, while
    always retaining the newest non-BUSY result.  The input is never
    mutated.
    """
    _validate_limits(reserve, max_jobs, max_rows, max_traces)
    _validate_entries(entries)

    total = len(entries)
    evicted = [False] * total
    victims = []

    # Count step: it takes precedence over the resource step.
    if reserve:
        excess = total + 1 - max_jobs
        if excess > 0:
            done_indexes = [
                index for index in range(total) if entries[index]["state"] == "DONE"
            ]
            if len(done_indexes) < excess:
                raise ValueError("cannot reserve a job slot")
            for index in done_indexes[:excess]:
                evicted[index] = True
                victims.append(entries[index]["key"])
    elif total > max_jobs:
        raise ValueError("too many jobs")

    # The newest non-BUSY result survives the resource step, even oversized.
    retained = None
    for index in range(total - 1, -1, -1):
        if not evicted[index] and entries[index]["state"] != "BUSY":
            retained = index
            break

    rows = 0
    traces = 0
    for index in range(total):
        if not evicted[index]:
            rows += entries[index]["rows"]
            traces += entries[index]["traces"]

    for index in range(total):
        if rows <= max_rows and traces <= max_traces:
            break
        if evicted[index] or index == retained or entries[index]["state"] != "DONE":
            continue
        evicted[index] = True
        victims.append(entries[index]["key"])
        rows -= entries[index]["rows"]
        traces -= entries[index]["traces"]

    return victims
