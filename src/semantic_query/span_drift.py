"""Compare two audited exhaustive evidence-span runs.

Pure function; inputs are validated strictly and never mutated.
"""

from __future__ import annotations

_LABELS = ("pairs", "both_empty", "identical", "added", "removed",
           "replaced")


def _fail() -> None:
    raise ValueError("invalid span drift run data")


def _check_id(key: object) -> None:
    if type(key) is not str or not key.strip():
        _fail()


def _validate_run(run: object) -> frozenset[str]:
    """Validate one run and return its shared constraint-ID set."""
    if type(run) is not dict or not run:
        _fail()
    shared: frozenset[str] | None = None
    for record in run.values():
        if type(record) is not dict or not record:
            _fail()
        constraints = frozenset(record)
        if any(type(c) is not str or not c.strip() for c in constraints):
            _fail()
        if shared is None:
            shared = constraints
        elif constraints != shared:
            _fail()
        for spans in record.values():
            if type(spans) is not list:
                _fail()
            unique: set[tuple] = set()
            for sp in spans:
                if type(sp) is not tuple or len(sp) != 3:
                    _fail()
                source_id, start, end = sp
                if type(source_id) is not str or not source_id.strip():
                    _fail()
                if type(start) is not int or type(end) is not int:
                    _fail()
                if not (0 <= start < end):
                    _fail()
                if sp in unique:
                    _fail()
                unique.add(sp)
    return shared  # type: ignore[return-value]


def compare(left: dict, right: dict) -> dict[str, int]:
    """Return counts of span-set differences between two runs.

    Categories per record-constraint pair: ``both_empty``, ``identical``
    (equal nonempty sets), ``added`` (empty -> nonempty), ``removed``
    (nonempty -> empty), ``replaced`` (different nonempty sets).
    ``pairs`` is the total number of record-constraint pairs.
    """
    if type(left) is not dict:
        _fail()
    for record_id in left:
        _check_id(record_id)
    left_constraints = _validate_run(left)
    if type(right) is not dict:
        _fail()
    for record_id in right:
        _check_id(record_id)
    right_constraints = _validate_run(right)
    if left.keys() != right.keys() or left_constraints != right_constraints:
        _fail()

    counts = dict.fromkeys(_LABELS, 0)
    for record_id, left_record in left.items():
        right_record = right[record_id]
        for constraint_id, left_spans in left_record.items():
            left_set = frozenset(left_spans)
            right_set = frozenset(right_record[constraint_id])
            counts["pairs"] += 1
            if not left_set and not right_set:
                counts["both_empty"] += 1
            elif not left_set:
                counts["added"] += 1
            elif not right_set:
                counts["removed"] += 1
            elif left_set == right_set:
                counts["identical"] += 1
            else:
                counts["replaced"] += 1
    return counts
