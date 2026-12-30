"""G1–G5, bound to an in-memory single-client snapshot. No model-controlled counters."""

import hashlib
import json
from dataclasses import asdict
from .partition import partition
from .recheck import recheck
from .planner import analyze
from .candidate_page import summarize_candidates


def fingerprint(records):
    body = json.dumps(
        [asdict(r) for r in records],
        sort_keys=True,
        allow_nan=False,
        ensure_ascii=False,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def canonical(value):
    """JSON comparison preserving boolean, integer and float distinctions."""
    return json.dumps(value, sort_keys=True, allow_nan=False)


def validate_window(page, total):
    """Validate both page size and the typed continuation independently of the chain."""
    if (
        type(page) is not dict
        or type(page.get("offset")) is not int
        or type(page.get("total")) is not int
        or page["total"] != total
        or type(page.get("results")) is not list
        or "next_offset" not in page
    ):
        raise ValueError("G3: invalid page window")
    start = page["offset"]
    end = start + len(page["results"])
    cursor = page["next_offset"]
    if not 0 <= start <= end <= total or (total and start == end):
        raise ValueError("G3: inconsistent page size")
    if end == total:
        if cursor is not None:
            raise ValueError("G3: unexpected continuation")
    elif type(cursor) is not int or cursor != end:
        raise ValueError("G3: invalid continuation")


_RESULT_FIELDS = frozenset(
    {
        "record_id",
        "original_text",
        "execution_status",
        "overall_status",
        "constraint_judgments",
        "metadata",
        "evidence",
        "judgment_model",
        "prompt_version",
    }
)


def _verify_exports(records, results):
    """Compare JSON projections after recheck validated all nested evidence spans."""
    metadata = {r.id: r.metadata for r in records}
    for row in results:
        if set(row) != _RESULT_FIELDS:
            raise ValueError("G4: unexpected result schema")
        if any(
            type(row[k]) is not str or not row[k].strip()
            for k in ("judgment_model", "prompt_version")
        ):
            raise ValueError("G4: invalid judgment identity")
        if canonical(row["metadata"]) != canonical(metadata[row["record_id"]]):
            raise ValueError("G4: metadata differs from snapshot")
        flat = [
            item
            for judgment in row["constraint_judgments"]
            for item in judgment["evidence"]
        ]
        if canonical(flat) != canonical(row["evidence"]):
            raise ValueError("G4: exported evidence differs from judgments")


class Scan:
    def __init__(self, records, sha, query):
        self.sha = sha
        self.plan = analyze(query)
        filters = self.plan["metadata_filters"]
        self.expected = [
            r.id for r in records if all(getattr(r, k) == v for k, v in filters.items())
        ]
        if len(self.expected) != len(set(self.expected)) or fingerprint(records) != sha:
            raise ValueError("G1: invalid snapshot")
        self.scope = list(self.expected)
        self.mode = "exhaustive"
        self.outcomes = {}
        self.next_offset = 0

    def freeze_candidates(self, ids):
        if (
            self.outcomes
            or not isinstance(ids, list)
            or len(set(ids)) != len(ids)
            or not set(ids) <= set(self.scope)
        ):
            raise ValueError("invalid candidate ranking")
        self.expected = list(ids)
        self.mode = "hybrid"

    def coverage(self, outcomes):
        if self.mode == "exhaustive":
            return partition(self.scope, self.scope, outcomes)
        rows = [
            dict(
                record_id=rid,
                execution_status="ERROR" if outcomes[rid] == "ERROR" else "SUCCESS",
                overall_status=None if outcomes[rid] == "ERROR" else outcomes[rid],
            )
            for rid in self.expected
            if rid in outcomes
        ]
        return summarize_candidates(self.scope, self.expected, rows)

    def check_offset(self, offset):
        if type(offset) != int or offset != self.next_offset:
            raise ValueError("G3: stale, missing or reordered page")

    def accept(self, records, page, limit):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("G3: invalid page limit")
        validate_window(page, len(self.expected))
        self.check_offset(page["offset"])
        if self.sha != fingerprint(records):
            raise ValueError("G1: snapshot changed")
        start = self.next_offset
        ids = self.expected[start : start + limit]
        results = page["results"]
        if (
            any(type(r) is not dict for r in results)
            or [r.get("record_id") for r in results] != ids
        ):
            raise ValueError("G3: inconsistent result set")
        audit = recheck(records, self.plan, results)
        _verify_exports(records, results)
        updated = self.outcomes.copy()
        for result in results:
            updated[result["record_id"]] = (
                result["overall_status"]
                if result["execution_status"] == "SUCCESS"
                else "ERROR"
            )
        coverage = self.coverage(updated)
        complete = coverage["complete"]
        gates = {
            "G1": "PASS",
            "G2": "PASS",
            "G3": "PASS" if complete else "PARTIAL",
            "G4": "INCOMPLETE" if coverage["failed_ids"] else "PASS",
            "G5": "INCOMPLETE" if coverage["failed_ids"] else "PASS",
        }
        self.outcomes = updated
        self.next_offset = page["next_offset"]
        return dict(
            snapshot_sha256=self.sha,
            coverage=coverage,
            gates=gates,
            audit=audit,
            execution="COMPLETE" if complete else "PARTIAL",
            support="NOT_EVALUATED",
        )
