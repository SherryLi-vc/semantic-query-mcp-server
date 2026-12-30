"""Generic three-valued evaluation for semantic constraint expressions."""

from collections.abc import Mapping


_JUDGMENTS = frozenset({"MATCH", "CONFLICT", "UNKNOWN"})


def evaluate(expr: object, judgments: Mapping[str, str]) -> str:
    """Evaluate a constraint expression using Kleene three-valued logic.

    Every expression node and judgment is validated before a result is
    returned, including nodes following a logically decisive operand.

    Args:
        expr: A nonempty constraint id, or an ``and``, ``or``, or ``not`` node.
        judgments: A mapping from constraint ids to MATCH, CONFLICT, or UNKNOWN.

    Raises:
        ValueError: If the expression or judgments are malformed, or if an
            expression references a constraint id absent from ``judgments``.
    """
    _validate_judgments(judgments)
    return _evaluate(expr, judgments, set())


def aggregate(
    required: object, exclusions: list[str], judgments: Mapping[str, str]
) -> str:
    """Evaluate ``required`` conjoined with the negation of every exclusion.

    Exclusions must be a list of distinct, nonempty constraint ids. An empty
    exclusion list leaves the required expression unchanged semantically.
    """
    if not isinstance(exclusions, list):
        raise ValueError("exclusions must be a list of distinct constraint ids")

    seen = set()
    for exclusion in exclusions:
        if not isinstance(exclusion, str) or not exclusion:
            raise ValueError("each exclusion must be a nonempty constraint id")
        if exclusion in seen:
            raise ValueError("exclusions must be distinct")
        seen.add(exclusion)

    expression = {
        "and": [required, *({"not": exclusion} for exclusion in exclusions)]
    }
    return evaluate(expression, judgments)


def _validate_judgments(judgments: object) -> None:
    if not isinstance(judgments, Mapping):
        raise ValueError("judgments must be a mapping")

    for constraint_id, judgment in judgments.items():
        if not isinstance(constraint_id, str) or not constraint_id:
            raise ValueError("judgment keys must be nonempty constraint ids")
        if not isinstance(judgment, str) or judgment not in _JUDGMENTS:
            raise ValueError("judgments must be MATCH, CONFLICT, or UNKNOWN")


def _evaluate(
    expr: object, judgments: Mapping[str, str], active_nodes: set[int]
) -> str:
    if isinstance(expr, str):
        if not expr:
            raise ValueError("constraint ids must be nonempty strings")
        try:
            return judgments[expr]
        except KeyError:
            raise ValueError(f"missing judgment for constraint {expr!r}") from None

    if not isinstance(expr, dict) or len(expr) != 1:
        raise ValueError("an expression node must contain exactly one operator")

    # Cyclic containers are not valid expression trees. Tracking only the
    # current recursion path still permits a shared subtree in separate branches.
    node_id = id(expr)
    if node_id in active_nodes:
        raise ValueError("expression must be acyclic")
    active_nodes.add(node_id)
    try:
        operator, operands = next(iter(expr.items()))

        if operator == "not":
            value = _evaluate(operands, judgments, active_nodes)
            if value == "UNKNOWN":
                return "UNKNOWN"
            return "CONFLICT" if value == "MATCH" else "MATCH"

        if operator not in {"and", "or"}:
            raise ValueError("expression operators must be and, or, or not")
        if not isinstance(operands, list) or not operands:
            raise ValueError(f"{operator} operands must be a nonempty list")

        # Deliberately evaluate every operand before combining the results so
        # malformed nodes and missing references cannot be hidden by short-circuiting.
        values = [_evaluate(operand, judgments, active_nodes) for operand in operands]

        if operator == "and":
            if "CONFLICT" in values:
                return "CONFLICT"
            if "UNKNOWN" in values:
                return "UNKNOWN"
            return "MATCH"

        if "MATCH" in values:
            return "MATCH"
        if "UNKNOWN" in values:
            return "UNKNOWN"
        return "CONFLICT"
    finally:
        active_nodes.remove(node_id)
