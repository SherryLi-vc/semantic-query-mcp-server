"""Synchronous, fail-closed paging over exhaustive record judgments."""
import json

from .coverage import summarize
from .judgment import adjudicate
from .model_io import decode_judgments
from .schemas import validate_query


def _error(record):
    return {
        "record_id": record.id,
        "original_text": record.text,
        "overall_status": None,
        "execution_status": "ERROR",
    }


def _route_outputs(outputs, page):
    """Route identifiable responses; any ambiguous batch is rejected wholesale."""
    if not isinstance(outputs, list):
        raise ValueError("invalid inference output")
    expected = {record.id: record for record in page}
    routed = {}
    for raw in outputs:
        if not isinstance(raw, str):
            raise ValueError("invalid inference output")
        envelope = json.loads(raw)
        if not isinstance(envelope, dict):
            raise ValueError("unidentifiable inference output")
        record_id = envelope.get("record_id")
        if record_id not in expected or record_id in routed:
            raise ValueError("foreign or duplicate inference output")
        routed[record_id] = raw
    return routed


def run_page(
    records,
    query,
    infer,
    *,
    offset=0,
    limit=20,
    model="unspecified",
    prompt_version="v1",
):
    normalized = validate_query(query)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 to 100")
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a nonnegative integer")

    filters = normalized["metadata_filters"]
    filtered = [
        record for record in records
        if ("source" not in filters or record.source == filters["source"])
        and ("id" not in filters or record.id == filters["id"])
    ]
    total = len(filtered)
    if offset > total:
        raise ValueError("offset exceeds the filtered result size")
    page = filtered[offset:offset + limit]
    page_ids = [record.id for record in page]

    try:
        routed = _route_outputs(infer(page, normalized), page) if page else {}
    except Exception:
        routed = None

    results = []
    if routed is None:
        results = [_error(record) for record in page]
    else:
        constraint_ids = [
            item["id"]
            for group in ("required_constraints", "optional_constraints", "exclusion_constraints")
            for item in normalized[group]
        ]
        exclusions = [item["id"] for item in normalized["exclusion_constraints"]]
        for record in page:
            raw = routed.get(record.id)
            if raw is None:
                results.append(_error(record))
                continue
            try:
                judgments = decode_judgments(raw, record.id, record.text)
                result = adjudicate(
                    record.id,
                    normalized["logical_expression"],
                    exclusions,
                    constraint_ids,
                    judgments,
                    {record.id: record.text},
                )
            except Exception:
                results.append(_error(record))
                continue
            result["evidence"] = [
                evidence
                for judgment in result["constraint_judgments"]
                for evidence in judgment["evidence"]
            ]
            result["metadata"] = record.metadata
            result["judgment_model"] = model
            result["prompt_version"] = prompt_version
            results.append(result)

    outcomes = {
        result["record_id"]: (
            "ERROR" if result["execution_status"] == "ERROR"
            else result["overall_status"]
        )
        for result in results
    }
    summary = summarize(page_ids, page_ids, outcomes)
    next_offset = offset + len(page) if offset + len(page) < total else None
    summary["complete"] = bool(
        summary["complete"] and offset == 0 and next_offset is None
    )
    return {
        "results": results,
        "total": total,
        "offset": offset,
        "next_offset": next_offset,
        "summary": summary,
        "mode": "exhaustive",
    }
