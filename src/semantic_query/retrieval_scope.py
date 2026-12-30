"""Snapshot-scoped point identifiers and safe result resolution."""
from __future__ import annotations

import math
import uuid
from collections.abc import Iterable

from .sources.records import Record


class PointScope:
    """Map records to deterministic points without exposing record text."""

    def __init__(self, records: Iterable[Record], snapshot_sha256: str):
        if (
            not isinstance(snapshot_sha256, str)
            or len(snapshot_sha256) != 64
            or any(character not in "0123456789abcdef" for character in snapshot_sha256)
        ):
            raise ValueError("snapshot_sha256 must be 64 lowercase hex characters")
        self.snapshot_sha256 = snapshot_sha256
        self._namespace = uuid.uuid5(uuid.NAMESPACE_URL, snapshot_sha256)
        self._records: dict[str, Record] = {}
        self._by_point: dict[str, Record] = {}
        try:
            iterator = iter(records)
        except TypeError:
            raise ValueError("records must be iterable") from None
        for record in iterator:
            if not isinstance(record, Record):
                raise ValueError("records must contain Record instances")
            if (
                not isinstance(record.id, str)
                or not record.id.strip()
                or not isinstance(record.source, str)
                or not record.source.strip()
            ):
                raise ValueError("record ids and sources must be nonblank strings")
            if record.id in self._records:
                raise ValueError("duplicate record id")
            point_id = str(uuid.uuid5(self._namespace, record.id))
            self._records[record.id] = record
            self._by_point[point_id] = record

    def _record(self, record_id: str) -> Record:
        if not isinstance(record_id, str) or record_id not in self._records:
            raise ValueError("unknown record id")
        return self._records[record_id]

    def point_id(self, record_id: str) -> str:
        """Return the UUID5 scoped by the snapshot namespace and record id."""
        record = self._record(record_id)
        return str(uuid.uuid5(self._namespace, record.id))

    def payload(self, record_id: str) -> dict:
        """Return the complete public payload for a record."""
        record = self._record(record_id)
        return {
            "record_id": record.id,
            "source": record.source,
            "snapshot_sha256": self.snapshot_sha256,
        }

    def resolve(self, hits: list, filters: dict) -> list[str]:
        """Validate hits, apply authorization filters, and resolve original ids."""
        if not isinstance(filters, dict) or any(key not in {"id", "source"} for key in filters):
            raise ValueError("filters may contain only id and source")
        if any(not isinstance(value, str) or not value.strip() for value in filters.values()):
            raise ValueError("filter values must be nonblank strings")
        try:
            iterator = iter(hits)
        except TypeError:
            raise ValueError("hits must be iterable") from None
        resolved: list[str] = []
        seen: set[str] = set()
        for hit in iterator:
            try:
                point_id = hit.id
                payload = hit.payload
                score = hit.score
            except AttributeError:
                raise ValueError("malformed hit") from None
            try:
                valid_score = not isinstance(score, bool) and math.isfinite(score)
            except (TypeError, ValueError, OverflowError):
                valid_score = False
            if not valid_score:
                raise ValueError("score must be finite and numeric")
            if not isinstance(point_id, str):
                raise ValueError("foreign point id")
            try:
                record = self._by_point[point_id]
            except (KeyError, TypeError):
                raise ValueError("foreign point id") from None
            if not isinstance(payload, dict) or payload != self.payload(record.id):
                raise ValueError("point payload mismatch")
            if "id" in filters and record.id != filters["id"]:
                raise ValueError("unauthorized record id")
            if "source" in filters and record.source != filters["source"]:
                raise ValueError("unauthorized source")
            if record.id not in seen:
                seen.add(record.id)
                resolved.append(record.id)
        return resolved