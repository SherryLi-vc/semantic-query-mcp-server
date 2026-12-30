"""Validation and normalization for semantic queries."""

from .logic import evaluate

_QUERY_KEYS = frozenset(
    {
        "required_constraints",
        "optional_constraints",
        "exclusion_constraints",
        "logical_expression",
        "metadata_filters",
        "query_variants",
        "search_mode",
        "context_policy",
    }
)
_GROUPS = ("required_constraints", "optional_constraints", "exclusion_constraints")
_MAX_GROUP_SIZE = 1000
_MAX_VARIANTS = 1000
_MAX_EXPRESSION_NODES = 10000
_MAX_DEPTH = 64
_MAX_STRING_SIZE = 10000
_MISSING = object()


def _text(value, field):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > _MAX_STRING_SIZE
    ):
        raise ValueError(f"{field} must be a bounded, nonblank string")
    return value


def _copy_expression(expression, depth, active, references, remaining):
    if depth > _MAX_DEPTH:
        raise ValueError("logical expression exceeds the depth limit")
    remaining[0] -= 1
    if remaining[0] < 0:
        raise ValueError("logical expression exceeds the size limit")

    if isinstance(expression, str):
        if not expression or len(expression) > _MAX_STRING_SIZE:
            raise ValueError("expression identifiers must be bounded, nonempty strings")
        references.add(expression)
        return expression
    if not isinstance(expression, dict) or len(expression) != 1:
        raise ValueError("an expression node must contain exactly one operator")

    node_id = id(expression)
    if node_id in active:
        raise ValueError("logical expression must be acyclic")
    active.add(node_id)
    try:
        operator, operands = next(iter(expression.items()))
        if operator == "not":
            copied = _copy_expression(
                operands, depth + 1, active, references, remaining
            )
        else:
            if operator not in {"and", "or"}:
                raise ValueError("expression operators must be and, or, or not")
            if not isinstance(operands, list) or not operands:
                raise ValueError(f"{operator} operands must be a nonempty list")
            copied = [
                _copy_expression(operand, depth + 1, active, references, remaining)
                for operand in operands
            ]
        return {operator: copied}
    finally:
        active.remove(node_id)


def validate_query(query: dict) -> dict:
    """Return a fresh, fully populated query or raise ValueError."""
    if not isinstance(query, dict):
        raise ValueError("query must be a dict")
    if not set(query).issubset(_QUERY_KEYS) or "required_constraints" not in query:
        raise ValueError("query has missing or unknown keys")

    normalized = {}
    all_ids = set()
    for group in _GROUPS:
        constraints = query.get(group, [])
        if not isinstance(constraints, list) or len(constraints) > _MAX_GROUP_SIZE:
            raise ValueError(f"{group} must be a bounded list")
        if group == "required_constraints" and not constraints:
            raise ValueError("required_constraints must be nonempty")

        copied_constraints = []
        for constraint in constraints:
            if not isinstance(constraint, dict) or set(constraint) != {
                "id",
                "definition",
            }:
                raise ValueError("constraint items must contain exactly id and definition")
            constraint_id = _text(constraint["id"], "constraint id")
            definition = _text(constraint["definition"], "constraint definition")
            if constraint_id in all_ids:
                raise ValueError("constraint ids must be unique across all groups")
            all_ids.add(constraint_id)
            copied_constraints.append(
                {"id": constraint_id, "definition": definition}
            )
        normalized[group] = copied_constraints

    required_ids = {item["id"] for item in normalized["required_constraints"]}
    expression = query.get("logical_expression", _MISSING)
    if expression is _MISSING:
        copied_expression = {
            "and": [item["id"] for item in normalized["required_constraints"]]
        }
    else:
        references = set()
        copied_expression = _copy_expression(
            expression, 0, set(), references, [_MAX_EXPRESSION_NODES]
        )
        evaluate(copied_expression, {key: "MATCH" for key in required_ids})
        if references != required_ids:
            raise ValueError("logical expression must reference exactly required ids")
    normalized["logical_expression"] = copied_expression

    filters = query.get("metadata_filters", {})
    if not isinstance(filters, dict) or not set(filters).issubset({"source", "id"}):
        raise ValueError("metadata_filters only allows source and id")
    for value in filters.values():
        if (
            not isinstance(value, str)
            or not value
            or len(value) > _MAX_STRING_SIZE
        ):
            raise ValueError("metadata filter values must be bounded, nonempty strings")
    normalized["metadata_filters"] = dict(filters)

    variants = query.get("query_variants", [])
    if not isinstance(variants, list) or len(variants) > _MAX_VARIANTS:
        raise ValueError("query_variants must be a bounded list")
    normalized["query_variants"] = [
        _text(variant, "query variant") for variant in variants
    ]

    search_mode = query.get("search_mode", "auto")
    if search_mode == "hybrid":
        raise ValueError("hybrid search mode is unsupported")
    if not isinstance(search_mode, str) or search_mode not in {"auto", "exhaustive"}:
        raise ValueError("search_mode must be auto or exhaustive")
    normalized["search_mode"] = search_mode

    context_policy = query.get("context_policy", "none")
    if context_policy != "none" or not isinstance(context_policy, str):
        raise ValueError("context_policy must be none")
    normalized["context_policy"] = context_policy
    return normalized
