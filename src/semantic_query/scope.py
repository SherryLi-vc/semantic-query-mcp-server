"""Explicit client-selected metadata scopes. Never inferred by the planner."""

from .quantities import _OPS, _parse_decimal, compare_quantity, compare_time


def _number_condition(spec):
    # Reuse the bounded decimal grammar and operator table of the unit converter.
    if (
        type(spec) is not dict
        or set(spec) != {"field", "op", "value"}
        or type(spec["field"]) is not str
        or not spec["field"].strip()
        or len(spec["field"]) > 128
        or type(spec["op"]) is not str
        or spec["op"] not in _OPS
        or type(spec["value"]) is not str
    ):
        raise ValueError("invalid number filter")
    compare = _OPS[spec["op"]]
    threshold = _parse_decimal(spec["value"])
    field = spec["field"]

    def matches(row):
        value = row.metadata[field]
        if type(value) is int:
            value = str(value)
        return compare(_parse_decimal(value), threshold)

    return matches


def select(records, *, quantity=None, time_range=None, number=None):
    numeric = _number_condition(number) if number is not None else None
    if quantity is None and time_range is None and numeric is None:
        raise ValueError("empty filter")
    if quantity is not None:
        if (
            not isinstance(quantity, dict)
            or set(quantity) != {"field", "op", "value", "unit"}
            or not all(isinstance(x, str) and x.strip() for x in quantity.values())
        ):
            raise ValueError("invalid quantity filter")
        compare_quantity(
            quantity["value"],
            quantity["unit"],
            quantity["op"],
            quantity["value"],
            quantity["unit"],
        )
    if time_range is not None:
        if not isinstance(time_range, dict) or set(time_range) != {"start", "end"}:
            raise ValueError("invalid time filter")
        compare_time(time_range["start"], **time_range)
    selected = []
    for r in records:
        try:
            keep = True
            if quantity is not None:
                field = r.metadata[quantity["field"]]
                if not isinstance(field, dict) or set(field) != {"value", "unit"}:
                    raise ValueError()
                keep = compare_quantity(
                    field["value"],
                    field["unit"],
                    quantity["op"],
                    quantity["value"],
                    quantity["unit"],
                )
            if numeric is not None:
                keep = numeric(r) and keep
            if time_range is not None:
                keep = compare_time(r.timestamp, **time_range) and keep
        except (ValueError, TypeError, KeyError):
            raise ValueError(
                "missing, malformed or incompatible field; no subset created"
            ) from None
        if keep:
            selected.append(r)
    return selected
