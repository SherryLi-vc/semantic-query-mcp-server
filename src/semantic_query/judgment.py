"""Adjudicate a record against a constraint expression.

``adjudicate`` combines :func:`src.semantic_query.logic.aggregate` (full
three-valued logic evaluation) with
:func:`src.semantic_query.evidence.validate_evidence` (strict quote
verification) to produce a single judgment record.

Every part of the input is validated and every evidence item is verified
*before* a result is produced.  Nothing is ever masked as ``UNKNOWN``: any
malformed input, forged evidence, missing/duplicate judgment, or invalid
expression raises :class:`ValueError`.
"""

from src.semantic_query.evidence import validate_evidence
from src.semantic_query.logic import aggregate


_REQUIRED_JUDGMENT_KEYS = frozenset({"constraint_id", "status", "evidence", "reason"})


def adjudicate(
    record_id,
    expr,
    exclusions,
    constraint_ids,
    judgments,
    sources,
):
    """Judge ``record_id`` against ``expr`` and return a result record.

    Args:
        record_id: Nonempty id of the record being judged; must be a key in
            ``sources``.
        expr: Constraint expression (id or ``and``/``or``/``not`` node) for
            :func:`~src.semantic_query.logic.aggregate`.
        exclusions: List of distinct constraint ids negated alongside ``expr``.
            Every id must be one of the expected ``constraint_ids``.
        constraint_ids: Unique list of expected constraint ids (required and
            optional).
        judgments: List of dicts, each with exactly the keys ``constraint_id``,
            ``status``, ``evidence`` and ``reason``.  There must be exactly one
            judgment per expected id.
        sources: Authorized mapping of source id to original text, including
            ``record_id``.

    Returns:
        A dict with ``record_id``, ``original_text``, ``overall_status``,
        ``constraint_judgments`` and ``execution_status="SUCCESS"``.

    Raises:
        ValueError: If any part of the input is malformed, if evidence cannot
            be verified, or if the logic expression is invalid.
    """
    _validate_record_and_sources(record_id, sources)
    expected = _validate_constraint_ids(constraint_ids)
    normalized = _validate_judgments(judgments, expected, sources)
    _validate_exclusions(exclusions, expected)

    judgment_map = {item["constraint_id"]: item["status"] for item in normalized}
    overall_status = aggregate(expr, exclusions, judgment_map)

    return {
        "record_id": record_id,
        "original_text": sources[record_id],
        "overall_status": overall_status,
        "constraint_judgments": [dict(item) for item in normalized],
        "execution_status": "SUCCESS",
    }


def _validate_record_and_sources(record_id, sources):
    if not isinstance(record_id, str) or not record_id:
        raise ValueError("record_id must be a nonempty string")

    _validate_sources(sources)

    if record_id not in sources:
        raise ValueError(f"record_id {record_id!r} is not present in sources")


def _validate_sources(sources):
    if not isinstance(sources, dict):
        raise ValueError("sources must be a dict of source_id -> original text")
    for source_id, text in sources.items():
        if not isinstance(source_id, str) or not source_id:
            raise ValueError("sources keys must be nonempty strings")
        if not isinstance(text, str):
            raise ValueError("sources values must be strings")


def _validate_constraint_ids(constraint_ids):
    if not isinstance(constraint_ids, list):
        raise ValueError("constraint_ids must be a list of constraint ids")

    expected = set()
    for constraint_id in constraint_ids:
        if not isinstance(constraint_id, str) or not constraint_id:
            raise ValueError("each constraint id must be a nonempty string")
        if constraint_id in expected:
            raise ValueError("constraint_ids must be unique")
        expected.add(constraint_id)
    return expected


def _validate_judgments(judgments, expected, sources):
    if not isinstance(judgments, list):
        raise ValueError("judgments must be a list of dicts")

    seen = set()
    normalized = []
    for judgment in judgments:
        if not isinstance(judgment, dict):
            raise ValueError("each judgment must be a dict")

        keys = set(judgment)
        missing = _REQUIRED_JUDGMENT_KEYS - keys
        if missing:
            raise ValueError(f"judgment missing keys: {sorted(missing)}")
        extra = keys - _REQUIRED_JUDGMENT_KEYS
        if extra:
            raise ValueError(f"judgment has unexpected keys: {sorted(extra)}")

        constraint_id = judgment["constraint_id"]
        if not isinstance(constraint_id, str) or not constraint_id:
            raise ValueError("constraint_id must be a nonempty string")

        reason = judgment["reason"]
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason must be a nonblank string")

        # Validates status, evidence and sources. Done for every judgment so a
        # decisive logical operand can never hide bad evidence.
        validate_evidence(judgment["status"], judgment["evidence"], sources)

        if constraint_id in seen:
            raise ValueError(f"duplicate judgment for constraint {constraint_id!r}")
        seen.add(constraint_id)
        normalized.append(judgment)

    missing_ids = expected - seen
    if missing_ids:
        raise ValueError(f"missing judgments for constraints: {sorted(missing_ids)}")
    extra_ids = seen - expected
    if extra_ids:
        raise ValueError(f"unexpected judgments for constraints: {sorted(extra_ids)}")

    return normalized


def _validate_exclusions(exclusions, expected):
    if not isinstance(exclusions, list):
        raise ValueError("exclusions must be a list of distinct constraint ids")

    seen = set()
    for exclusion in exclusions:
        if not isinstance(exclusion, str) or not exclusion:
            raise ValueError("each exclusion must be a nonempty constraint id")
        if exclusion in seen:
            raise ValueError("exclusions must be distinct")
        if exclusion not in expected:
            raise ValueError(f"unknown exclusion constraint {exclusion!r}")
        seen.add(exclusion)
