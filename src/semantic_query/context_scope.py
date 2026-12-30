"""Direct log correlation: select rows sharing trace and request ids near an anchor row."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", re.ASCII)
_MIN_WINDOW = 1
_MAX_WINDOW = 3600
_ERROR = "invalid context_ids arguments"


def _fail() -> None:
    raise ValueError(_ERROR)


def _parse_instant(value: Any) -> datetime | None:
    """Return an aware datetime, or None if value is missing/invalid/naive."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _correlation_key(metadata: Any) -> tuple[str, str] | None:
    """Return (trace_id, request_id) when both present as valid ids, else None."""
    if not isinstance(metadata, dict):
        return None
    trace_id = metadata.get("trace_id")
    request_id = metadata.get("request_id")
    if not isinstance(trace_id, str) or not isinstance(request_id, str):
        return None
    if not _ID_PATTERN.fullmatch(trace_id) or not _ID_PATTERN.fullmatch(request_id):
        return None
    return trace_id, request_id


def context_ids(rows: Any, anchor_id: Any, window_seconds: int = 300) -> list[str]:
    """Return ids of rows correlated with the anchor row, nearest first.

    A row correlates when it has the same source as the anchor, identical
    ``trace_id`` and ``request_id`` metadata values, and a timezone-aware
    timestamp within ``window_seconds`` of the anchor's timestamp (inclusive).
    Results are ordered by absolute time distance, then lexicographically by id.
    Structural problems in ``rows``, ``anchor_id`` or ``window_seconds`` raise
    ``ValueError`` without echoing the offending values.
    """
    if not isinstance(rows, list):
        _fail()
    if isinstance(window_seconds, bool) or not isinstance(window_seconds, int):
        _fail()
    if not _MIN_WINDOW <= window_seconds <= _MAX_WINDOW:
        _fail()
    if isinstance(anchor_id, bool) or not isinstance(anchor_id, str):
        _fail()
    if anchor_id.strip() != anchor_id or not anchor_id.strip():
        _fail()

    seen: set[str] = set()
    validated: list[tuple[str, str, datetime | None, tuple[str, str] | None]] = []
    missing = object()
    fields = ("id", "source", "timestamp", "metadata")
    for item in rows:
        if isinstance(item, dict):
            values = tuple(item.get(name, missing) for name in fields)
        elif any(hasattr(item, name) for name in fields):
            values = tuple(getattr(item, name, missing) for name in fields)
        else:
            _fail()
        id_value, source_value, timestamp_value, metadata_value = values
        if missing in values:
            _fail()
        if isinstance(id_value, bool) or not isinstance(id_value, str):
            _fail()
        if id_value.strip() != id_value or not id_value.strip():
            _fail()
        if id_value in seen:
            _fail()
        seen.add(id_value)
        if isinstance(source_value, bool) or not isinstance(source_value, str):
            _fail()
        if source_value.strip() != source_value or not source_value.strip():
            _fail()
        if type(metadata_value) is not dict:
            _fail()
        if any(not isinstance(key, str) for key in metadata_value):
            _fail()
        validated.append(
            (
                id_value,
                source_value,
                _parse_instant(timestamp_value),
                _correlation_key(metadata_value),
            )
        )

    if anchor_id not in seen:
        _fail()

    anchor_row = next(r for r in validated if r[0] == anchor_id)
    _, anchor_source, anchor_time, anchor_key = anchor_row
    if anchor_time is None or anchor_key is None:
        return []

    matched: list[tuple[timedelta, str]] = []
    for row_id, source, instant, key in validated:
        if row_id == anchor_id or source != anchor_source or key != anchor_key:
            continue
        if instant is None:
            continue
        distance = abs(instant - anchor_time)
        if distance.total_seconds() <= window_seconds:
            matched.append((distance, row_id))

    matched.sort(key=lambda entry: (entry[0], entry[1]))
    return [row_id for _, row_id in matched]
