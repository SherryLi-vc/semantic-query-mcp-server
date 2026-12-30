"""Independent recheck of exported results against authorized Record snapshots.

``audit_results`` re-validates every result with
``evidence.validate_evidence`` using only the snapshot text of the record the
result claims to be about.  Passing this audit means each quote is an exact
span of that record's text and the result is structurally well formed; it is
*not* a claim that a quote is relevant or that any judgment is semantically
correct.  No inference is performed here.

Judgment shape (v1)::

    {"constraint_id": <nonblank str>, "status": MATCH|CONFLICT|UNKNOWN,
     "evidence": [...], "reason": <nonblank str>}

``constraint_id`` is unique within a result; a ``reason`` is required for
every judgment regardless of status. Only local evidence
(``source_id == record_id``) is allowed; ``Record.context`` is never consulted.
"""
from __future__ import annotations

import hashlib

from .evidence import VALID_STATUSES, validate_evidence
from .sources.records import Record

RESULT_KEYS = frozenset({"record_id", "execution_status", "overall_status", "original_text", "constraint_judgments"})
JUDGMENT_KEYS = frozenset({"constraint_id", "status", "evidence", "reason"})


def _nonblank_str(value):
    return isinstance(value, str) and value.strip()


def _check_judgment(item, record_id, sources):
    if not isinstance(item, dict):
        raise ValueError("constraint judgment must be a dict")
    keys = set(item)
    missing = JUDGMENT_KEYS - keys
    if missing:
        raise ValueError(f"constraint judgment missing keys: {sorted(missing)}")
    extra = keys - JUDGMENT_KEYS
    if extra:  # e.g. the legacy "constraint" key is never accepted
        raise ValueError(f"constraint judgment has unexpected keys: {sorted(extra)}")
    if not _nonblank_str(item["constraint_id"]):
        raise ValueError("constraint_id must be a nonblank string")
    if not _nonblank_str(item["reason"]):
        raise ValueError("reason must be a nonblank string")
    if not isinstance(item["evidence"], list):
        raise ValueError("evidence must be a list of dicts")
    # validate_evidence enforces status, item shape, local source_id and exact
    # code point span; its messages never include quote or source text.
    validate_evidence(item["status"], item["evidence"], sources)


def _audit_result(res, records, seen):
    if not isinstance(res, dict):
        raise ValueError("result must be a dict")
    missing = RESULT_KEYS - set(res)
    if missing:
        raise ValueError(f"result missing keys: {sorted(missing)}")

    record_id = res["record_id"]
    if not isinstance(record_id, str) or not record_id:
        raise ValueError("record_id must be a nonempty string")
    if record_id in seen:
        raise ValueError(f"duplicate result id: {record_id!r}")
    seen.add(record_id)
    record = records.get(record_id)
    if record is None:
        raise ValueError(f"unauthorized record_id: {record_id!r}")

    original = res["original_text"]
    if not isinstance(original, str):
        raise ValueError("original_text must be a string")
    if original != record.text:
        raise ValueError(f"original_text changed for record {record_id!r}")

    execution_status = res["execution_status"]
    judgments = res["constraint_judgments"]
    if not isinstance(judgments, list):
        raise ValueError("constraint_judgments must be a list")

    if execution_status == "ERROR":
        if res["overall_status"] is not None:
            raise ValueError(f"failed result {record_id!r} must have null overall_status")
        if judgments:
            raise ValueError(f"failed result {record_id!r} must not carry constraint judgments")
        return "errors"

    if execution_status != "SUCCESS":
        raise ValueError(f"execution_status must be SUCCESS or ERROR, got {execution_status!r}")
    # Type check first: an unhashable value (e.g. a list) would raise TypeError
    # on set membership instead of the contractually required ValueError.
    overall = res["overall_status"]
    if not isinstance(overall, str) or overall not in VALID_STATUSES:
        raise ValueError("overall_status must be MATCH, CONFLICT or UNKNOWN")
    if not judgments:
        raise ValueError(f"successful result {record_id!r} must carry at least one constraint judgment")

    sources = {record_id: record.text}  # local quotes only
    constraints = set()
    for item in judgments:
        _check_judgment(item, record_id, sources)
        if item["constraint_id"] in constraints:
            raise ValueError(f"duplicate constraint_id {item['constraint_id']!r} for record {record_id!r}")
        constraints.add(item["constraint_id"])
    return "verified"


def audit_results(records, results) -> dict:
    """Recheck ``results`` against ``records`` (authorized Record snapshots).

    Returns ``{"verified": [...], "errors": [...], "sha256": {id: hex}}`` with
    id lists sorted and sha256 taken over the UTF-8 encoding of each audited
    result's original text.  Raises ``ValueError`` on any invalid result;
    messages never include record text.
    """
    if isinstance(records, (str, bytes)) or isinstance(results, (str, bytes)):
        raise ValueError("records and results must be iterables of objects")
    snapshots = {}
    for record in records:
        if not isinstance(record, Record):
            raise ValueError("records must contain Record instances")
        if record.id in snapshots:
            raise ValueError(f"duplicate record id: {record.id!r}")
        snapshots[record.id] = record

    verified, errors, digests = [], [], {}
    seen = set()
    for res in results:
        bucket = _audit_result(res, snapshots, seen)
        text = res["original_text"]
        (verified if bucket == "verified" else errors).append(res["record_id"])
        digests[res["record_id"]] = hashlib.sha256(text.encode("utf-8")).hexdigest()

    return {"verified": sorted(verified), "errors": sorted(errors), "sha256": digests}
