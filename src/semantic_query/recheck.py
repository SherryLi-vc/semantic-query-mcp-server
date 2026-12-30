"""Independent integrity recheck for adjudication results."""
from __future__ import annotations

from .audit import audit_results
from .judgment import adjudicate


_CONSTRAINT_GROUPS = (
    "required_constraints",
    "optional_constraints",
    "exclusion_constraints",
)


def _flattened_evidence(result):
    return [
        item
        for judgment in result["constraint_judgments"]
        for item in judgment["evidence"]
    ]


def recheck(records, plan, results):
    """Audit results and deterministically re-adjudicate every successful one.

    Each result must carry the metadata of its authorized :class:`Record` and a
    flattened ``evidence`` list. ERROR results must have no evidence. Any
    snapshot, status, or evidence inconsistency raises :class:`ValueError`.
    """
    audited = audit_results(records, results)
    snapshots = {record.id: record for record in records}
    constraint_ids = sorted(
        {
            constraint["id"]
            for group in _CONSTRAINT_GROUPS
            for constraint in plan[group]
        }
    )
    exclusions = [
        constraint["id"] for constraint in plan["exclusion_constraints"]
    ]

    for result in results:
        record_id = result["record_id"]
        record = snapshots[record_id]
        if "metadata" not in result or result["metadata"] != record.metadata:
            raise ValueError(f"metadata changed for record {record_id!r}")
        if result["original_text"] != record.text:
            raise ValueError(f"original_text changed for record {record_id!r}")
        if "evidence" not in result or not isinstance(result["evidence"], list):
            raise ValueError(f"evidence must be a list for record {record_id!r}")

        if result["execution_status"] == "ERROR":
            if result["evidence"]:
                raise ValueError(f"ERROR record {record_id!r} carries evidence")
            continue

        fresh = adjudicate(
            record_id,
            plan["logical_expression"],
            exclusions,
            constraint_ids,
            result["constraint_judgments"],
            {record.id: record.text},
        )
        if result["overall_status"] != fresh["overall_status"]:
            raise ValueError(f"overall_status changed for record {record_id!r}")
        if result["evidence"] != _flattened_evidence(fresh):
            raise ValueError(f"evidence changed for record {record_id!r}")

    return audited
